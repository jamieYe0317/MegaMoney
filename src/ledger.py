"""Read-only questions over a user's stored transactions. Every number the
agent states is computed here, in code.

Stored amounts keep Plaid's sign: positive is money out, negative is money in.
"""

import calendar
import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path
from statistics import median

# Money that leaves an account but stays the user's is not spending: moves
# to savings, investments or another own account, and credit card payments
# (the card's purchases are counted already). Payments to people through
# apps (Zelle, Venmo), cash withdrawals and loan payments are spending.
# Plaid writes some detailed names with the prefix twice
# (TRANSFER_OUT_TRANSFER_OUT_FROM_APPS), so endings are matched.
SPENT_TRANSFERS = ("FROM_APPS", "WITHDRAWAL")
MOVED_LOANS = ("CREDIT_CARD_PAYMENT",)


def moved(t: dict) -> bool:
    """True for money out that stays the user's (see above)."""
    if t["category"] == "TRANSFER_OUT":
        return not t["subcategory"].endswith(SPENT_TRANSFERS)
    if t["category"] == "LOAN_PAYMENTS":
        return t["subcategory"].endswith(MOVED_LOANS)
    return False


def spent(t: dict) -> bool:
    return t["amount"] > 0 and not moved(t)


def from_apps(t: dict) -> bool:
    """A payment sent or received through Zelle, Venmo or a similar app."""
    return t["subcategory"].endswith("FROM_APPS")
# Nominal days between charges, and the gaps that count as that cadence.
CADENCES = {"weekly": (7, 6, 8), "every 2 weeks": (14, 13, 15),
            "monthly": (30, 27, 33), "yearly": (365, 358, 372)}
# Charges needed before a cadence counts: a short interval repeats by chance
# more easily than a long one.
MIN_CHARGES = {"weekly": 4, "every 2 weeks": 3, "monthly": 2, "yearly": 2}
# Merchants listed in the map the model reads (see overview).
MAP_REPEATED, MAP_ONCE, MAP_SOURCES = 150, 300, 40

# When the bank gives no merchant name, the raw line carries a reference that
# differs on every payment ("Zelle payment to SAM Conf# x1y2"). Cutting it off
# lets payments to the same party group together.
_PREFIX = re.compile(r"^(MOBILE )?(PURCHASE|CHECKCARD) \d{4} ", re.I)
_REFERENCE = re.compile(r"\s*(;|\bfor \"|\bConf(irmation)?#|\bDES:|\bDATE:|#?X{4,}|\b\d{2}/\d{2}\b).*$")


def _party(name: str) -> str:
    return _REFERENCE.sub("", _PREFIX.sub("", name)).strip() or name


def _own_logo(t: dict) -> str:
    """The logo of the party the charge is named after, when the bank gives none
    for the charge itself (Uber Eats). A terminal's or an app's logo is not the
    merchant's, so only a party of the same name counts."""
    name = (t.get("merchant_name") or "").lower()
    return next((c["logo_url"] for c in t.get("counterparties") or []
                 if c.get("logo_url") and (c.get("name") or "").lower() == name), "")


def trim(t: dict) -> dict:
    """The fields we keep from a Plaid transaction."""
    category = t.get("personal_finance_category") or {}
    location = t.get("location") or {}
    # Where it was spent, as far as the bank says: "in store", "online" or "other",
    # and for most in-store charges a city; a street address is rare.
    place = {key: location[key] for key in ("address", "city", "region", "postal_code") if location.get(key)}
    # What the charge went through when that is not the merchant itself: a
    # marketplace (Uber Eats), a payment terminal (Square) or a payment app (Zelle).
    via = [{"type": c["type"], "name": c["name"]} for c in t.get("counterparties") or []
           if c.get("name") and c.get("type") and c["type"] != "merchant"]
    return {"id": t["transaction_id"], "account_id": t["account_id"], "date": t["date"],
            "channel": t.get("payment_channel") or "other", "place": place,
            "merchant": t.get("merchant_name") or _party(t.get("name") or "") or "Unknown",
            # Plaid's id for the merchant stays the same when the name is spelled differently.
            "merchant_id": t.get("merchant_entity_id") or "", "via": via,
            "website": t.get("website") or "", "logo": t.get("logo_url") or _own_logo(t),
            "description": t.get("name") or "", "amount": t["amount"],
            "currency": t.get("iso_currency_code") or "USD",
            "category": category.get("primary") or "OTHER",
            "subcategory": category.get("detailed") or "",
            "pending": bool(t.get("pending"))}


