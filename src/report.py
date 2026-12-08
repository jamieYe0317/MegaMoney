"""The opening report: what MegaMoney has to say about a ledger the first time
it sees one, shown as a short stepper before the chat opens.

Every figure in the report is computed here, from the same tools the chat
agent calls, so a number in the report and the same number in an answer come
out of one place. Nothing in this module reads a model except rank(), and all
rank() does is put suggestions that already exist into a different order.

  findings(user)     the steps of the report: a title, one figure, a sentence,
                     a chart where there is one, and the rows the figure was
                     added up from, so the user can check it
  suggestions(user)  budgets and goals to start from, each carrying the
                     finding that produced it
  rank(...)          one model call that orders the suggestions

A finding is dropped when the data does not support it, so a thin ledger gives
a short report rather than a page of zeros. Suggestions are limited to what
the app can actually store (src/planning.py keeps budgets and goals) plus
questions to put to the agent; the report never offers to do something
MegaMoney cannot do.
"""

import json
import logging
import os
import re
from datetime import date

from . import agent, guardrails, ledger, planning

log = logging.getLogger("megamoney.report")

MONTHS = 12           # how far back the report looks
EVIDENCE_ROWS = 8     # rows shown under a figure before the rest are summed up
MIN_FIGURE = 20.0     # a figure smaller than this is not worth its own step
MAX_SUGGESTIONS = 5

# Categories nobody can budget their way out of in a month. A suggested budget
# on rent or a loan payment is noise, so these are left out of the candidates.
FIXED = {"RENT_AND_UTILITIES", "LOAN_PAYMENTS", "INCOME", "TRANSFER_IN", "TRANSFER_OUT",
         "BANK_FEES", "GOVERNMENT_AND_NON_PROFIT", "MEDICAL"}


def _pretty(name: str) -> str:
    return re.sub(r"[_\s]+", " ", str(name or "")).strip().lower().capitalize()


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    middle = len(ordered) // 2
    return ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2


def _round_to(value: float, step: int = 25) -> float:
    """A suggested limit reads as a decision, not as a measurement, so it is
    rounded to something a person would have chosen."""
    return float(max(step, round(value / step) * step))


def _window(user: dict) -> tuple[str, str]:
    """The dates the report covers: the last MONTHS months, cut back to the
    history actually on file. ("", "") when there is nothing to report on."""
    cover = ledger.coverage(user)
    if not cover["first_date"]:
        return "", ""
    today = planning._today()
    end = max(today.isoformat(), cover["last_date"])
    start = max(planning._add_months(today, -MONTHS).isoformat(), cover["first_date"])
    return start, end


def _months_covered(start: str, end: str) -> float:
    return max(1.0, (date.fromisoformat(end) - date.fromisoformat(start)).days / 30.44)


def _chart(user: dict, kind: str, **kw) -> dict | None:
    """A chart spec from planning.chart, or None when there is nothing to draw."""
    return planning.chart(user, kind, **kw).get("chart")


def _evidence(caption: str, rows: list[dict], total: float | None = None,
              limit: int = EVIDENCE_ROWS) -> dict:
    """The rows behind a figure. More than `limit` of them and the rest are
    reported as a remainder rather than silently dropped, so what is shown and
    what was counted always add up."""
    shown, rest = rows[:limit], rows[limit:]
    block = {"caption": caption, "rows": shown}
    if rest:
        block["more"] = len(rest)
        if total is not None:
            block["more_total"] = round(total - sum(r["amount"] for r in shown), 2)
    return block


def _charge_rows(transactions: list[dict]) -> list[dict]:
    return [{"label": t["merchant"], "detail": t["date"], "amount": round(abs(t["amount"]), 2)}
            for t in transactions]


# ---- The findings ---------------------------------------------------------------
# Each builder returns one finding or None. They run in the order listed in
# findings(), which is the order the stepper shows them in: the whole picture
# first, then where the money went, then the things worth acting on.


def _flow(user: dict, start: str, end: str) -> dict | None:
    """What came in against what went out."""
    flow = planning.cash_flow(user, start, end, months=MONTHS)
    if not flow["months"] or not (flow["total_income"] or flow["total_spending"]):
        return None
    left, income = flow["total_left_over"], flow["total_income"]
    rate = flow["savings_rate_percent"]
    detail = (f"${income:,.2f} came in and ${flow['total_spending']:,.2f} went out between "
              f"{start} and {end}.")
    if income and rate is not None:
        detail += (f" You kept {rate:.1f}% of what you earned." if left > 0 else
                   f" You spent ${-left:,.2f} more than came in.")
    return {"id": "flow", "title": "What came in, and what went out",
            "figure": left, "figure_label": "left over" if left >= 0 else "short",
            "tone": "good" if left > 0 else "watch", "detail": detail,
            "chart": _chart(user, "cash_flow", start_date=start, end_date=end),
            "evidence": _evidence("Every month, in and out", [
                {"label": m["month"], "detail": f"${m['income']:,.2f} in", "amount": m["spending"]}
                for m in flow["months"]], limit=MONTHS + 1)}


