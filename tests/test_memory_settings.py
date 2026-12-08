"""Memory settings (src/memory.py update): the user edits, pauses and resumes
what MegaMoney remembers. A paused memory is kept but used nowhere: not in the
prompt, not applied to the data, not counted as a reimbursement."""

from datetime import date

import pytest

from evals.persona import build
from src import ledger, memory, planning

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


def coffee_flagged(user):
    return any(f["flag"] == "Coffee shops" for f in planning.spending_habits(user)["flags"])


def save_coffee(user):
    return memory.remember(user, "profile", COFFEE, covers_habit="Coffee shops", covers_per_week=10)["id"]


# ---- Editing -------------------------------------------------------------------

def test_editing_the_text_keeps_the_id_and_the_cover(jordan):
    id = save_coffee(jordan)
    result = memory.update(jordan, id, text="Work pays for 10 coffees a week.")
    assert result["updated"] and result["id"] == id
    m = jordan["memory"][0]
    assert m["text"] == "Work pays for 10 coffees a week." and m["covers"]["per_week"] == 10


def test_editing_the_cover_changes_what_spending_habits_leaves_out(jordan):
    id = save_coffee(jordan)
    before = planning.spending_habits(jordan)["covered_by_profile"][0]["covered_count"]
    memory.update(jordan, id, covers_habit="Coffee shops", covers_per_week=2)
    after = planning.spending_habits(jordan)["covered_by_profile"][0]["covered_count"]
    assert after < before


def test_a_cover_can_be_removed(jordan):
    id = save_coffee(jordan)
    memory.update(jordan, id, remove_cover=True)
    assert "covers" not in jordan["memory"][0]
    assert coffee_flagged(jordan)


def test_a_cover_can_be_added_to_a_plain_profile_fact(jordan):
    id = memory.remember(jordan, "profile", "Work pays for my coffee.")["id"]
    assert coffee_flagged(jordan)
    memory.update(jordan, id, covers_habit="Coffee shops", covers_per_week=10)
    assert not coffee_flagged(jordan)


def test_a_bad_edit_changes_nothing(jordan):
    id = save_coffee(jordan)
    assert "error" in memory.update(jordan, id, text="")
    assert "error" in memory.update(jordan, id, text="x" * (memory.MAX_TEXT + 1))
    assert "error" in memory.update(jordan, id, covers_habit="Coffee shops", covers_per_week=0)
    assert "error" in memory.update(jordan, id, covers_per_week=5)            # what is paid back?
    assert jordan["memory"][0]["text"] == COFFEE and jordan["memory"][0]["covers"]["per_week"] == 10


def test_only_profile_facts_take_a_cover(jordan):
    id = memory.remember(jordan, "note", "Saving for Japan in June.")["id"]
    assert "error" in memory.update(jordan, id, covers_habit="Coffee shops", covers_per_week=3)


def test_an_unknown_id_is_an_error(jordan):
    assert "error" in memory.update(jordan, "nope", text="hello")


def test_editing_a_correction_text_is_refused(jordan):
    """A correction's text describes its rule; changing one without the other would mislead."""
    id = memory.remember(jordan, "correction", "Starbucks is a work expense.", merchant="Starbucks",
                         category="GENERAL_SERVICES_OTHER_GENERAL_SERVICES")["id"]
    assert "error" in memory.update(jordan, id, text="Something else")


# ---- Pausing -------------------------------------------------------------------

def test_a_paused_profile_fact_leaves_the_prompt(jordan):
    id = save_coffee(jordan)
    memory.update(jordan, id, paused=True)
    block, _ = memory.prompt_block(jordan, "Do I have bad habits?")
    assert COFFEE not in block


def test_a_paused_cover_stops_counting(jordan):
    id = save_coffee(jordan)
    assert not coffee_flagged(jordan)
    memory.update(jordan, id, paused=True)
    assert coffee_flagged(jordan)
    memory.update(jordan, id, paused=False)
    assert not coffee_flagged(jordan)


def test_a_paused_correction_is_not_applied(jordan):
    id = memory.remember(jordan, "correction", "Starbucks is a work expense.", merchant="Starbucks",
                         category="GENERAL_SERVICES_OTHER_GENERAL_SERVICES")["id"]
    starbucks = lambda user: {t["category"] for t in memory.view(user)["transactions"].values()
                              if t["merchant"] == "Starbucks"}
    assert starbucks(jordan) == {"GENERAL_SERVICES"}
    memory.update(jordan, id, paused=True)
    assert starbucks(jordan) == {"FOOD_AND_DRINK"}


def test_a_paused_note_is_not_retrieved(jordan):
    id = memory.remember(jordan, "note", "Saving for a trip to Japan in June.")["id"]
    memory.update(jordan, id, paused=True)
    assert memory.relevant(jordan, "How is my Japan trip saving going?") == []


def test_the_page_sees_paused_and_the_cover_fields(jordan):
    id = save_coffee(jordan)
    memory.update(jordan, id, paused=True)
    entry = memory.public(jordan)[0]
    assert entry["paused"] is True
    assert entry["cover"] == {"habit": "Coffee shops", "per_week": 10.0}


def test_recall_marks_paused_memories(jordan):
    id = save_coffee(jordan)
    memory.update(jordan, id, paused=True)
    assert "(paused)" in memory.recall(jordan)["memories"][0]["text"]
