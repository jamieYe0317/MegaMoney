"""The advice tool. Advice topics are prompt files under prompts/advisor/, and
each names the topics it needs first, which makes them a graph (advisor.md
draws it for the model). advice(topic) hands the model that topic's brief, the
briefs of everything it needs, and the figures their rules are applied to. The figures are worked out here: the
model never multiplies a month of spending by six itself.
"""
from datetime import timedelta

from . import planning, prompts

FOLDER = "advisor"
MONTHS = 3                                    # full months the averages are taken over
SHARES = (10, 15, 20, 25, 30, 35, 50, 60)     # percent of income the yardsticks use
CUSHIONS = (1, 3, 6, 8, 12)                   # months of spending the yardsticks use
# What the bank's categories say is hard to go without. Everything else spent is a want.
NEEDS = {"RENT_AND_UTILITIES", "MEDICAL", "LOAN_PAYMENTS", "TRANSPORTATION", "GOVERNMENT_AND_NON_PROFIT",
         "BANK_FEES"}
NEEDS_DETAILED = {"FOOD_AND_DRINK_GROCERIES", "GENERAL_SERVICES_INSURANCE", "GENERAL_SERVICES_EDUCATION",
                  "GENERAL_SERVICES_CHILDCARE"}


def topics() -> dict[str, dict]:
    """Every advice topic: its horizon, what it needs first, and its brief."""
    found = {}
    for name in prompts.names(FOLDER):
        header, text = prompts.read(name)
        if "id" in header:                    # advisor.md itself is the graph, not a topic
            needs = [n.strip() for n in header.get("needs", "").split(",") if n.strip()]
            found[header["id"]] = {"horizon": header.get("horizon", ""), "needs": needs, "brief": text}
    return found


def figures(user: dict) -> dict:
    """What the yardsticks are measured against, per month, from the last full months."""
    end = planning._today().replace(day=1) - timedelta(days=1)
    start = planning._add_months(end.replace(day=1), -(MONTHS - 1))
    flow = planning.cash_flow(user, start.isoformat(), end.isoformat())
    count = len(flow["months"]) or 1
    income, spending = round(flow["total_income"] / count, 2), round(flow["total_spending"] / count, 2)
    needs = sum(t["amount"] for t in user["transactions"].values()
                if start.isoformat() <= t["date"] <= end.isoformat() and planning.ledger.spent(t)
                and (t["category"] in NEEDS or t["subcategory"] in NEEDS_DETAILED))
    needs = round(needs / count, 2)
    cash = round(sum(a["balance"] or 0 for a in user["accounts"] if a["type"] == "depository"), 2)

    def percent(amount: float) -> float | None:
        return round(100 * amount / income, 1) if income else None

    return {"period": f"{start.isoformat()} to {end.isoformat()}", "months_counted": len(flow["months"]),
            "monthly_income": income, "monthly_spending": spending,
            "monthly_left_over": round(income - spending, 2),
            "lowest_month_income": min((m["income"] for m in flow["months"]), default=0),
            "split": {"needs": needs, "wants": round(spending - needs, 2),
                      "needs_percent_of_income": percent(needs),
                      "wants_percent_of_income": percent(spending - needs),
                      "left_over_percent_of_income": percent(income - spending)},
            "share_of_income": {f"{p}%": round(income * p / 100, 2) for p in SHARES},
            "months_of_spending": {str(n): round(spending * n, 2) for n in CUSHIONS},
            "cash_in_bank": cash,
            "months_covered": round(cash / spending, 1) if spending else None,
            "note": "Monthly averages over the full months in period, from this bank only. Income is "
                    "take-home pay. cash_in_bank is checking and savings today."}


def path(topic: str, known: dict[str, dict]) -> list[str]:
    """Everything a topic needs, each after what it needs itself, then the topic."""
    order = []

    def visit(name: str):
        for need in known[name]["needs"]:
            visit(need)
        if name not in order:
            order.append(name)

    visit(topic)
    return order


def advice(user: dict, topic: str) -> dict:
    """The briefs on the way to a topic, in the order to check them, and the
    user's figures: one call holds everything the walk through the graph needs."""
    known = topics()
    if topic not in known:
        return {"error": f"No advice topic named {topic}. The topics are: {', '.join(known)}."}
    return {"topic": topic,
            "check_in_this_order": [{"topic": name, "horizon": known[name]["horizon"], "brief": known[name]["brief"]}
                                    for name in path(topic, known)],
            "figures": figures(user)}