def _where(user: dict, start: str, end: str) -> dict | None:
    """Which categories the spending went to."""
    summary = ledger.spending_summary(user, start, end, group_by="category")
    groups = [g for g in summary["groups"] if g["total"] > 0]
    if summary["spending_total"] < MIN_FIGURE or not groups:
        return None
    top = groups[:3]
    share = 100 * sum(g["total"] for g in top) / summary["spending_total"]
    detail = (f"{', '.join(_pretty(g['group']) for g in top)} took {share:.0f}% of everything "
              f"you spent. Transfers between your own accounts and card payments are left out.")
    return {"id": "where", "title": "Where the money went",
            "figure": summary["spending_total"], "figure_label": "spent", "tone": "neutral",
            "detail": detail,
            "chart": _chart(user, "spending_by_category", start_date=start, end_date=end),
            "evidence": _evidence("Every category", [
                {"label": _pretty(g["group"]), "detail": f"{g['count']} charges", "amount": g["total"]}
                for g in groups], summary["spending_total"])}


def _recurring_part(user: dict, start: str, end: str) -> dict | None:
    """Charges that come back on a schedule."""
    found = ledger.recurring_charges(user)
    active = [r for r in found["recurring"] if r["still_active"]]
    monthly = found["monthly_total_active"]
    if not active or monthly < MIN_FIGURE:
        return None
    detail = (f"{len(active)} charges repeat on a schedule, which is ${monthly * 12:,.2f} a year "
              f"committed before you spend anything else. MegaMoney cannot cancel any of them.")
    return {"title": "What repeats every month",
            "figure": monthly, "figure_label": "a month, committed", "tone": "neutral",
            "detail": detail,
            "evidence": _evidence("Each charge that repeats", [
                {"label": r["merchant"], "detail": f"{r['cadence']} · next {r['next_expected']}",
                 "amount": r["amount"]} for r in active], None)}


def _rises_part(user: dict, start: str, end: str) -> dict | None:
    """Subscriptions charging more than they used to. The headline is what the
    rises add up to over a year, which is the number worth reacting to: read
    per charge, a $2.50 rise looks like nothing."""
    rises = [r for r in ledger.recurring_charges(user)["recurring"]
             if r["price_change"] > 0 and r["still_active"] and r["charges_seen"] >= 3]
    if not rises:
        return None
    yearly = round(sum(r["price_change"] * 365 / ledger.CADENCES[r["cadence"]][0] for r in rises), 2)
    names = ", ".join(r["merchant"] for r in rises[:3])
    detail = (f"{names} now charge more than when they started. Nobody has to tell you about a "
              f"price rise on a subscription, so these are easy to keep paying without noticing.")
    return {"title": "What quietly went up",
            "figure": yearly, "figure_label": "a year more than you used to pay", "tone": "watch",
            "detail": detail,
            "evidence": _evidence("Each price rise", [
                {"label": r["merchant"],
                 "detail": f"was ${r['amount'] - r['price_change']:,.2f}, since {r['price_since']}",
                 "amount": r["amount"]} for r in rises], None)}


def _errors_part(user: dict, start: str, end: str) -> dict | None:
    """Fees and charges that look doubled: the money most likely to come back."""
    leaks = ledger.find_leaks(user, start, end)
    fees, doubles = leaks["bank_fees"], leaks["possible_duplicate_charges"]
    total = round(fees["total"] + doubles["total"], 2)
    if total < MIN_FIGURE:
        return None
    parts = []
    if fees["count"]:
        parts.append(f"{fees['count']} bank fees worth ${fees['total']:,.2f}")
    if doubles["count"]:
        parts.append(f"{doubles['count']} pair{'' if doubles['count'] == 1 else 's'} of identical "
                     f"charges a day apart, worth ${doubles['total']:,.2f}")
    detail = (f"{' and '.join(parts)}. These are leads, not proven errors: check each one before "
              f"you ask for it back.")
    rows = _charge_rows(fees["transactions"]) + [
        {"label": d["merchant"], "detail": f"charged twice, {d['dates'][0]} and {d['dates'][1]}",
         "amount": d["amount"]} for d in doubles["pairs"]]
    return {"title": "Money you may be able to get back",
            "figure": total, "figure_label": "in fees and doubled charges", "tone": "watch",
            "detail": detail,
            "evidence": _evidence("Every lead to check", rows, total)}


