"""The opening report in src/report.py: every figure has to match the tool it
came from, a finding with nothing behind it is dropped rather than shown as a
zero, and a suggestion has to be something planning.py will actually accept."""

import pytest

from src import ledger, planning, report


@pytest.fixture
def found(user):
    return {f["id"]: f for f in report.findings(user)}


@pytest.fixture
def offered(user):
    return {s["id"]: s for s in report.suggestions(user)}


# ---- The figures come from the tools, not from the report ---------------------

def test_flow_figure_is_the_cash_flow_tool_s_left_over(user, found):
    start, end = report._window(user)
    assert found["flow"]["figure"] == planning.cash_flow(user, start, end)["total_left_over"]


def test_where_figure_is_the_spending_summary_total(user, found):
    start, end = report._window(user)
    assert found["where"]["figure"] == ledger.spending_summary(user, start, end)["spending_total"]


def test_repeating_figure_is_the_active_recurring_total(user, found):
    assert found["repeating"]["figure"] == ledger.recurring_charges(user)["monthly_total_active"]


def test_errors_figure_is_the_fees_and_doubles_the_leak_tool_found(user, found):
    leaks = ledger.find_leaks(user, *report._window(user))
    assert found["errors"]["figure"] == round(
        leaks["bank_fees"]["total"] + leaks["possible_duplicate_charges"]["total"], 2)


def test_rises_figure_is_a_year_of_the_increase_not_one_charge(user, found):
    # The fixture raises Netflix by $2.50 a month: a year of that is $30.
    assert found["rises"]["figure"] == pytest.approx(30.42, abs=0.01)
    assert "Netflix" in found["rises"]["evidence"]["rows"][0]["label"]


def test_habit_figure_is_the_top_habit_flag_s_yearly_cost(user, found):
    flags = [f for f in planning.spending_habits(user)["flags"] if f["flag"] in planning.HABITS]
    assert found["habit"]["figure"] == flags[0]["yearly_cost"]


# ---- Evidence --------------------------------------------------------------------

def test_every_finding_shows_the_rows_behind_its_figure(found):
    for finding in found.values():
        assert finding["evidence"]["rows"], f"{finding['id']} has a figure with nothing under it"
        assert finding["evidence"]["caption"]


def test_a_long_evidence_list_reports_what_it_left_out(found):
    # 200-odd coffees cannot all be listed, so the step says how many are missing.
    assert found["habit"]["evidence"]["more"] > 0
    assert len(found["habit"]["evidence"]["rows"]) == report.EVIDENCE_ROWS


def test_shown_rows_and_the_remainder_add_up_to_the_figure(found):
    where = found["where"]
    shown = sum(r["amount"] for r in where["evidence"]["rows"])
    assert shown + where["evidence"]["more_total"] == pytest.approx(where["figure"], abs=0.01)


def test_every_month_of_the_window_is_listed_not_just_the_first_few(user, found):
    months = planning.cash_flow(user, *report._window(user))["months"]
    assert len(found["flow"]["evidence"]["rows"]) == len(months)


# ---- Findings with nothing behind them are dropped --------------------------------

def test_a_ledger_with_no_transactions_gives_an_empty_report(user):
    user["transactions"] = {}
    assert report.report(user) == {"findings": [], "suggestions": [],
                                   "coverage": {"transactions": 0, "first_date": None,
                                                "last_date": None, "from": "", "to": "",
                                                "months": 0}}


def test_a_ledger_with_no_fees_or_doubles_drops_that_step(user):
    for t in list(user["transactions"].values()):
        if t["category"] == "BANK_FEES":
            del user["transactions"][t["id"]]
    leaks = ledger.find_leaks(user)
    for pair in leaks["possible_duplicate_charges"]["pairs"]:
        for t in [t for t in user["transactions"].values()
                  if t["merchant"] == pair["merchant"] and t["date"] in pair["dates"]]:
            del user["transactions"][t["id"]]
    assert "errors" not in {f["id"] for f in report.findings(user)}


def test_a_figure_under_the_threshold_is_not_worth_a_step(user):
    for t in user["transactions"].values():
        if t["category"] == "BANK_FEES":
            t["amount"] = 0.5
    assert all(f["figure"] >= report.MIN_FIGURE for f in report.findings(user))


# ---- Suggestions -------------------------------------------------------------------

def test_a_suggested_budget_is_accepted_by_the_planning_tool(user, offered):
    budget = offered["budget-habit"]
    saved = planning.set_budget(user, budget["name"], budget["limit"],
                                budget["category"], budget["terms"])
    assert saved["saved"] and saved["budget"]["limit"] == budget["limit"]


def test_a_suggested_goal_is_accepted_by_the_planning_tool(user, offered):
    goal = offered["goal-emergency"]
    saved = planning.set_goal(user, goal["name"], goal["target"], goal["deadline"])
    assert saved["saved"] and saved["goal"]["target"] == goal["target"]


def test_budgets_skip_the_bills_nobody_can_cut_this_month(user, offered):
    assert offered["budget-category"]["category"] not in report.FIXED


def test_a_savings_goal_asks_for_half_the_surplus_not_all_of_it(user, offered):
    flow = planning.cash_flow(user, *report._window(user))
    surplus = flow["total_left_over"] / len(flow["months"]) * 6
    assert offered["goal-savings"]["target"] < surplus


def test_every_suggestion_names_the_finding_it_came_from(user, offered):
    ids = {f["id"] for f in report.findings(user)}
    for suggestion in offered.values():
        assert suggestion["from"] in ids
        assert suggestion["reason"] == suggestion["why"]   # until a model reorders them


def test_suggestions_are_capped(user, offered):
    assert 0 < len(offered) <= report.MAX_SUGGESTIONS
