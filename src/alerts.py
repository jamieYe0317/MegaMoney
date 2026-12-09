"""Email alerts: what in a user's money is worth an email right now.

Every alert is computed in code from the same figures the overview shows; no
model writes any of it. Each alert has a key, and a key is sent once, so the
same budget warning or the same deposit is never mailed twice.

Kinds of alert (each can be turned off in Settings):
    budget       a budget is close to its limit, on pace to go over, or over, because of
                 spending after the budget was set or last changed
    money_in     a deposit at or above a set amount (pay, money from a person)
    large_charge a single charge at or above a set amount
    low_balance  a checking or savings account below a set amount
    leads        a bank fee, a charge that looks doubled, or a subscription price rise

Emails carry summary figures only: no account numbers, no full transaction lists.
"""

import hashlib
import re
import secrets
from datetime import date, datetime, timedelta

from . import ledger, planning

KINDS = ("budget", "money_in", "large_charge", "low_balance", "leads")
DEFAULTS = {"email": "", "on": False, "kinds": {k: True for k in KINDS},
            "large_charge": 200.0, "money_in": 100.0, "low_balance": 100.0}
# Transactions older than this are never alerted on, so turning alerts on, or a
# sync that brings in old history, does not send a pile of stale news.
LOOKBACK_DAYS = 7
KEEP_SENT_DAYS = 120
HISTORY = 20
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
# An address is used only once the user has typed in a code sent to it.
CODE_MINUTES, CODE_TRIES, RESEND_SECONDS = 10, 5, 30


def settings(user: dict) -> dict:
    """The user's alert settings, with defaults filled in."""
    saved = user.get("alerts") or {}
    out = {**DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS}}
    out["kinds"] = {**DEFAULTS["kinds"], **(saved.get("kinds") or {})}
    return out


def public(user: dict) -> dict:
    saved = user.get("alerts") or {}
    pending = saved.get("pending")
    return {**settings(user), "since": saved.get("since"), "history": saved.get("history", []),
            "pending": pending and {"email": pending["email"], "expires": pending["expires"],
                                    "sent_at": pending["sent_at"]}}


def update(user: dict, changes: dict, today: date) -> dict:
    """Save new settings. The address is not set here: it is set by verify().
    Returns {"error": ...} when something is not valid."""
    current = settings(user)
    on = bool(changes.get("on", current["on"]))
    if on and not current["email"]:
        return {"error": "Verify your email address to turn alerts on."}
    kinds = {k: bool((changes.get("kinds") or {}).get(k, current["kinds"][k])) for k in KINDS}
    amounts = {}
    for name in ("large_charge", "money_in", "low_balance"):
        try:
            value = round(float(changes.get(name, current[name])), 2)
        except (TypeError, ValueError):
            return {"error": "Amounts must be numbers."}
        if not 0 <= value <= 1_000_000:
            return {"error": "Amounts must be between $0 and $1,000,000."}
        amounts[name] = value
    saved = user.setdefault("alerts", {})
    # Alerts start from the day they are turned on: nothing older is sent.
    if on and not current["on"]:
        saved["since"] = today.isoformat()
    saved.update(on=on, kinds=kinds, **amounts)
    return {"saved": True}


# ---- Verifying the address -------------------------------------------------------

def _digest(salt: str, code: str) -> str:
    return hashlib.sha256(f"{salt}:{code}".encode()).hexdigest()


def start_verify(user: dict, email: str, now: datetime) -> dict:
    """Make a code for this address and keep only its hash. Returns {"code", "email"}
    for the caller to send, or {"error": ...}."""
    email = str(email or "").strip()
    if not email or len(email) > 254 or not EMAIL.fullmatch(email):
        return {"error": "That email address does not look right."}
    saved = user.setdefault("alerts", {})
    if email.lower() == settings(user)["email"].lower():
        return {"error": "That address is already verified."}
    pending = saved.get("pending")
    if pending and pending["email"].lower() == email.lower():
        wait = RESEND_SECONDS - (now - datetime.fromisoformat(pending["sent_at"])).total_seconds()
        if wait > 0:
            return {"error": f"A code was just sent. You can ask for another in {int(wait) + 1} seconds."}
    code, salt = f"{secrets.randbelow(10 ** 6):06d}", secrets.token_hex(8)
    saved["pending"] = {"email": email, "salt": salt, "hash": _digest(salt, code), "tries": 0,
                        "sent_at": now.isoformat(timespec="seconds"),
                        "expires": (now + timedelta(minutes=CODE_MINUTES)).isoformat(timespec="seconds")}
    return {"code": code, "email": email}