def _habit_part(user: dict, start: str, end: str) -> dict | None:
    """The repeated small purchase that costs the most over a year. Only the
    behavioural habits in planning.HABITS are considered: bank fees and
    overlapping services have steps and suggestions of their own."""
    flags = [f for f in planning.spending_habits(user)["flags"] if f["flag"] in planning.HABITS]
    if not flags:
        return None
    flag = flags[0]
    rows = sorted((t for t in user["transactions"].values()
                   if start <= t["date"] <= end and ledger.spent(t)
                   and planning._habit(t) == flag["flag"]),
                  key=lambda t: t["date"], reverse=True)
    return {"title": "The habit that costs the most",
            "figure": flag["yearly_cost"],
            "figure_label": f"a year on {flag['flag'].lower()}", "tone": "watch",
            "detail": f"{flag['what']} {flag['suggestion']}",
            "evidence": _evidence("The most recent of them", _charge_rows(rows), None)}


def _card(card_id: str, *parts) -> dict | None:
    """One step of the report, from one or two related parts. The first part
    that has anything to say becomes the headline; a second rides along beside
    it. Pairing them is what keeps the report to a handful of cards instead of
    a figure per screen."""
    lead, *rest = [p for p in parts if p] or [None]
    if not lead:
        return None
    card = dict(lead, id=card_id)
    card.setdefault("chart", None)
    if rest:
        card["aside"] = rest[0]
    return card


def _commitments(user: dict, start: str, end: str) -> dict | None:
    return _card("commitments", _recurring_part(user, start, end), _rises_part(user, start, end))


def _costs(user: dict, start: str, end: str) -> dict | None:
    return _card("costs", _habit_part(user, start, end), _errors_part(user, start, end))


BUILDERS = (_flow, _where, _commitments, _costs)


def findings(user: dict) -> list[dict]:
    """The steps of the report, in the order they are read. There are at most
    four: a report someone will actually finish is short, and a figure that
    cannot earn a card of its own rides along beside a related one."""
    start, end = _window(user)
    if not start:
        return []
    return [found for found in (build(user, start, end) for build in BUILDERS) if found]


# ---- The suggestions ------------------------------------------------------------
# Candidate plans, each tied to the finding that produced it. A budget or goal
# here is exactly what planning.set_budget or planning.set_goal will be given,
# so accepting one is a straight hand-off with nothing re-derived in between.


def _monthly_spend(user: dict, start: str, end: str, category: str = "") -> list[float]:
    """What was spent in each whole month of the window, for a category or in all."""
    months: dict[str, float] = {}
    for t in user["transactions"].values():
        if start <= t["date"] <= end and ledger.spent(t) \
                and (not category or t["category"] == category):
            months[t["date"][:7]] = months.get(t["date"][:7], 0.0) + t["amount"]
    # The first and last month of a window are usually partial, which would
    # drag a median down; drop them when there are enough months left.
    ordered = [months[m] for m in sorted(months)]
    return ordered[1:-1] if len(ordered) >= 4 else ordered


def _budget_for_category(user: dict, start: str, end: str) -> dict | None:
    summary = ledger.spending_summary(user, start, end, group_by="category")
    top = next((g for g in summary["groups"] if g["group"] not in FIXED and g["total"] > 0), None)
    if not top:
        return None
    typical = _median(_monthly_spend(user, start, end, top["group"]))
    if typical < MIN_FIGURE:
        return None
    limit = _round_to(typical * 0.9)
    return {"id": "budget-category", "kind": "budget", "name": _pretty(top["group"]),
            "limit": limit, "category": top["group"], "terms": [],
            "figure": limit, "figure_label": "a month",
            "why": f"You spend about ${typical:,.2f} a month here, so ${limit:,.0f} is a small "
                   f"step down rather than a promise you will break in week two.",
            "from": "where"}


