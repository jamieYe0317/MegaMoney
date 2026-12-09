"""Planning on top of the ledger: budgets, goals, bills coming up, what-ifs,
cash flow, net worth, loan payoff, a summary of recent activity, and charts.

Every number is computed here, in code; the model only picks what to ask for.
Budgets and goals are the user's own plans, saved in user["plans"]:

  budget  {id, name, limit, category, terms, at}   a monthly spending limit
  goal    {id, name, target, saved, deadline, at}  money to put aside by a date

Like memory, plans are the only thing these tools change. Nothing here can
touch the bank.
"""

import calendar
import math
import re
import secrets
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from . import ledger, memory, places

MAX_PLANS = 30
CHART_CATEGORIES = 8   # bars in a category chart; the rest go in "Other"


def _today() -> date:
    return ledger.date.today()


def _plans(user: dict) -> dict:
    plans = user.setdefault("plans", {})
    plans.setdefault("budgets", [])
    plans.setdefault("goals", [])
    return plans


def _add_months(d: date, n: int) -> date:
    month = d.month - 1 + n
    year, month = d.year + month // 12, month % 12 + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def _month_bounds(month: str) -> tuple[str, str]:
    year, m = map(int, month.split("-"))
    return f"{month}-01", f"{month}-{calendar.monthrange(year, m)[1]:02d}"


def _matches(t: dict, category: str, terms: list[str]) -> bool:
    """A transaction in the category (broad or detailed), or holding one of the terms."""
    hit_category = bool(category) and (t["category"] == category or t["subcategory"].startswith(category))
    text = f"{t['merchant']} {t['description']}".lower()
    hit_term = any(term in text for term in terms)
    if category and terms:
        return hit_category or hit_term
    return hit_category if category else hit_term if terms else True


def _clean_terms(terms) -> list[str]:
    terms = [terms] if isinstance(terms, str) else terms or []
    return [str(term).lower().strip()[:40] for term in terms if str(term).strip()][:10]


def _clean_category(category: str) -> str:
    return re.sub(r"[^A-Z_]", "", str(category or "").upper().replace(" ", "_"))[:60]


def _spent_rows(user: dict, start: str, end: str, category: str = "", terms=()) -> list[dict]:
    return [t for t in user["transactions"].values()
            if start <= t["date"] <= end and ledger.spent(t) and _matches(t, category, list(terms))]


def _money(rows) -> float:
    return round(sum(t["amount"] for t in rows), 2)


# ---- Budgets -------------------------------------------------------------------

def _budget_line(user: dict, b: dict, month: str) -> dict:
    start, end = _month_bounds(month)
    rows = _spent_rows(user, start, end, b.get("category", ""), b.get("terms", []))
    spent = _money(rows)
    today = _today()
    days = calendar.monthrange(int(month[:4]), int(month[5:]))[1]
    current = month == today.isoformat()[:7]
    projected = round(spent / today.day * days, 2) if current and today.day else spent
    percent = round(100 * spent / b["limit"], 1) if b["limit"] else 0
    status = ("over" if spent > b["limit"] else
              "on pace to go over" if current and projected > b["limit"] else
              "close to the limit" if percent >= 80 else "on track")
    top = defaultdict(float)
    for t in rows:
        top[t["merchant"]] += t["amount"]
    return {"name": b["name"], "limit": b["limit"], "spent": spent, "left": round(b["limit"] - spent, 2),
            "percent_used": percent, "projected_month_end": projected, "status": status,
            "counts": b.get("category") or ", ".join(b.get("terms", [])),
            "top_merchants": [{"merchant": m, "spent": round(v, 2)}
                              for m, v in sorted(top.items(), key=lambda kv: -kv[1])[:5]]}


def budget_status(user: dict, month: str = "") -> dict:
    """Each budget against what was spent in a month (this month by default)."""
    month = month[:7] if month else _today().isoformat()[:7]
    if not re.fullmatch(r"\d{4}-\d{2}", month):
        return {"error": "month must be YYYY-MM."}
    budgets = _plans(user)["budgets"]
    if not budgets:
        return {"month": month, "budgets": [], "note": "No budgets saved. The user can set one, "
                                                       "e.g. 'a $300 monthly budget for eating out'."}
    return {"month": month, "budgets": [_budget_line(user, b, month) for b in budgets],
            "note": "spent counts charges in the month so far; projected_month_end assumes the "
                    "same pace for the rest of the month."}


