"""Profile memory (src/memory.py): lasting facts about the user that are always
in context, and reimbursements that change how spending_habits judges a habit."""

from datetime import date

import pytest

from evals.persona import build
from src import agent, ledger, memory, planning

TODAY = date(2026, 12, 7)
COFFEE = "My company reimburses up to 10 coffees a week."


@pytest.fixture
def jordan(monkeypatch):
    class Frozen(date):
        @classmethod
        def today(cls):
            return TODAY
    monkeypatch.setattr(ledger, "date", Frozen)
    return {**build(TODAY), "memory": [], "plans": {"budgets": [], "goals": []}, "chat": []}


def flags(user):
    return {f["flag"]: f for f in planning.spending_habits(user)["flags"]}


def test_a_profile_fact_is_saved(jordan):
    result = memory.remember(jordan, "profile", COFFEE, covers_habit="Coffee shops", covers_per_week=10)
    assert result["saved"] and jordan["memory"][0]["covers"] == {"habit": "Coffee shops", "per_week": 10.0}


def test_a_profile_fact_is_in_every_prompt_even_without_shared_words(jordan):
    memory.remember(jordan, "profile", COFFEE, covers_habit="Coffee shops", covers_per_week=10)
    memory.remember(jordan, "note", "Saving for a trip to Japan in June.")
    block, _ = memory.prompt_block(jordan, "Do I have any bad spending habits?")
    assert COFFEE in block            # no word in common with the question
    assert "Japan" not in block       # notes still need shared words


def test_cover_needs_a_positive_amount(jordan):
    assert "error" in memory.remember(jordan, "profile", COFFEE, covers_habit="Coffee shops", covers_per_week=0)
    assert "error" in memory.remember(jordan, "profile", COFFEE, covers_habit="Coffee shops")


def test_profile_facts_are_capped(jordan):
    for i in range(memory.MAX_PROFILE):
        assert memory.remember(jordan, "profile", f"Fact number {i}.")["saved"]
    assert "error" in memory.remember(jordan, "profile", "One fact too many.")


def test_reimbursed_coffee_is_no_longer_a_red_flag(jordan):
    assert "Coffee shops" in flags(jordan)
    memory.remember(jordan, "profile", COFFEE, covers_habit="Coffee shops", covers_per_week=10)
    result = planning.spending_habits(jordan)
    assert "Coffee shops" not in {f["flag"] for f in result["flags"]}
    covered = {c["habit"]: c for c in result["covered_by_profile"]}["Coffee shops"]
    assert covered["because"] == COFFEE and covered["covered_count"] > 0 and covered["out_of_pocket"] >= 0


def test_partly_reimbursed_coffee_stays_flagged_at_a_lower_cost(jordan):
    before = flags(jordan)["Coffee shops"]["yearly_cost"]
    memory.remember(jordan, "profile", "Work pays for 3 coffees a week.", covers_habit="Coffee shops",
                    covers_per_week=3)
    after = flags(jordan)["Coffee shops"]
    assert after["yearly_cost"] < before and "reimbursed" in after["what"]


def test_a_monthly_amount_cover_works_too(jordan):
    memory.remember(jordan, "profile", "My employer gives me $400 a month for rides.", covers_habit="Rides",
                    covers_monthly_amount=400)
    assert "Rides" not in flags(jordan)


def test_reimbursements_change_judgments_not_totals(jordan):
    total = ledger.spending_summary(memory.view(jordan), group_by="category")["spending_total"]
    memory.remember(jordan, "profile", COFFEE, covers_habit="Coffee shops", covers_per_week=10)
    assert ledger.spending_summary(memory.view(jordan), group_by="category")["spending_total"] == total


def test_the_agent_tool_offers_profile_and_the_habit_names():
    properties = agent.TOOLS["remember"][2]
    assert "profile" in properties["kind"]["enum"]
    assert properties["covers_habit"]["enum"] == list(planning.HABITS)


def test_a_cover_number_must_be_one_the_user_wrote():
    from src import guardrails as g
    args = {"kind": "profile", "text": COFFEE, "covers_habit": "Coffee shops", "covers_per_week": 10}
    assert g.unstated_cover(args, "My company reimburses up to 10 coffees a week.") is None
    assert "not a number the user wrote" in g.unstated_cover(args, "My company pays for my coffee.")
    assert g.unstated_cover({"kind": "profile", "text": "I work at Brightline."}, "I work at Brightline.") is None