def _budget_for_habit(user: dict, start: str, end: str) -> dict | None:
    flags = [f for f in planning.spending_habits(user)["flags"] if f["flag"] in planning.HABITS]
    if not flags:
        return None
    flag = flags[0]
    limit = _round_to(flag["monthly_cost"] / 2)
    terms = sorted({t["merchant"].lower() for t in user["transactions"].values()
                    if ledger.spent(t) and planning._habit(t) == flag["flag"]})[:10]
    if not terms or limit < MIN_FIGURE:
        return None
    return {"id": "budget-habit", "kind": "budget", "name": flag["flag"],
            "limit": limit, "category": "", "terms": terms,
            "figure": limit, "figure_label": "a month",
            "why": f"${flag['monthly_cost']:,.2f} a month goes on this now. Half of it is "
                   f"${flag['yearly_cost'] / 2:,.2f} a year back.",
            "from": "costs"}


def _budget_for_overlap(user: dict, start: str, end: str) -> dict | None:
    """Two services doing the same job: a budget at the cheaper one's price."""
    flag = next((f for f in planning.spending_habits(user)["flags"]
                 if f["flag"].startswith("Overlapping") and f.get("services")), None)
    if not flag:
        return None
    active = {r["merchant"]: r for r in ledger.recurring_charges(user)["recurring"]}
    costs = [active[m]["monthly_cost"] for m in flag["services"] if m in active]
    if not costs:
        return None
    limit = _round_to(min(costs), 5)
    return {"id": "budget-overlap", "kind": "budget", "name": _pretty(flag["flag"]),
            "limit": limit, "category": "", "terms": [m.lower() for m in flag["services"]],
            "figure": limit, "figure_label": "a month",
            "why": f"{flag['what']} A budget at the price of one of them turns red the month "
                   f"you are still paying for two.",
            "from": "commitments"}


def _goal_emergency(user: dict, start: str, end: str) -> dict | None:
    typical = _median(_monthly_spend(user, start, end))
    if typical < MIN_FIGURE:
        return None
    target = _round_to(typical * 3, 100)
    return {"id": "goal-emergency", "kind": "goal", "name": "Emergency fund",
            "target": target, "deadline": planning._add_months(planning._today(), 12).isoformat(),
            "figure": target, "figure_label": "put aside within a year",
            "why": f"Three months of your own spending, which is about ${typical:,.2f} a month. "
                   f"It is the thing that stops the next surprise becoming card debt.",
            "from": "flow"}


def _goal_savings(user: dict, start: str, end: str) -> dict | None:
    flow = planning.cash_flow(user, start, end, months=MONTHS)
    months = len(flow["months"]) or 1
    monthly_left = flow["total_left_over"] / months
    if monthly_left < 2 * MIN_FIGURE:
        return None
    # Half of what is left over, not all of it: a goal that needs every spare
    # dollar is the one people give up on in month two.
    target = _round_to(monthly_left / 2 * 6, 100)
    return {"id": "goal-savings", "kind": "goal", "name": "Keep what is left over",
            "target": target, "deadline": planning._add_months(planning._today(), 6).isoformat(),
            "figure": target, "figure_label": "saved in six months",
            "why": f"About ${monthly_left:,.2f} a month already survives to the end of the month. "
                   f"This puts half of that aside on purpose instead of by accident.",
            "from": "flow"}


def _ask_about_fees(user: dict, start: str, end: str) -> dict | None:
    """Not a plan: fees are recovered by asking the bank, so this suggestion
    opens the chat on them instead of saving a record."""
    leaks = ledger.find_leaks(user, start, end)
    total = round(leaks["bank_fees"]["total"] + leaks["possible_duplicate_charges"]["total"], 2)
    if total < MIN_FIGURE:
        return None
    return {"id": "ask-recoverable", "kind": "question", "name": "Go after the money owed to you",
            "question": "Walk me through every fee and double charge you found, and tell me what "
                        "to say to the bank about each one.",
            "figure": total, "figure_label": "worth checking",
            "why": "Fees and double charges are not a plan to keep; they are a phone call to "
                   "make. Start that conversation here.",
            "from": "costs"}


CANDIDATES = (_budget_for_habit, _budget_for_category, _budget_for_overlap,
              _goal_emergency, _goal_savings, _ask_about_fees)


def suggestions(user: dict) -> list[dict]:
    """Plans to start from, best-supported first. The order here is the one the
    report falls back on when the model is not available."""
    start, end = _window(user)
    if not start:
        return []
    found = [s for s in (build(user, start, end) for build in CANDIDATES) if s]
    for s in found:
        s.setdefault("reason", s["why"])
    return found[:MAX_SUGGESTIONS]


def report(user: dict) -> dict:
    """Everything the opening report needs, computed without a model."""
    start, end = _window(user)
    return {"findings": findings(user), "suggestions": suggestions(user),
            "coverage": {**ledger.coverage(user), "from": start, "to": end,
                         "months": round(_months_covered(start, end), 1) if start else 0}}