def trim_account(a: dict) -> dict:
    balances = a.get("balances") or {}
    return {"id": a["account_id"], "name": a.get("name") or "", "mask": a.get("mask") or "",
            "type": a.get("type") or "", "subtype": a.get("subtype") or "",
            "balance": balances.get("current"), "available": balances.get("available"),
            "currency": balances.get("iso_currency_code") or "USD"}


def _account_names(user: dict) -> dict:
    return {a["id"]: f"{a['name']} ••{a['mask']}" if a["mask"] else a["name"]
            for a in user["accounts"]}


def _city(t: dict) -> str:
    """Where a charge was made, as "New York, NY". The bank gives it for most
    in-store charges and for almost no online ones."""
    place = t.get("place") or {}
    return ", ".join(part for part in (place.get("city"), place.get("region")) if part) if place.get("city") else ""


# Logos kept in the app (static/logos): one SVG a merchant, named after it in
# lower-case letters and digits. They stay sharp at any size; the bank's own
# image is 100 pixels wide.
_LIBRARY = {f.stem for f in (Path(__file__).parent.parent / "static" / "logos").glob("*.svg")}
# A plan or product billed under its own name, drawn with its maker's logo.
_ALIASES = {"chatgptplus": "openai", "chatgpt": "openai", "max": "hbomax", "youtubepremium": "youtube",
            "youtubetv": "youtube", "lululemonathletica": "lululemon"}


def _library_logo(t: dict) -> str:
    """The app's own logo for a charge's merchant. A line the bank named no
    merchant for takes the logo of the brand it is written with: the whole line
    ("SparkFun"), else its first word ("PAYPAL *...", "Zelle payment to SAM")."""
    names = [t["merchant"]]
    if not t.get("merchant_id") and not t.get("logo"):
        names += [t["description"], re.split(r"[^A-Za-z0-9&']+", t["merchant"].strip())[0]]
    for name in names:
        name = re.sub(r"[^a-z0-9]", "", name.lower())
        name = _ALIASES.get(name, name)
        if name in _LIBRARY:
            return f"/static/logos/{name}.svg"
    return ""


def logos(user: dict) -> dict:
    """Merchant name -> the address of its logo, for the merchants that have one:
    the app's own where it keeps one, else the bank's."""
    found = {}
    for t in user["transactions"].values():
        logo = _library_logo(t) or t.get("logo") or ""
        if logo.startswith(("/static/logos/", "https://")):
            found.setdefault(t["merchant"], logo)
    return found


def _kind(t: dict) -> str:
    """The most specific category a transaction has."""
    return t["subcategory"] or t["category"]


# A charge this many times its category's median, and at least this many
# dollars above it, is flagged: the bank's label may be wrong (a $38,000
# "gas bill") or the charge is worth a second look.
UNUSUAL_RATIO, UNUSUAL_GAP, UNUSUAL_MIN_ROWS = 20, 500, 3


def unusual(user: dict) -> dict:
    """Transaction id -> how many times its category's median it is, for
    charges far above what the user usually pays in that category."""
    by_kind = defaultdict(list)
    for t in user["transactions"].values():
        if t["amount"] > 0:
            by_kind[_kind(t)].append(t)
    flagged = {}
    for rows in by_kind.values():
        if len(rows) < UNUSUAL_MIN_ROWS:
            continue
        typical = median(t["amount"] for t in rows)
        for t in rows:
            if typical > 0 and t["amount"] >= UNUSUAL_RATIO * typical and t["amount"] - typical >= UNUSUAL_GAP:
                flagged[t["id"]] = round(t["amount"] / typical)
    return flagged