def verify(user: dict, code: str, now: datetime) -> dict:
    """Check a typed code. On a match the address becomes the one alerts go to."""
    saved = user.setdefault("alerts", {})
    pending = saved.get("pending")
    if not pending:
        return {"error": "Ask for a code first."}
    if now > datetime.fromisoformat(pending["expires"]):
        saved.pop("pending")
        return {"error": "That code has expired. Send a new one."}
    code = re.sub(r"\D", "", str(code or ""))
    if not secrets.compare_digest(_digest(pending["salt"], code), pending["hash"]):
        pending["tries"] += 1
        left = CODE_TRIES - pending["tries"]
        if left <= 0:
            saved.pop("pending")
            return {"error": "Too many wrong codes. Send a new one."}
        return {"error": f"That code isn't right. {left} {'try' if left == 1 else 'tries'} left."}
    saved.pop("pending")
    saved["email"] = pending["email"]
    return {"verified": pending["email"]}


def cancel_verify(user: dict) -> None:
    (user.get("alerts") or {}).pop("pending", None)


def remove_email(user: dict) -> None:
    """Forget the address; with nowhere to send them, alerts turn off."""
    saved = user.setdefault("alerts", {})
    saved.pop("pending", None)
    saved.update(email="", on=False)


def code_email(code: str) -> tuple[str, str]:
    return (f"MegaMoney code: {code}",
            f"Your MegaMoney verification code is {code}.\n\n"
            f"Type it into Settings to start getting email alerts at this address. "
            f"It expires in {CODE_MINUTES} minutes.\n\n"
            "If you didn't ask for this, ignore this email: nothing will be sent to you.")


def _money(n: float) -> str:
    return f"${n:,.2f}"


def _recent(user: dict, today: date, since: str) -> list[dict]:
    start = max(since, (today - timedelta(days=LOOKBACK_DAYS - 1)).isoformat())
    return [t for t in user["transactions"].values()
            if start <= t["date"] <= today.isoformat() and not t["pending"]]


def _level(spent: float, limit: float) -> int:
    """0 under 80% of a budget, 1 at 80% or more, 2 over it."""
    return 2 if spent > limit else 1 if spent >= 0.8 * limit else 0


def _money_in(t: dict) -> bool:
    """Money that came from outside: pay, other income, or a person paying the user back.
    Moves between the user's own accounts and card payments are not counted."""
    return t["amount"] < 0 and (t["category"] == "INCOME" or ledger.from_apps(t))