def first_question(accepted: list[dict]) -> str:
    """What to put in the chat box when the report closes, so the first turn
    carries on from what the user just chose rather than starting cold."""
    for s in accepted:
        if s["kind"] == "question":
            return s["question"]
    for s in accepted:
        if s["kind"] == "budget":
            return f"How am I doing on my {s['name']} budget this month?"
        if s["kind"] == "goal":
            return f"What would I have to change to hit my {s['name']} goal?"
    return "Of everything in that report, what should I deal with first?"


# ---- Ranking: the one model call in the flow -------------------------------------
# The model is given suggestions that already exist, with the figures behind
# them, and asked only which order they should be read in. It cannot add a
# suggestion, change a limit or introduce a number: anything it writes is
# checked against what it was shown, by the same guardrails that check a chat
# answer, and anything that fails falls back to the line written in code.

MAX_REASON = 220   # characters of the model's own wording that are kept

RANK_SYSTEM = """You order money plans for someone who has just connected their \
bank for the first time. You are given findings from their ledger and a list of \
plans already worked out from those findings.

Put the plans in the order this person should consider them. Lead with the one \
that is worth the most to them and that they are most likely to keep. A plan \
that saves a little but will certainly be kept beats one that saves a lot and \
will be abandoned.

Reply with JSON and nothing else:

{"order": ["plan-id", ...], "reasons": {"plan-id": "one sentence"}}

Rules. Use every plan id exactly once and invent none. Each reason is one \
sentence, addressed to the user, saying why this plan is worth their attention \
now. Use only figures that appear above: never calculate a new one, never \
estimate, never give a date. If you have nothing to add to a plan, leave its \
reason out."""


def _rank_prompt(found: list[dict], offered: list[dict]) -> str:
    lines = ["What the ledger shows:"]
    for f in found:
        lines.append(f"- {f['title']}: ${f['figure']:,.2f} {f['figure_label']}. {f['detail']}")
    lines.append("\nThe plans to order:")
    for s in offered:
        kind = {"budget": "monthly budget", "goal": "savings goal"}.get(s["kind"], "question to ask")
        lines.append(f"- id {s['id']} ({kind}) \"{s['name']}\", ${s['figure']:,.2f} "
                     f"{s['figure_label']}. Worked out because: {s['why']}")
    return "\n".join(lines)


def _json_object(text: str) -> dict:
    """The JSON object in a reply, fenced or not."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("no JSON object in the reply")
    return json.loads(text[start:end + 1])


def rank(offered: list[dict], found: list[dict], model_id: str) -> dict:
    """Put the suggestions in the order a model thinks they should be read, and
    let it write one line for each. Every failure - no key, bad JSON, a rate
    limit, a figure it was never shown - falls back to the order and the
    wording computed in code, so the report never waits on the model and never
    shows anything the model made up."""
    fallback = {"suggestions": offered, "ranked_by": ""}
    provider, _, model = (model_id or "").partition(":")
    if not offered or provider not in agent.PROVIDERS or not os.getenv(agent.PROVIDERS[provider][1]):
        return fallback
    prompt = _rank_prompt(found, offered)
    try:
        chat = agent.PROVIDERS[provider][3].Chat(model, RANK_SYSTEM, [], [], prompt)
        text, _ = chat.step(allow_tools=False)
        picked = _json_object(text)
    except Exception as error:
        log.warning("Ranking the report's suggestions failed, using the computed order: %s", error)
        return fallback

    by_id = {s["id"]: s for s in offered}
    ordered, seen = [], set()
    for chosen in picked.get("order") or []:
        if isinstance(chosen, str) and chosen in by_id and chosen not in seen:
            seen.add(chosen)
            ordered.append(by_id[chosen])
    # A plan the model left out is still a plan: it goes back on the end.
    ordered += [s for s in offered if s["id"] not in seen]

    reasons = picked.get("reasons")
    numbers, dates = guardrails.known_numbers(prompt), guardrails.known_dates(prompt)
    ranked = []
    for s in ordered:
        line = " ".join(str((reasons or {}).get(s["id"], "")).split())[:MAX_REASON]
        unsupported = (guardrails.unsupported_amounts(line, numbers)
                       or guardrails.unsupported_dates(line, dates)
                       or guardrails.check_reply(line, RANK_SYSTEM)[0])
        if line and unsupported:
            log.warning("Dropped the model's reason for %s: %s", s["id"], line)
        ranked.append(dict(s, reason=s["why"] if (not line or unsupported) else line))
    return {"suggestions": ranked, "ranked_by": model_id}