def _view(t: dict, names: dict, flags: dict | None = None) -> dict:
    """A transaction as the model sees it: no ids, direction spelled out."""
    row = {"date": t["date"], "merchant": t["merchant"], "amount": round(abs(t["amount"]), 2),
           "direction": "out" if t["amount"] > 0 else "in", "category": _kind(t),
           "account": names.get(t["account_id"], "")}
    if t["description"].lower() != t["merchant"].lower():
        row["bank_line"] = t["description"][:90]
    if _city(t):
        row["city"] = _city(t)
    if t.get("channel") in ("in store", "online"):
        row["channel"] = t["channel"]
    through = [v["name"] for v in t.get("via") or [] if v["name"].lower() != t["merchant"].lower()]
    if through:
        row["through"] = ", ".join(through)
    if t["pending"]:
        row["pending"] = True
    if t["amount"] > 0 and moved(t):
        row["not_spending"] = "money moved between the user's own accounts or to a card bill"
    if t.get("corrected_from"):
        was = t["corrected_from"]
        row["corrected_by_user"] = f"was {was['merchant']}, {was['category']}"
    if flags and t["id"] in flags:
        # A card read at the merchant's own terminal is that merchant's charge: it
        # is large, not mislabelled. A label the bank guessed from a line of text
        # (a transfer, a web payment) may be wrong.
        row["unusual"] = f"about {flags[t['id']]}x the usual {_kind(t)} charge: " + (
            "a large charge, paid in person at this merchant" if t.get("channel") == "in store"
            else "the bank's label may be wrong")
    return row


def _rows(user: dict, start_date=None, end_date=None) -> list[dict]:
    rows = [t for t in user["transactions"].values()
            if (not start_date or t["date"] >= start_date)
            and (not end_date or t["date"] <= end_date)]
    return sorted(rows, key=lambda t: t["date"], reverse=True)


def coverage(user: dict) -> dict:
    dates = [t["date"] for t in user["transactions"].values()]
    return {"transactions": len(dates), "first_date": min(dates, default=None),
            "last_date": max(dates, default=None)}


def overview(user: dict) -> str:
    """The map of the ledger that the model reads before it picks
    transactions: accounts, months, categories and merchants, with every count
    and total computed here. It gives the model the bank's own wording, so it
    can turn "subscriptions" or "coffee" into merchants and categories to
    search for."""
    rows = list(user["transactions"].values())
    lines = ["Accounts:"]
    for a in user["accounts"]:
        name = f"{a['name']} ••{a['mask']}" if a["mask"] else a["name"]
        available = "" if a["available"] is None else f", available {a['available']:.2f}"
        balance = "unknown" if a["balance"] is None else f"{a['balance']:.2f}"
        lines.append(f"- {name} ({a['subtype'] or a['type']}): balance {balance}{available} {a['currency']}")

    months = defaultdict(float)
    for t in rows:
        if spent(t):
            months[t["date"][:7]] += t["amount"]
    lines += ["", "Spending by month (Zelle and Venmo payments counted; transfers to the user's "
                  "own accounts or investments and card payments left out):",
              "; ".join(f"{month} {total:.2f}" for month, total in sorted(months.items()))]

    kinds = defaultdict(lambda: [0, 0.0])
    for t in rows:
        if t["amount"] > 0:
            kinds[_kind(t)][0] += 1
            kinds[_kind(t)][1] += t["amount"]
    lines += ["", "Categories of money out (charges, total):",
              "; ".join(f"{kind} {count}, {total:.2f}"
                        for kind, (count, total) in sorted(kinds.items(), key=lambda k: -k[1][1]))]

    charged, paid_in = defaultdict(list), defaultdict(list)
    for t in rows:
        (charged if t["amount"] > 0 else paid_in)[t["merchant"]].append(t)
    repeated = sorted((m for m in charged.items() if len(m[1]) > 1), key=lambda m: -len(m[1]))
    lines += ["", "Merchants that charged more than once "
                  "(merchant | charges | total | first to last charge | latest amount | category):"]
    for merchant, charges in repeated[:MAP_REPEATED]:
        charges.sort(key=lambda t: t["date"])
        kind = Counter(_kind(t) for t in charges).most_common(1)[0][0]
        lines.append(f"{merchant} | {len(charges)} | {sum(t['amount'] for t in charges):.2f} | "
                     f"{charges[0]['date']} to {charges[-1]['date']} | {charges[-1]['amount']:.2f} | {kind}")
    if len(repeated) > MAP_REPEATED:
        lines.append(f"({len(repeated) - MAP_REPEATED} more not listed: search for them.)")

    once = sorted((c[0] for c in charged.values() if len(c) == 1), key=lambda t: -t["amount"])
    flags = unusual(user)
    by_kind = defaultdict(list)
    for t in once[:MAP_ONCE]:
        by_kind[_kind(t)].append(f"{t['merchant']} {t['amount']:.2f}"
                                 + (f" (UNUSUAL: {flags[t['id']]}x the category's usual charge)"
                                    if t["id"] in flags else ""))
    lines += ["", "Merchants that charged once, by category (merchant amount):"]
    lines += [f"{kind}: {'; '.join(names)}" for kind, names in sorted(by_kind.items())]
    if len(once) > MAP_ONCE:
        lines.append(f"({len(once) - MAP_ONCE} smaller ones not listed: search for them.)")

    sources = sorted(paid_in.items(), key=lambda m: sum(t["amount"] for t in m[1]))
    lines += ["", "Money in (source | payments | total):"]
    lines += [f"{source} | {len(payments)} | {-sum(t['amount'] for t in payments):.2f}"
              for source, payments in sources[:MAP_SOURCES]]
    return "\n".join(lines)