def set_budget(user: dict, name: str, monthly_limit: float, category: str = "", terms=None) -> dict:
    """Save a monthly budget, or replace the one with the same name."""
    name = " ".join(str(name or "").split())[:60]
    if not name:
        return {"error": "Give the budget a name, e.g. Eating out."}
    try:
        limit = round(float(monthly_limit), 2)
    except (TypeError, ValueError):
        return {"error": "monthly_limit must be a number."}
    if limit <= 0:
        return {"error": "monthly_limit must be more than 0."}
    category, terms = _clean_category(category), _clean_terms(terms)
    if not (category or terms):
        terms = [name.lower()]
    plans = _plans(user)
    kept = [b for b in plans["budgets"] if b["name"].lower() != name.lower()]
    if len(kept) >= MAX_PLANS:
        return {"error": f"At most {MAX_PLANS} budgets can be saved."}
    replaced = len(kept) < len(plans["budgets"])
    budget = {"id": secrets.token_hex(3), "name": name, "limit": limit, "category": category,
              "terms": terms, "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    plans["budgets"] = kept + [budget]
    month = _today().isoformat()[:7]
    return {"saved": True, "id": budget["id"], "replaced_old_one": replaced, "budget": budget,
            "this_month": _budget_line(user, budget, month)}


# ---- Goals ---------------------------------------------------------------------

def _parse_deadline(deadline: str) -> date | None:
    deadline = str(deadline or "").strip()
    try:
        if re.fullmatch(r"\d{4}-\d{2}", deadline):
            year, month = map(int, deadline.split("-"))
            return date(year, month, calendar.monthrange(year, month)[1])
        return date.fromisoformat(deadline)
    except ValueError:
        return None


def _goal_line(g: dict) -> dict:
    today, deadline = _today(), date.fromisoformat(g["deadline"])
    months = max(1, (deadline.year - today.year) * 12 + deadline.month - today.month)
    left = max(0.0, round(g["target"] - g.get("saved", 0), 2))
    return {"name": g["name"], "target": g["target"], "saved": g.get("saved", 0), "still_needed": left,
            "deadline": g["deadline"], "months_left": months,
            "monthly_needed": round(math.ceil(100 * left / months) / 100, 2),
            "percent_saved": round(100 * g.get("saved", 0) / g["target"], 1) if g["target"] else 0}


def set_goal(user: dict, name: str, target: float, deadline: str, saved: float = 0) -> dict:
    """Save a savings goal, or update the one with the same name."""
    name = " ".join(str(name or "").split())[:60]
    if not name:
        return {"error": "Give the goal a name, e.g. Japan trip."}
    try:
        target, saved = round(float(target), 2), round(float(saved or 0), 2)
    except (TypeError, ValueError):
        return {"error": "target and saved must be numbers."}
    if target <= 0 or saved < 0:
        return {"error": "target must be more than 0 and saved 0 or more."}
    when = _parse_deadline(deadline)
    if not when:
        return {"error": "deadline must be YYYY-MM-DD or YYYY-MM."}
    if when <= _today():
        return {"error": "The deadline has to be in the future."}
    plans = _plans(user)
    kept = [g for g in plans["goals"] if g["name"].lower() != name.lower()]
    if len(kept) >= MAX_PLANS:
        return {"error": f"At most {MAX_PLANS} goals can be saved."}
    goal = {"id": secrets.token_hex(3), "name": name, "target": target, "saved": saved,
            "deadline": when.isoformat(), "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    plans["goals"] = kept + [goal]
    return {"saved": True, "id": goal["id"], "goal": _goal_line(goal)}


def goal_status(user: dict) -> dict:
    goals = _plans(user)["goals"]
    return {"goals": [_goal_line(g) for g in goals],
            "note": "monthly_needed spreads what is still needed evenly over the months left, "
                    "counting the deadline's month." if goals else "No goals saved."}


def remove_plan(user: dict, kind: str, name: str) -> dict:
    """Delete a budget or goal by name or id."""
    key = {"budget": "budgets", "goal": "goals"}.get(kind)
    if not key:
        return {"error": "kind must be budget or goal."}
    items = _plans(user)[key]
    found = next((p for p in items if p["id"] == name or p["name"].lower() == str(name).lower()), None)
    if not found:
        return {"error": f"No {kind} named {name}. Saved: {[p['name'] for p in items]}."}
    items.remove(found)
    return {"removed": True, "kind": kind, "name": found["name"]}


# ---- Bills coming up, and whether the cash covers them -----------------------

def _next_dates(last: date, cadence: str, after: date, until: date) -> list[date]:
    nominal = ledger.CADENCES[cadence][0]
    found, k = [], 1
    while k < 400:
        d = _add_months(last, k) if cadence == "monthly" else _add_months(last, 12 * k) \
            if cadence == "yearly" else last + timedelta(days=nominal * k)
        if d > until:
            break
        if d > after:
            found.append(d)
        k += 1
    return found


def _income_streams(user: dict) -> list[dict]:
    """Money in that repeats at a steady interval (paychecks), with its cadence."""
    names, by_source = ledger._account_names(user), defaultdict(list)
    for t in user["transactions"].values():
        if t["amount"] < 0 and t["category"] == "INCOME" and not t["pending"]:
            by_source[t["merchant"]].append(t)
    streams = []
    for source, rows in by_source.items():
        rows.sort(key=lambda t: t["date"])
        days = [date.fromisoformat(t["date"]) for t in rows]
        gaps = [(b - a).days for a, b in zip(days, days[1:])]
        cadence = next((name for name, (_, low, high) in ledger.CADENCES.items()
                        if gaps and sum(low <= g <= high for g in gaps) >= 0.6 * len(gaps)), None)
        if cadence and len(rows) >= 3:
            streams.append({"source": source, "cadence": cadence, "amount": round(-rows[-1]["amount"], 2),
                            "last": days[-1], "account": names.get(rows[-1]["account_id"], "")})
    return streams


def upcoming_bills(user: dict, days: int = 14) -> dict:
    """Recurring charges expected in the next `days` days, the paychecks expected,
    and for each bank account whether its available cash covers the bills taken
    from it before money comes in."""
    days = max(1, min(int(days or 14), 90))
    today = _today()
    until = today + timedelta(days=days)
    bills = []
    for r in ledger.recurring_charges(user, today)["recurring"]:
        if not r["still_active"]:
            continue
        for d in _next_dates(date.fromisoformat(r["last_charge"]), r["cadence"], today, until):
            bills.append({"date": d.isoformat(), "merchant": r["merchant"], "amount": r["amount"],
                          "cadence": r["cadence"], "account": r.get("account", "")})
    bills.sort(key=lambda b: (b["date"], -b["amount"]))
    incoming = []
    for s in _income_streams(user):
        # Look a little further ahead, so a paycheck just after the window still shows.
        for d in _next_dates(s["last"], s["cadence"], today, until + timedelta(days=31)):
            incoming.append({"date": d.isoformat(), "source": s["source"], "amount": s["amount"],
                             "account": s["account"]})
    incoming.sort(key=lambda i: i["date"])

    checks = []
    for a in user["accounts"]:
        if a["type"] != "depository":
            continue
        name = ledger._account_names(user)[a["id"]]
        own = [b for b in bills if b["account"] == name]
        if not own:
            continue
        cash = a["available"] if a["available"] is not None else a["balance"] or 0
        events = sorted([(b["date"], 1, -b["amount"], b["merchant"]) for b in own] +
                        [(i["date"], 0, i["amount"], i["source"]) for i in incoming
                         if i["account"] == name and i["date"] <= until.isoformat()])
        running, lowest, lowest_on, first_short = cash, cash, today.isoformat(), None
        for when, _, change, what in events:
            running = round(running + change, 2)
            if running < lowest:
                lowest, lowest_on = running, when
            if running < 0 and not first_short:
                first_short = {"date": when, "bill": what, "amount": -change}
        next_pay = next((i for i in incoming if i["account"] == name), None)
        line = {"account": name, "available_now": cash, "bills_from_it": _money(own),
                "lowest_balance": lowest, "lowest_on": lowest_on,
                "short_by": round(-lowest, 2) if lowest < 0 else 0,
                "next_money_in": next_pay}
        if first_short:
            line["warning"] = (f"{first_short['bill']} (${first_short['amount']:,.2f}) on {first_short['date']} "
                               f"would take {name.split(' ••')[0]} below zero: it has ${cash:,.2f} available "
                               f"and ${_money(own):,.2f} in bills coming"
                               + (f", with ${next_pay['amount']:,.2f} coming in on {next_pay['date']}"
                                  if next_pay else "") + ".")
        checks.append(line)
    return {"from": today.isoformat(), "to": until.isoformat(), "bills": bills, "total": _money(bills),
            "money_expected_in": [i for i in incoming if i["date"] <= until.isoformat()],
            "next_money_in": incoming[0] if incoming else None,
            "cash_check": checks,
            "note": "Bills are recurring charges projected from their past dates and last amount; "
                    "card bills are paid later from the card, so only bills taken straight from a "
                    "bank account are checked against its cash. A yearly charge seen once is not "
                    "known to repeat."}


# ---- What-ifs, cash flow, net worth, payoff ------------------------------------

def what_if(user: dict, cut_percent: float, category: str = "", terms=None, months: int = 12) -> dict:
    """What cutting spending on a category or merchants by cut_percent would save,
    from the average over the last `months` months."""
    try:
        cut = float(cut_percent)
    except (TypeError, ValueError):
        return {"error": "cut_percent must be a number, e.g. 50."}
    if not 0 < cut <= 100:
        return {"error": "cut_percent must be between 0 and 100."}
    category, terms = _clean_category(category), _clean_terms(terms)
    if not (category or terms):
        return {"error": "Give a category or terms (merchant names) to cut."}
    months = max(1, min(int(months or 12), 24))
    today = _today()
    start = _add_months(today, -months)
    rows = _spent_rows(user, start.isoformat(), today.isoformat(), category, terms)
    first = ledger.coverage(user)["first_date"]
    covered = months
    if first and date.fromisoformat(first) > start + timedelta(days=31):
        covered = max(1.0, (today - date.fromisoformat(first)).days / 30.44)
    spent = _money(rows)
    monthly = spent / covered
    return {"looked_at": f"{start.isoformat()} to {today.isoformat()}", "months_of_data": round(covered, 1),
            "spent_in_that_time": spent, "charges": len(rows), "monthly_average": round(monthly, 2),
            "cut_percent": cut, "monthly_saving": round(monthly * cut / 100, 2),
            "yearly_saving": round(monthly * 12 * cut / 100, 2),
            "merchants": sorted({t["merchant"] for t in rows})[:15]}


def cash_flow(user: dict, start_date: str = "", end_date: str = "", months: int = 6) -> dict:
    """Income, spending and what was left, month by month."""
    today = _today()
    end = end_date or today.isoformat()
    start = start_date or _add_months(date.fromisoformat(end), -(max(1, min(int(months or 6), 24)) - 1)) \
        .isoformat()[:7] + "-01"
    by_month = defaultdict(lambda: {"income": 0.0, "other_money_in": 0.0, "spending": 0.0})
    for t in user["transactions"].values():
        if not start <= t["date"] <= end:
            continue
        m = by_month[t["date"][:7]]
        if t["amount"] < 0 and t["category"] == "INCOME":
            m["income"] -= t["amount"]
        elif t["amount"] < 0 and t["category"] != "TRANSFER_IN":
            m["other_money_in"] -= t["amount"]
        elif ledger.spent(t):
            m["spending"] += t["amount"]
    lines = []
    for month in sorted(by_month):
        m = {k: round(v, 2) for k, v in by_month[month].items()}
        net = round(m["income"] - m["spending"], 2)
        lines.append({"month": month, **m, "left_over": net,
                      "savings_rate_percent": round(100 * net / m["income"], 1) if m["income"] else None})
    income, spending = sum(m["income"] for m in lines), sum(m["spending"] for m in lines)
    return {"start_date": start, "end_date": end, "months": lines,
            "total_income": round(income, 2), "total_spending": round(spending, 2),
            "total_left_over": round(income - spending, 2),
            "savings_rate_percent": round(100 * (income - spending) / income, 1) if income else None,
            "note": "income is money in labeled as income (paychecks). other_money_in is refunds and "
                    "money from people; transfers between the user's own accounts are left out. "
                    "savings_rate_percent = left_over / income."}


def net_worth(user: dict) -> dict:
    """What the user holds minus what they owe, from current balances."""
    held, owed = [], []
    for a in user["accounts"]:
        line = {"account": ledger._account_names(user)[a["id"]], "type": a["subtype"] or a["type"],
                "balance": round(a["balance"] or 0, 2)}
        if a["type"] in ("credit", "loan"):
            owed.append(line)
        elif a["type"] in ("depository", "investment", "brokerage"):
            held.append(line)
    assets, debts = round(sum(a["balance"] for a in held), 2), round(sum(a["balance"] for a in owed), 2)
    return {"assets": assets, "debts": debts, "net_worth": round(assets - debts, 2),
            "accounts_held": held, "accounts_owed": owed,
            "note": "From the balances the bank reports today. Things outside these accounts "
                    "(a car, a home's value) are not counted."}


def payoff_plan(user: dict, account: str, apr: float, monthly_payment: float) -> dict:
    """When a loan or card balance is paid off at a given rate and payment."""
    found = [a for a in user["accounts"] if a["type"] in ("loan", "credit")
             and str(account).lower() in ledger._account_names(user)[a["id"]].lower()]
    if not found:
        owed = [ledger._account_names(user)[a["id"]] for a in user["accounts"] if a["type"] in ("loan", "credit")]
        return {"error": f"No loan or card matches {account!r}. Debts on file: {owed}."}
    a = found[0]
    try:
        rate, payment = float(apr), float(monthly_payment)
    except (TypeError, ValueError):
        return {"error": "apr and monthly_payment must be numbers."}
    rate = rate / 100 if rate > 1 else rate   # 6 and 0.06 both mean 6%
    balance, r = float(a["balance"] or 0), rate / 12
    if payment <= balance * r:
        return {"error": f"${payment:,.2f} a month does not cover the interest "
                         f"(${balance * r:,.2f} a month): the balance would never go down."}
    months, interest = 0, 0.0
    while balance > 0.005 and months < 1200:
        charge = balance * r
        interest += charge
        balance = balance + charge - payment
        months += 1
    paid_off = _add_months(_today(), months)
    return {"account": ledger._account_names(user)[a["id"]], "balance_now": a["balance"], "apr_percent": round(rate * 100, 3),
            "monthly_payment": payment, "months": months,
            "years_and_months": f"{months // 12} years and {months % 12} months",
            "paid_off_by": paid_off.isoformat()[:7], "total_interest": round(interest, 2),
            "total_paid": round(interest + float(a["balance"] or 0), 2),
            "note": "Assumes the rate stays the same, a payment every month starting next month, "
                    "and no new charges. The APR came from the user, not the bank."}


# ---- A summary of recent activity ----------------------------------------------

def digest(user: dict, days: int = 7) -> dict:
    """What happened in the last `days` days that is worth a look."""
    days = max(1, min(int(days or 7), 62))
    today = _today()
    start = (today - timedelta(days=days - 1)).isoformat()
    end = today.isoformat()
    names = ledger._account_names(user)
    rows = _spent_rows(user, start, end)
    first_seen = {}
    for t in sorted(user["transactions"].values(), key=lambda t: t["date"]):
        if ledger.spent(t):
            first_seen.setdefault(t["merchant"], t["date"])
    new = [ledger._view(t, names) for t in sorted(rows, key=lambda t: t["date"])
           if first_seen[t["merchant"]] >= start]
    # The same window in each of the 8 periods before, for a typical amount.
    earlier = []
    for k in range(1, 9):
        s = (today - timedelta(days=days * (k + 1) - 1)).isoformat()
        e = (today - timedelta(days=days * k)).isoformat()
        earlier.append(_money(_spent_rows(user, s, e)))
    leaks = ledger.find_leaks(user, start, end)
    rises = [r for r in ledger.find_leaks(user)["recurring_price_increases"] if r["since"] >= start]
    budgets = [b for b in budget_status(user).get("budgets", []) if b["status"] != "on track"]
    soon = upcoming_bills(user, 7)
    return {"from": start, "to": end, "spent": _money(rows), "charges": len(rows),
            "typical_for_this_many_days": round(sum(earlier) / len(earlier), 2),
            "largest_charges": [ledger._view(t, names) for t in sorted(rows, key=lambda t: -t["amount"])[:3]],
            "new_merchants": new[:10],
            "possible_duplicate_charges": leaks["possible_duplicate_charges"]["pairs"],
            "bank_fees": leaks["bank_fees"]["transactions"],
            "price_increases": rises,
            "budgets_to_watch": budgets,
            "bills_next_7_days": soon["bills"],
            "cash_warnings": [c["warning"] for c in soon["cash_check"] if c.get("warning")],
            "note": "new_merchants are merchants charged for the first time in this window: a new "
                    "subscription, a one-off or something to check. Leads are to check, not proven errors."}


# ---- Charts ------------------------------------------------------------------------

CHART_KINDS = ("spending_by_month", "spending_by_category", "cash_flow", "budgets", "net_worth")


BUBBLES = 40   # the most merchants sent for the start page's picture; the page draws as many as fit


def everyday_spending(user: dict, days: int = 30) -> dict | None:
    """The start page's picture: what the last days went on, by merchant. Rent
    and charges that repeat on their own (subscriptions, insurance, a landlord
    paid the same sum every month) are left out: they would fill the picture,
    and they are not what the user chose to spend this month."""
    end = _today()
    start = (end - timedelta(days=days - 1)).isoformat()
    automatic = ledger.recurring_ids(user)
    merchants = defaultdict(float)
    for t in _spent_rows(user, start, end.isoformat()):
        if t["id"] not in automatic and t["subcategory"] != "RENT_AND_UTILITIES_RENT":
            merchants[t["merchant"]] += t["amount"]
    top = sorted(merchants.items(), key=lambda kv: -kv[1])[:BUBBLES]
    if not top:
        return None
    logos = ledger.logos(user)
    return {"type": "bubble", "title": f"Everyday spending by merchant · {start} to {end.isoformat()}",
            "labels": [name for name, _ in top], "unit": "USD",
            "series": [{"name": "Spending", "values": [round(v, 2) for _, v in top]}],
            "logos": [logos.get(name, "") for name, _ in top]}


def spending_by_city(user: dict) -> dict | None:
    """The map: what was spent in each city over all the history on file. Only
    purchases the bank gives a city for can be on it, so what is left out is
    counted too. None when no purchase has a city that can be placed."""
    cities, elsewhere = defaultdict(list), []
    rows = [t for t in user["transactions"].values() if ledger.spent(t)]
    for t in rows:
        place = t.get("place") or {}
        spot = places.find(place.get("city", ""), place.get("region", ""))
        if spot:
            cities[spot].append(t)   # by spot, so two spellings of one city are one bubble
        else:
            elsewhere.append(t)
    if not cities:
        return None
    found = []
    for (lat, lon), bought in cities.items():
        merchants = defaultdict(float)
        for t in bought:
            merchants[t["merchant"]] += t["amount"]
        found.append({"city": ledger._city(bought[0]), "lat": lat, "lon": lon, "spent": _money(bought),
                      "purchases": len(bought), "top": sorted(merchants, key=lambda m: -merchants[m])[:3]})
    return {"cities": sorted(found, key=lambda c: -c["spent"]), "from": min(t["date"] for t in rows),
            "to": max(t["date"] for t in rows),
            "not_shown": {"purchases": len(elsewhere), "spent": _money(elsewhere)}}


def chart(user: dict, kind: str, start_date: str = "", end_date: str = "", category: str = "",
          terms=None) -> dict:
    """The data for a chart, computed here. The page draws it under the answer."""
    category, terms = _clean_category(category), _clean_terms(terms)
    cov = ledger.coverage(user)
    start, end = start_date or cov["first_date"] or "", end_date or cov["last_date"] or ""
    focus = " ".join(filter(None, [category.lower().replace("_", " "), ", ".join(terms)]))
    if kind == "spending_by_month":
        months = defaultdict(float)
        for t in _spent_rows(user, start, end, category, terms):
            months[t["date"][:7]] += t["amount"]
        labels = sorted(months)
        spec = {"type": "bar", "title": f"Spending by month{f' · {focus}' if focus else ''}",
                "labels": labels, "series": [{"name": "Spending", "values": [round(months[m], 2) for m in labels]}]}
    elif kind == "spending_by_category":
        groups = defaultdict(float)
        for t in _spent_rows(user, start, end, category, terms):
            groups[t["subcategory"] or t["category"] if category else t["category"]] += t["amount"]
        ranked = sorted(groups.items(), key=lambda kv: -kv[1])
        top, rest = ranked[:CHART_CATEGORIES], ranked[CHART_CATEGORIES:]
        if rest:
            top.append(("Other", sum(v for _, v in rest)))
        spec = {"type": "hbar", "title": f"Where the money went · {start} to {end}",
                "labels": [k for k, _ in top],
                "series": [{"name": "Spending", "values": [round(v, 2) for _, v in top]}]}
    elif kind == "cash_flow":
        flow = cash_flow(user, start_date, end_date, months=12)["months"]
        spec = {"type": "bar", "title": "Money in and out by month", "labels": [m["month"] for m in flow],
                "series": [{"name": "Income", "values": [m["income"] for m in flow]},
                           {"name": "Spending", "values": [m["spending"] for m in flow]}]}
    elif kind == "budgets":
        lines = budget_status(user).get("budgets", [])
        if not lines:
            return {"error": "No budgets saved, so there is nothing to chart."}
        spec = {"type": "progress", "title": f"Budgets · {_today().isoformat()[:7]}",
                "labels": [b["name"] for b in lines],
                "series": [{"name": "Spent", "values": [b["spent"] for b in lines]},
                           {"name": "Limit", "values": [b["limit"] for b in lines]}]}
    elif kind == "net_worth":
        worth = net_worth(user)
        spec = {"type": "hbar", "title": f"Net worth ${worth['net_worth']:,.2f}",
                "labels": [a["account"] for a in worth["accounts_held"] + worth["accounts_owed"]],
                "series": [{"name": "Balance", "values": [a["balance"] for a in worth["accounts_held"]]
                            + [-a["balance"] for a in worth["accounts_owed"]]}]}
    else:
        return {"error": f"kind must be one of {list(CHART_KINDS)}."}
    if not spec["labels"]:
        return {"error": "Nothing to chart for those dates and filters."}
    spec.update(kind=kind, unit="USD")
    return {"chart": spec, "drawn": True,
            "note": "The chart is shown to the user under your answer. Describe what it shows in a "
                    "sentence or two, using these numbers; do not list every bar."}


# ---- Spending habits and red flags ---------------------------------------------
# Habits are found from categories and merchant names. Each comes with what it
# costs a month and a year, and a suggestion. A few suggestions need a price
# that is not in the bank data (a coffee machine, a meal cooked at home): those
# are ESTIMATES, named as such, so the model can quote them and say what they are.

HABITS = {   # name: (Plaid subcategories, words in the merchant or bank line)
    "Food delivery": ((), ("doordash", "uber eats", "grubhub", "seamless", "postmates", "caviar")),
    "Coffee shops": (("FOOD_AND_DRINK_COFFEE",), ("starbucks", "dunkin", "blue bottle", "coffee", "cafe")),
    "Clothes and shopping": (("GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES",), ()),
    "Rides": (("TRANSPORTATION_TAXIS_AND_RIDE_SHARES",), ("lyft", "uber *trip")),
    "Bars and nights out": (("FOOD_AND_DRINK_BEER_WINE_AND_LIQUOR",), ()),
    "Betting": (("ENTERTAINMENT_CASINOS_AND_GAMBLING",), ("draftkings", "fanduel", "betmgm", "sportsbook")),
}
SERVICE_TYPES = {   # recurring services that do the same job
    "video streaming": ("netflix", "hulu", "disney", "max", "youtube premium", "peacock", "paramount", "apple tv"),
    "music streaming": ("spotify", "apple music", "tidal", "amazon music", "youtube music"),
    "fitness": ("equinox", "planet fitness", "classpass", "peloton", "gym", "fitness", "crunch", "orangetheory"),
}
BNPL = ("klarna", "afterpay", "affirm", "sezzle", "zip pay")
ESTIMATE = {"coffee_machine": 150.00, "home_cup": 0.60, "home_meal": 6.00}


def _habit(t: dict) -> str | None:
    text = f"{t['merchant']} {t['description']}".lower()
    for name, (subs, words) in HABITS.items():
        if t["subcategory"] in subs or any(w in text for w in words):
            return name
    return None


def _pattern(items: list[dict], start: date, end: date) -> dict:
    """How often a habit happens, read from the dates of its charges: on how
    many workdays, how many times a day, and on weekends."""
    per_day = {}
    for t in items:
        per_day[t["date"]] = per_day.get(t["date"], 0) + 1
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    work = [d.isoformat() for d in days if d.weekday() < 5]
    rest = [d.isoformat() for d in days if d.weekday() >= 5]
    per_workday = sum(per_day.get(d, 0) for d in work) / max(1, len(work))
    two_plus = 100 * sum(per_day.get(d, 0) >= 2 for d in work) / max(1, len(work))
    per_weekend_day = sum(per_day.get(d, 0) for d in rest) / max(1, len(rest))
    active = 100 * len(per_day) / max(1, len(days))
    per_week = len(items) / max(1, len(days)) * 7
    if two_plus >= 60:
        text = "twice a day on workdays" + (", and most weekend days too" if per_weekend_day >= 0.5 else "")
    elif per_workday >= 0.8 or active >= 70:
        text = "about once a day"
    elif per_week >= 1:
        text = f"about {per_week:.1f} times a week"
    else:
        text = f"about {per_week * 52 / 12:.1f} times a month"
    return {"pattern": text, "per_workday": round(per_workday, 2), "workdays_with_2_or_more_percent": round(two_plus),
            "per_weekend_day": round(per_weekend_day, 2), "days_with_a_purchase_percent": round(active),
            "per_week": round(per_week, 1)}


def _covered(items: list[dict], cover: dict) -> tuple[int, float]:
    """How many of these charges, and how much, a profile cover pays back:
    the first so many each week, or up to so much each month."""
    count, amount = 0, 0.0
    if cover.get("per_week"):
        used = {}
        for t in sorted(items, key=lambda t: (t["date"], t["id"])):
            week = date.fromisoformat(t["date"]).isocalendar()[:2]
            if used.get(week, 0) < cover["per_week"]:
                used[week] = used.get(week, 0) + 1
                count, amount = count + 1, amount + t["amount"]
    elif cover.get("monthly_amount"):
        room = {}
        for t in sorted(items, key=lambda t: (t["date"], t["id"])):
            left = room.setdefault(t["date"][:7], cover["monthly_amount"])
            part = min(left, t["amount"])
            if part > 0:
                room[t["date"][:7]] = left - part
                amount += part
                count += part >= t["amount"]
    return count, amount


def spending_habits(user: dict, months: int = 12) -> dict:
    """Habits and red flags, found from the transactions themselves (how often,
    on which days, how much), over the last `months` months: a whole year by
    default. With a full year on file, yearly costs are the real twelve-month
    totals; with less, they are projected and say so."""
    months = max(1, min(int(months or 12), 12))
    today = _today()
    start = _add_months(today, -months)
    first = ledger.coverage(user)["first_date"]
    if first and date.fromisoformat(first) > start:   # less history than asked for
        start = date.fromisoformat(first)
    days = max(1, (today - start).days)
    span = days / 30.44                                 # months actually covered
    full_year = span >= 11.5
    rows = [t for t in user["transactions"].values() if start.isoformat() <= t["date"] <= today.isoformat()]
    spent_rows = [t for t in rows if ledger.spent(t)]
    income_total = -sum(t["amount"] for t in rows if t["amount"] < 0 and t["category"] == "INCOME")
    spending_total = sum(t["amount"] for t in spent_rows)
    income, spending = income_total / span, spending_total / span
    flags = []

    def flag(name, severity, what, cost, suggestion, yearly=None, yearly_is=None, **extra):
        """cost: what this cost over the window; the yearly figure comes from it."""
        if yearly is None:
            yearly, yearly_is = (cost, "actual") if full_year else \
                (cost / span * 12, f"projected from {round(span)} month{'' if round(span) == 1 else 's'}")
        flags.append({"flag": name, "severity": severity, "what": what, "monthly_cost": round(cost / span, 2),
                      "yearly_cost": round(yearly, 2), "yearly_is": yearly_is, "suggestion": suggestion, **extra})

    covers = [m for m in memory.active(user, "profile") if m.get("covers")]
    covered_by_profile = []

    groups = {}
    for t in spent_rows:
        name = _habit(t)
        if name:
            groups.setdefault(name, []).append(t)
    for name, items in groups.items():
        total = sum(t["amount"] for t in items)
        avg = total / len(items)
        how = _pattern(items, start, today)
        merchants = sorted({t["merchant"] for t in items}, key=lambda m: -sum(t["amount"] for t in items if t["merchant"] == m))
        what = (f"{how['pattern'].capitalize()}: {len(items)} purchases since {start.isoformat()}, ${avg:,.2f} on "
                f"average, ${total:,.2f} in total (${total / span:,.2f} a month). Mostly at {', '.join(merchants[:3])}.")
        extra = {"count": len(items), "total": round(total, 2), **how}
        # A profile fact may say some of this is paid back: judge only the rest.
        cover = next((m for m in covers if m["covers"].get("habit") == name or
                      m["covers"].get("merchant", "").lower() in {x.lower() for x in merchants} - {""}), None)
        covered_n, covered_amount = 0, 0.0
        if cover:
            scope = items if cover["covers"].get("habit") == name else \
                [t for t in items if t["merchant"].lower() == cover["covers"]["merchant"].lower()]
            covered_n, covered_amount = _covered(scope, cover["covers"])
            covered_by_profile.append({"habit": name, "because": cover["text"], "covered_count": covered_n,
                                       "covered_amount": round(covered_amount, 2),
                                       "out_of_pocket": round(total - covered_amount, 2)})
            what += (f" {covered_n} of them (${covered_amount:,.2f}) are reimbursed, per your profile, so "
                     f"${total - covered_amount:,.2f} was out of pocket.")
        paid, kept = total - covered_amount, max(1, len(items) - covered_n)
        if name == "Betting":
            back = -sum(t["amount"] for t in rows if t["amount"] < 0 and _habit(t) == "Betting")
            flag(name, "high", what + f" ${back:,.2f} came back as winnings, so ${total - back:,.2f} was lost.",
                 total - back,
                 "Set a deposit limit in the app, or take a break from it. Free, confidential help: 1-800-GAMBLER.",
                 deposited=round(total, 2), won_back=round(back, 2), **extra)
            continue
        if paid / span < 100 or how["per_week"] < 1:
            continue
        severity = "high" if paid / span * 12 >= 2000 else "medium"
        if name == "Coffee shops":
            cups_year = kept / days * 365
            home = cups_year * ESTIMATE["home_cup"] + ESTIMATE["coffee_machine"]
            saving = paid / span * 12 - home
            payback = ESTIMATE["coffee_machine"] / max(0.01, (paid / kept - ESTIMATE["home_cup"]) * kept / days)
            flag(name, severity, what, paid,
                 f"A home coffee machine would pay for itself in about {payback:.0f} days and save about "
                 f"${saving:,.2f} in the first year (estimate).",
                 estimates={"machine_price_estimate": ESTIMATE["coffee_machine"],
                            "home_cost_per_cup_estimate": ESTIMATE["home_cup"],
                            "cups_a_year": round(cups_year), "first_year_saving_estimate": round(saving, 2),
                            "payback_days_estimate": round(payback)}, **extra)
        elif name == "Food delivery":
            saving = (paid / kept - ESTIMATE["home_meal"]) * kept / span * 12 / 2
            flag(name, severity, what, paid,
                 f"Cooking half of those meals instead would save about ${saving:,.2f} a year (estimate).",
                 estimates={"home_meal_estimate": ESTIMATE["home_meal"], "yearly_saving_half_estimate": round(saving, 2)},
                 **extra)
        elif name == "Clothes and shopping":
            paydays = sorted({date.fromisoformat(t["date"]) for t in rows
                              if t["amount"] < 0 and t["category"] == "INCOME"})
            near = sum(t["amount"] for t in items
                       if any(0 <= (date.fromisoformat(t["date"]) - p).days <= 2 for p in paydays))
            share = 100 * near / total if total else 0
            returns = -sum(t["amount"] for t in rows if t["amount"] < 0 and _habit(t) == name)
            what += f" {share:.0f}% of it within two days of a paycheck."
            if returns:
                what += f" ${returns:,.2f} came back in returns."
            flag(name, severity, what, paid,
                 f"Set a monthly clothes budget (half of now would be ${paid / span / 2:,.2f}) and wait 48 hours "
                 "before buying, especially right after payday.", payday_share_percent=round(share),
                 returns=round(returns, 2), **extra)
        else:
            flag(name, severity, what, paid, f"Cutting this in half would save ${paid / span * 6:,.2f} a year.",
                 **extra)

    paid_back = sum(c["covered_amount"] for c in covered_by_profile)
    if income_total and spending_total - paid_back > income_total:
        net = spending_total - paid_back
        flag("Spending more than you earn", "high",
             f"${net:,.2f} spent against ${income_total:,.2f} of income since {start.isoformat()} "
             f"(${net / span:,.2f} against ${income:,.2f} a month"
             + (f", after ${paid_back:,.2f} your profile says is paid back" if paid_back else "")
             + f"): ${(net - income_total) / span:,.2f} a month is going on the card, buy-now-pay-later "
             "plans or overdrafts.", net - income_total,
             "Fix the biggest habits below first; each one closes part of the gap.",
             monthly_income=round(income, 2), monthly_spending=round(net / span, 2))

    fees = [t for t in rows if t["amount"] > 0 and t["category"] == "BANK_FEES"]
    if fees:
        kinds = {}
        for t in fees:
            kinds[t["merchant"]] = kinds.get(t["merchant"], 0) + t["amount"]
        total = sum(kinds.values())
        flag("Bank fees", "high" if total / span >= 50 else "medium",
             f"{len(fees)} fees, ${total:,.2f}: " + "; ".join(f"{k} ${v:,.2f}" for k, v in
                                                                sorted(kinds.items(), key=lambda kv: -kv[1])) + ".",
             total,
             "Turn on low-balance alerts and overdraft protection from savings, use in-network ATMs, and pay the "
             "card in full on autopay: interest and late fees stop. Ask the bank to waive the overdraft fees.")

    plans = [t for t in rows if t["amount"] > 0 and any(w in t["merchant"].lower() for w in BNPL)]
    recent = {(t["merchant"], round(t["amount"], 2)) for t in plans if (today - date.fromisoformat(t["date"])).days <= 31}
    if len(recent) >= 2:
        flag("Buy now, pay later plans", "high" if len(recent) >= 4 else "medium",
             f"{len(plans)} installments in {days} days; {len(recent)} plans charged in the last month "
             f"({', '.join(sorted({m for m, _ in recent}))}).", sum(t["amount"] for t in plans),
             "Stop opening new plans until these are paid off: each one is a loan against next month's paycheck.",
             active_plans=len(recent))

    active = [r for r in ledger.recurring_charges(user, today)["recurring"] if r["still_active"]]
    for kind, words in SERVICE_TYPES.items():
        same = [r for r in active if any(w in r["merchant"].lower() for w in words)]
        if len(same) >= 2:
            same.sort(key=lambda r: r["monthly_cost"])
            keep, drop = same[0], same[1:]
            flag(f"Overlapping {kind}", "medium",
                 f"{len(same)} {kind} services at once: " + ", ".join(f"{r['merchant']} ${r['amount']:,.2f}" for r in same) + ".",
                 sum(r["monthly_cost"] for r in drop) * span,
                 f"Keep one (the cheapest is {keep['merchant']}) and cancel the rest yourself: that saves "
                 f"${sum(r['monthly_cost'] for r in drop) * 12:,.2f} a year.", services=[r["merchant"] for r in same],
                 yearly=sum(r["monthly_cost"] for r in drop) * 12, yearly_is="at today's prices")

    counts = {}
    for t in user["transactions"].values():
        if ledger.spent(t):
            counts[t["merchant"]] = counts.get(t["merchant"], 0) + 1
    big = [t for t in spent_rows if t["amount"] >= 300 and counts.get(t["merchant"]) == 1]
    if big:
        total = sum(t["amount"] for t in big)
        flag("Big one-off purchases", "medium",
             f"{len(big)} unplanned purchases over $300: " +
             "; ".join(f"{t['date']} {t['merchant']} ${t['amount']:,.2f}" for t in sorted(big, key=lambda t: t["date"])) + ".",
             total, "Keep an emergency fund for the surprises (a vet bill) and a 30-day wait for the wants.",
             yearly=total, yearly_is="actual, not a rate")   # one-offs are not a yearly habit

    order = {"high": 0, "medium": 1}
    flags.sort(key=lambda f: (order[f["severity"]], -f["yearly_cost"]))
    return {"from": start.isoformat(), "to": today.isoformat(), "months_covered": round(span, 1),
            "yearly_costs_are": "the real twelve-month totals" if full_year else "projected from the months on file",
            "monthly_income": round(income, 2), "monthly_spending": round(spending, 2), "flags": flags,
            "covered_by_profile": covered_by_profile,
            "note": "Costs are from the bank data. Values named *_estimate are assumptions, not bank data "
                    "(a coffee machine price, the cost of a meal at home): say they are estimates. "
                    "Suggestions are for the user to act on; MegaMoney cannot cancel or change anything."}