def find(user: dict, today: date | None = None) -> list[dict]:
    """Every alert that holds right now, sent before or not: [{key, kind, title, detail}]."""
    today = today or planning._today()
    s = settings(user)
    since = (user.get("alerts") or {}).get("since") or today.isoformat()
    rows = _recent(user, today, since)
    names = ledger._account_names(user)
    found = []

    if s["kinds"]["budget"]:
        month = today.isoformat()[:7]
        month_start = f"{month}-01"
        plans = (user.get("plans") or {}).get("budgets", [])
        for b, line in zip(plans, planning.budget_status(user).get("budgets", [])):
            name, spent, limit = line["name"], line["spent"], line["limit"]
            status, since_note = line["status"], ""
            # Only spending after the budget was set or last changed (and after alerts
            # were turned on) can set off an alert. Lowering a budget below what was
            # already spent this month is not news; the next charge that crosses a
            # line is. A budget that started part-way through the month is judged by
            # how much of it is used, not by the month's pace, which it did not see.
            start = max((b.get("at") or "")[:10], since)
            if start > month_start:
                before = planning._money(planning._spent_rows(
                    user, month_start, start, b.get("category", ""), b.get("terms", [])))
                level = _level(spent, limit)
                if level <= _level(before, limit):
                    continue
                status = "over" if level == 2 else "close to the limit"
                since_note = f" {_money(spent - before)} of that came after {start}."
            if status == "over":
                found.append({"key": f"budget-over:{b['id']}:{month}", "kind": "budget",
                              "title": f"{name}: over budget",
                              "detail": f"You've spent {_money(spent)} of your {_money(limit)} {name} "
                                        f"budget this month, {_money(spent - limit)} over.{since_note}"})
            elif status in ("close to the limit", "on pace to go over"):
                pace = (f"At this pace you'll reach about {_money(line['projected_month_end'])} by the end "
                        f"of the month." if status == "on pace to go over" else
                        f"{_money(line['left'])} is left for the rest of the month.")
                found.append({"key": f"budget-near:{b['id']}:{month}", "kind": "budget",
                              "title": f"{name}: {line['percent_used']:.0f}% of budget used",
                              "detail": f"You've spent {_money(spent)} of your {_money(limit)} {name} "
                                        f"budget this month.{since_note} {pace}"})

    if s["kinds"]["money_in"]:
        for t in sorted(rows, key=lambda t: t["date"]):
            if _money_in(t) and -t["amount"] >= s["money_in"]:
                found.append({"key": f"in:{t['id']}", "kind": "money_in",
                              "title": f"{_money(-t['amount'])} came in from {t['merchant']}",
                              "detail": f"A deposit of {_money(-t['amount'])} from {t['merchant']} on "
                                        f"{t['date']}, into {names.get(t['account_id'], 'your account')}."})

    if s["kinds"]["large_charge"]:
        for t in sorted(rows, key=lambda t: t["date"]):
            if ledger.spent(t) and t["amount"] >= s["large_charge"]:
                found.append({"key": f"large:{t['id']}", "kind": "large_charge",
                              "title": f"{_money(t['amount'])} at {t['merchant']}",
                              "detail": f"A charge of {_money(t['amount'])} at {t['merchant']} on {t['date']}, "
                                        f"on {names.get(t['account_id'], 'your account')}. "
                                        f"If you don't recognize it, call your bank."})

    if s["kinds"]["low_balance"]:
        week = "%d-W%02d" % today.isocalendar()[:2]
        for a in user["accounts"]:
            cash = a["available"] if a["available"] is not None else a["balance"]
            if a["type"] == "depository" and cash is not None and cash < s["low_balance"]:
                found.append({"key": f"low:{a['id']}:{week}", "kind": "low_balance",
                              "title": f"{names[a['id']]} is down to {_money(cash)}",
                              "detail": f"{names[a['id']]} has {_money(cash)} available, under the "
                                        f"{_money(s['low_balance'])} you asked to hear about."})

    if s["kinds"]["leads"]:
        start = min((t["date"] for t in rows), default=today.isoformat())
        leaks = ledger.find_leaks(user, start, today.isoformat())
        for t in leaks["bank_fees"]["transactions"]:
            found.append({"key": f"fee:{t['id']}", "kind": "leads",
                          "title": f"A {_money(t['amount'])} bank fee",
                          "detail": f"{t['merchant']} charged a {_money(t['amount'])} fee on {t['date']}. "
                                    f"Banks often refund a fee if you call and ask."})
        for d in leaks["possible_duplicate_charges"]["pairs"]:
            found.append({"key": f"double:{d['merchant']}:{d['amount']}:{d['dates'][1]}", "kind": "leads",
                          "title": f"{d['merchant']} may have charged you twice",
                          "detail": f"Two charges of {_money(d['amount'])} at {d['merchant']}, on "
                                    f"{d['dates'][0]} and {d['dates'][1]}. Worth checking with the merchant."})
        for r in ledger.find_leaks(user)["recurring_price_increases"]:
            if r["since"] >= since:
                found.append({"key": f"rise:{r['merchant']}:{r['since']}", "kind": "leads",
                              "title": f"{r['merchant']} went up by {_money(r['increase'])}",
                              "detail": f"{r['merchant']} now charges {_money(r['now'])}, "
                                        f"{_money(r['increase'])} more than before, since {r['since']}."})
    return found


def due(user: dict, today: date | None = None) -> list[dict]:
    """The alerts not sent yet, when alerts are on."""
    s = settings(user)
    if not (s["on"] and s["email"]):
        return []
    sent = (user.get("alerts") or {}).get("sent", {})
    return [a for a in find(user, today) if a["key"] not in sent]


def compose(alerts: list[dict], app_url: str) -> tuple[str, str]:
    """The subject and plain-text body of one email holding these alerts."""
    subject = (f"MegaMoney: {alerts[0]['title']}" if len(alerts) == 1
               else f"MegaMoney: {len(alerts)} things worth a look")
    lines = []
    for a in alerts:
        lines += [a["title"], a["detail"], ""]
    lines += [f"Ask MegaMoney about any of these: {app_url}", "",
              "MegaMoney can only read your bank: it cannot move money or cancel anything.",
              "To change or stop these emails, open Settings in MegaMoney."]
    return subject, "\n".join(lines)


def record(user: dict, alerts: list[dict], subject: str, at: str, error: str = "") -> None:
    """Mark alerts as sent and add the email to the history shown in Settings.
    Alerts that could not be delivered are still marked, so they are not retried
    forever; they stay listed in Settings with the reason."""
    saved = user.setdefault("alerts", {})
    sent = saved.setdefault("sent", {})
    for a in alerts:
        sent[a["key"]] = at[:10]
    cutoff = (date.fromisoformat(at[:10]) - timedelta(days=KEEP_SENT_DAYS)).isoformat()
    saved["sent"] = {k: v for k, v in sent.items() if v >= cutoff}
    entry = {"at": at, "subject": subject, "delivered": not error, "error": error,
             "items": [{"kind": a["kind"], "title": a["title"], "detail": a["detail"]} for a in alerts]}
    saved["history"] = ([entry] + saved.get("history", []))[:HISTORY]