# ---- Tools -----------------------------------------------------------------

def list_accounts(user: dict) -> dict:
    return {"institution": user["bank"]["institution"],
            "accounts": [{"name": a["name"], "last4": a["mask"], "type": a["type"],
                          "subtype": a["subtype"], "balance": a["balance"],
                          "available": a["available"], "currency": a["currency"]}
                         for a in user["accounts"]]}


def _in_category(t: dict, category: str) -> bool:
    return not category or category in (t["category"], t["subcategory"])


def search_transactions(user: dict, terms=None, start_date: str = "", end_date: str = "",
                        category: str = "", direction: str = "", min_amount: float = 0,
                        max_amount: float = 0, sort: str = "newest", limit: int = 40,
                        city: str = "", channel: str = "") -> dict:
    """Transactions that match every filter given. `terms` are alternatives:
    a row matches when its merchant, bank line, category or what it went
    through (Uber Eats, Square, Zelle) holds any of them."""
    terms = [terms] if isinstance(terms, str) else terms or []
    terms = [term.lower().replace("_", " ").strip() for term in terms if term.strip()]
    category = category.upper().strip()
    rows = []
    for t in _rows(user, start_date, end_date):
        through = " ".join(v["name"] for v in t.get("via") or [])
        text = f"{t['merchant']} {t['description']} {t['category']} {t['subcategory']} {through}".lower().replace("_", " ")
        if terms and not any(term in text for term in terms):
            continue
        if city and city.lower().strip() not in _city(t).lower():
            continue
        if channel and t.get("channel") != channel:
            continue
        if not _in_category(t, category):
            continue
        if direction == "out" and t["amount"] <= 0 or direction == "in" and t["amount"] >= 0:
            continue
        if min_amount and abs(t["amount"]) < min_amount or max_amount and abs(t["amount"]) > max_amount:
            continue
        rows.append(t)
    if sort == "largest":
        rows.sort(key=lambda t: -abs(t["amount"]))
    elif sort == "oldest":
        rows.reverse()
    merchants = defaultdict(lambda: [0, 0.0])
    for t in rows:
        merchants[t["merchant"]][0] += 1
        merchants[t["merchant"]][1] += t["amount"]
    names, flags = _account_names(user), unusual(user)
    limit = max(1, min(int(limit or 40), 100))
    return {"count": len(rows),
            "total_out": round(sum(t["amount"] for t in rows if t["amount"] > 0), 2),
            "total_in": round(-sum(t["amount"] for t in rows if t["amount"] < 0), 2),
            # The matches as a share: what of them counts as spending, out of all spending in the same dates.
            "spending_matched": round(sum(t["amount"] for t in rows if spent(t)), 2),
            "spending_total": round(sum(t["amount"] for t in _rows(user, start_date, end_date) if spent(t)), 2),
            "by_merchant": [{"merchant": merchant, "count": count, "net_out": round(total, 2)}
                            for merchant, (count, total)
                            in sorted(merchants.items(), key=lambda m: -abs(m[1][1]))[:15]],
            "shown": min(limit, len(rows)),
            "transactions": [_view(t, names, flags) for t in rows[:limit]]}


