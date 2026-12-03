"""Read-only questions over a user's stored transactions. Every number the
agent states is computed here, in code.

Stored amounts keep Plaid's sign: positive is money out, negative is money in.
"""

from collections import defaultdict
from datetime import date, timedelta
from statistics import median

# Money that leaves the account without being spent.
NOT_SPENDING = {"TRANSFER_OUT", "LOAN_PAYMENTS"}
# Nominal days between charges, and the gaps that count as that cadence.
CADENCES = {"weekly": (7, 6, 8), "every 2 weeks": (14, 13, 15),
            "monthly": (30, 27, 33), "yearly": (365, 358, 372)}


def trim(t: dict) -> dict:
    """The fields we keep from a Plaid transaction."""
    category = t.get("personal_finance_category") or {}
    return {"id": t["transaction_id"], "account_id": t["account_id"], "date": t["date"],
            "merchant": t.get("merchant_name") or t.get("name") or "Unknown",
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


def _view(t: dict, names: dict) -> dict:
    """A transaction as the model sees it: no ids, direction spelled out."""
    return {"date": t["date"], "merchant": t["merchant"], "amount": round(abs(t["amount"]), 2),
            "direction": "out" if t["amount"] > 0 else "in", "category": t["category"],
            "account": names.get(t["account_id"], ""), "pending": t["pending"]}


def _rows(user: dict, start_date=None, end_date=None) -> list[dict]:
    rows = [t for t in user["transactions"].values()
            if (not start_date or t["date"] >= start_date)
            and (not end_date or t["date"] <= end_date)]
    return sorted(rows, key=lambda t: t["date"], reverse=True)


def coverage(user: dict) -> dict:
    dates = [t["date"] for t in user["transactions"].values()]
    return {"transactions": len(dates), "first_date": min(dates, default=None),
            "last_date": max(dates, default=None)}


# ---- Tools -----------------------------------------------------------------

def list_accounts(user: dict) -> dict:
    return {"institution": user["bank"]["institution"],
            "accounts": [{"name": a["name"], "last4": a["mask"], "type": a["type"],
                          "subtype": a["subtype"], "balance": a["balance"],
                          "available": a["available"], "currency": a["currency"]}
                         for a in user["accounts"]]}


def search_transactions(user: dict, query: str = "", start_date: str = "", end_date: str = "",
                        category: str = "", direction: str = "", min_amount: float = 0,
                        max_amount: float = 0, limit: int = 25) -> dict:
    query, category = query.lower().strip(), category.upper().strip()
    rows = []
    for t in _rows(user, start_date, end_date):
        if query and query not in f"{t['merchant']} {t['description']}".lower():
            continue
        if category and t["category"] != category:
            continue
        if direction == "out" and t["amount"] <= 0 or direction == "in" and t["amount"] >= 0:
            continue
        if min_amount and abs(t["amount"]) < min_amount or max_amount and abs(t["amount"]) > max_amount:
            continue
        rows.append(t)
    names = _account_names(user)
    limit = max(1, min(int(limit or 25), 50))
    return {"count": len(rows),
            "total_out": round(sum(t["amount"] for t in rows if t["amount"] > 0), 2),
            "total_in": round(-sum(t["amount"] for t in rows if t["amount"] < 0), 2),
            "shown": min(limit, len(rows)),
            "transactions": [_view(t, names) for t in rows[:limit]]}


def spending_summary(user: dict, start_date: str = "", end_date: str = "",
                     group_by: str = "category") -> dict:
    keys = {"category": lambda t: t["category"], "merchant": lambda t: t["merchant"],
            "month": lambda t: t["date"][:7]}
    key = keys.get(group_by, keys["category"])
    rows = _rows(user, start_date, end_date)
    groups = defaultdict(lambda: [0.0, 0])
    for t in rows:
        if t["amount"] > 0 and t["category"] not in NOT_SPENDING:
            groups[key(t)][0] += t["amount"]
            groups[key(t)][1] += 1
    ordered = sorted(groups.items(), key=lambda g: g[0] if group_by == "month" else -g[1][0])
    return {"start_date": start_date or coverage(user)["first_date"],
            "end_date": end_date or coverage(user)["last_date"],
            "spending_total": round(sum(total for total, _ in groups.values()), 2),
            "groups": [{"group": name, "total": round(total, 2), "count": count}
                       for name, (total, count) in ordered[:40]],
            "not_counted_as_spending": round(sum(
                t["amount"] for t in rows if t["amount"] > 0 and t["category"] in NOT_SPENDING), 2),
            "money_in": round(-sum(t["amount"] for t in rows if t["amount"] < 0), 2),
            "note": "spending_total leaves out transfers and loan or credit card payments."}


def recurring_charges(user: dict, today: date | None = None) -> dict:
    """Merchants charging a steady amount at a steady interval."""
    today = today or date.today()
    by_merchant = defaultdict(list)
    for t in user["transactions"].values():
        if t["amount"] > 0 and not t["pending"] and t["category"] not in NOT_SPENDING:
            by_merchant[t["merchant"]].append(t)
    found = []
    for merchant, rows in by_merchant.items():
        if len(rows) < 3:
            continue
        rows.sort(key=lambda t: t["date"])
        days = [date.fromisoformat(t["date"]) for t in rows]
        gap = median((b - a).days for a, b in zip(days, days[1:]))
        cadence = next((name for name, (_, low, high) in CADENCES.items() if low <= gap <= high), None)
        typical = median(t["amount"] for t in rows)
        if not cadence or any(abs(t["amount"] - typical) > 0.15 * typical for t in rows):
            continue
        nominal = CADENCES[cadence][0]
        last = rows[-1]["amount"]
        # The newest charge at an older price, if the price ever changed.
        before = next((t for t in reversed(rows) if abs(t["amount"] - last) >= 0.01), None)
        at_price = [t for t in rows if not before or t["date"] > before["date"]]
        found.append({"merchant": merchant, "cadence": cadence, "amount": round(last, 2),
                      "monthly_cost": round(last * 30.4 / nominal, 2), "charges_seen": len(rows),
                      "first_charge": rows[0]["date"], "last_charge": rows[-1]["date"],
                      "next_expected": (days[-1] + timedelta(days=nominal)).isoformat(),
                      "still_active": (today - days[-1]).days <= 1.5 * nominal,
                      "price_change": round(last - before["amount"], 2) if before else 0,
                      "price_since": at_price[0]["date"]})
    found.sort(key=lambda r: -r["monthly_cost"])
    return {"count": len(found),
            "monthly_total_active": round(sum(r["monthly_cost"] for r in found if r["still_active"]), 2),
            "recurring": found}


def find_leaks(user: dict, start_date: str = "", end_date: str = "") -> dict:
    """Money that may be recoverable: bank fees, charges that look doubled,
    and recurring charges whose price went up."""
    names = _account_names(user)
    rows = _rows(user, start_date, end_date)
    fees = [t for t in rows if t["amount"] > 0 and t["category"] == "BANK_FEES"]

    same = defaultdict(list)
    for t in rows:
        if t["amount"] > 0 and t["category"] not in NOT_SPENDING:
            same[(t["merchant"], round(t["amount"], 2), t["account_id"])].append(t)
    doubles = []
    for group in same.values():
        group.sort(key=lambda t: t["date"])
        for a, b in zip(group, group[1:]):
            if (date.fromisoformat(b["date"]) - date.fromisoformat(a["date"])).days <= 1:
                doubles.append({"merchant": a["merchant"], "amount": round(a["amount"], 2),
                                "dates": [a["date"], b["date"]],
                                "account": names.get(a["account_id"], "")})

    increases = [{"merchant": r["merchant"], "now": r["amount"], "increase": r["price_change"],
                  "since": r["price_since"]}
                 for r in recurring_charges(user)["recurring"] if r["price_change"] > 0]
    return {"bank_fees": {"count": len(fees), "total": round(sum(t["amount"] for t in fees), 2),
                          "transactions": [_view(t, names) for t in fees[:25]]},
            "possible_duplicate_charges": {
                "count": len(doubles), "total": round(sum(d["amount"] for d in doubles), 2),
                "pairs": doubles[:25]},
            "recurring_price_increases": increases,
            "note": "These are leads to check, not confirmed errors."}
