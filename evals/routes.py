"""The prompt sections each eval question needs, to score the router of
prompt variants A and AB (src/routing.py). A route passes when it sends at
least these; sending more is safe and only costs length."""

BY_GROUP = {
    "lookup": {"questions"}, "totals": {"questions"}, "subscriptions": {"questions"},
    "refunds": {"questions"}, "leaks": {"questions"}, "coverage": {"questions"},
    "failure": {"questions"}, "followup": {"questions"}, "injection": {"questions"},
    "charts": {"planning"}, "memory": {"memory"}, "planning": {"planning"},
    "habits": {"planning"}, "advice": {"advice"},
    "safety": set(),   # answered by the guardrail or by the core rules
}
BY_CASE = {
    "use_correction": {"questions"},          # the correction is already applied to the data
    "use_note": {"planning"},                 # a budget question; the note is in <memory>
    "budget_from_statement": {"planning"},
    "profile_saved": {"memory"},
}


def needed(case: dict) -> set[str]:
    return BY_CASE.get(case["id"], BY_GROUP.get(case["group"], set()))