def spending_summary(user: dict, start_date: str = "", end_date: str = "",
                     group_by: str = "category", category: str = "") -> dict:
    keys = {"category": lambda t: t["category"], "subcategory": _kind,
            "merchant": lambda t: t["merchant"], "month": lambda t: t["date"][:7],
            "city": lambda t: _city(t) or "no place given", "channel": lambda t: t.get("channel") or "other"}
    key = keys.get(group_by, keys["category"])
    category = category.upper().strip()
    rows = [t for t in _rows(user, start_date, end_date) if _in_category(t, category)]
    groups = defaultdict(lambda: [0.0, 0])
    for t in rows:
        if spent(t):
            groups[key(t)][0] += t["amount"]
            groups[key(t)][1] += 1
    ordered = sorted(groups.items(), key=lambda g: g[0] if group_by == "month" else -g[1][0])
    return {"start_date": start_date or coverage(user)["first_date"],
            "end_date": end_date or coverage(user)["last_date"],
            "spending_total": round(sum(total for total, _ in groups.values()), 2),
            "groups": [{"group": name, "total": round(total, 2), "count": count}
                       for name, (total, count) in ordered[:40]],
            "not_counted_as_spending": round(sum(
                t["amount"] for t in rows if t["amount"] > 0 and moved(t)), 2),
            "money_in": round(-sum(t["amount"] for t in rows if t["amount"] < 0), 2),
            "sent_through_apps": round(sum(
                t["amount"] for t in rows if t["amount"] > 0 and from_apps(t)), 2),
            "received_through_apps": round(-sum(
                t["amount"] for t in rows if t["amount"] < 0 and from_apps(t)), 2),
            "note": "spending_total counts Zelle and Venmo payments to people, and leaves out "
                    "transfers to the user's own accounts or investments and credit card "
                    "payments (not_counted_as_spending). received_through_apps is money people "
                    "sent back, often to split a bill: it is not subtracted."}


def _price_groups(rows: list[dict]) -> list[list[dict]]:
    """Split one merchant's charges into series billed at a steady amount, so
    a merchant that bills two plans (or a plan plus one-off purchases) is read
    as two series.

    A subscription charges the same amount to the cent, so the levels are
    exact amounts. Two levels that do not overlap in time are one series whose
    price changed, however big the change: a merchant billing two plans at
    once has them interleaved instead. Only an amount seen more than once can
    open a series, so a shop whose amount differs every time, like a weekly
    grocery run, produces no series at all."""
    levels = defaultdict(list)
    for t in rows:
        levels[round(t["amount"], 2)].append(t)
    series = []
    for level in sorted((sorted(v, key=lambda t: t["date"]) for v in levels.values()),
                        key=lambda rows: rows[0]["date"]):
        if series and series[-1][-1]["date"] <= level[0]["date"]:
            series[-1].extend(level)   # the same series, at a new price
        elif len(level) > 1:
            series.append(level)
    return series


def _recurring_series(user: dict):
    """Each run of charges at one merchant that repeats at a steady amount and
    interval, as (merchant, cadence, its charges oldest first)."""
    by_merchant = defaultdict(list)
    for t in user["transactions"].values():
        # not_recurring: the user said this is not a subscription (src/memory.py)
        if spent(t) and not t["pending"] and not t.get("not_recurring"):
            by_merchant[t["merchant"]].append(t)
    for merchant, charges in by_merchant.items():
        for rows in _price_groups(charges):
            if len(rows) < 2:
                continue
            rows.sort(key=lambda t: t["date"])
            days = [date.fromisoformat(t["date"]) for t in rows]
            gaps = [(b - a).days for a, b in zip(days, days[1:])]
            # The cadence most gaps fit; a skipped or late charge may break a few.
            cadence = next((name for name, (_, low, high) in CADENCES.items()
                            if sum(low <= gap <= high for gap in gaps) >= 0.6 * len(gaps)), None)
            if cadence and len(rows) >= MIN_CHARGES[cadence]:
                yield merchant, cadence, rows


def recurring_ids(user: dict) -> set[str]:
    """The ids of every charge that belongs to a recurring series."""
    return {t["id"] for _, _, rows in _recurring_series(user) for t in rows}


def add_months(d: date, n: int) -> date:
    """The same day `n` months on, or the month's last day when it is shorter."""
    month = d.month - 1 + n
    year, month = d.year + month // 12, month % 12 + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def next_charge(last: date, cadence: str) -> date:
    """A monthly bill comes on the same day of the month, not 30 days later."""
    months = {"monthly": 1, "yearly": 12}.get(cadence)
    return add_months(last, months) if months else last + timedelta(days=CADENCES[cadence][0])


def recurring_charges(user: dict, today: date | None = None) -> dict:
    """Charges that repeat at a steady amount and interval."""
    today = today or date.today()
    names, found = _account_names(user), []
    for merchant, cadence, rows in _recurring_series(user):
        days = [date.fromisoformat(t["date"]) for t in rows]
        nominal = CADENCES[cadence][0]
        last = rows[-1]["amount"]
        # The newest charge at an older price, if the price ever changed.
        before = next((t for t in reversed(rows) if abs(t["amount"] - last) >= 0.01), None)
        # Two prices on the newest charge's day leave nothing strictly after
        # the old one: the price then dates from that day.
        at_price = [t for t in rows if not before or t["date"] > before["date"]] or rows[-1:]
        found.append({"merchant": merchant, "cadence": cadence, "amount": round(last, 2),
                      "monthly_cost": round(last * 30.4 / nominal, 2), "charges_seen": len(rows),
                      "first_charge": rows[0]["date"], "last_charge": rows[-1]["date"],
                      "next_expected": next_charge(days[-1], cadence).isoformat(),
                      "still_active": (today - days[-1]).days <= 1.5 * nominal,
                      "price_change": round(last - before["amount"], 2) if before else 0,
                      "price_since": at_price[0]["date"], "category": _kind(rows[-1]),
                      "account": names.get(rows[-1]["account_id"], "")})
    found.sort(key=lambda r: -r["monthly_cost"])
    return {"count": len(found),
            "monthly_total_active": round(sum(r["monthly_cost"] for r in found if r["still_active"]), 2),
            "recurring": found,
            "note": "Only steady amounts at steady intervals are listed. A subscription billed "
                    "once so far, or one whose amount varies, is not: look for those in the "
                    "merchant map and search for them."}


def find_leaks(user: dict, start_date: str = "", end_date: str = "") -> dict:
    """Money that may be recoverable: bank fees, charges that look doubled,
    and recurring charges whose price went up."""
    names = _account_names(user)
    rows = _rows(user, start_date, end_date)
    fees = [t for t in rows if t["amount"] > 0 and t["category"] == "BANK_FEES"]

    same = defaultdict(list)
    for t in rows:
        if spent(t) and not t["pending"]:
            same[(t["merchant"], round(t["amount"], 2), t["account_id"])].append(t)
    doubles = []
    # Exactly two charges of one amount, a day apart at most. An amount paid
    # more often than that is a regular price (a fare, a usual order).
    for group in same.values():
        a, b = sorted(group, key=lambda t: t["date"])[:2] if len(group) == 2 else (None, None)
        if a and (date.fromisoformat(b["date"]) - date.fromisoformat(a["date"])).days <= 1:
            doubles.append({"merchant": a["merchant"], "amount": round(a["amount"], 2),
                            "dates": [a["date"], b["date"]],
                            "account": names.get(a["account_id"], "")})
    doubles.sort(key=lambda d: -d["amount"])

    increases = [{"merchant": r["merchant"], "now": r["amount"], "increase": r["price_change"],
                  "since": r["price_since"]}
                 for r in recurring_charges(user)["recurring"]
                 if r["price_change"] > 0 and r["still_active"] and r["charges_seen"] >= 3]
    return {"bank_fees": {"count": len(fees), "total": round(sum(t["amount"] for t in fees), 2),
                          "transactions": [_view(t, names) for t in fees[:25]]},
            "possible_duplicate_charges": {
                "count": len(doubles), "total": round(sum(d["amount"] for d in doubles), 2),
                "pairs": doubles[:25]},
            "recurring_price_increases": increases,
            "note": "These are leads to check, not confirmed errors."}
