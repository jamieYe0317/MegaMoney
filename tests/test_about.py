"""About you (src/about.py): answers the bank cannot show, saved as profile facts."""

from datetime import date

import pytest

from evals.persona import build
from src import about, ledger, memory, planning

TODAY = date(2026, 12, 7)
JOB = {"work": {"choice": "Working"}}


@pytest.fixture
def jordan(monkeypatch):
    class Frozen(date):
        @classmethod
        def today(cls):
            return TODAY
    monkeypatch.setattr(ledger, "date", Frozen)
    return {**build(TODAY), "memory": [], "plans": {"budgets": [], "goals": []}, "chat": []}


def answer(user, id):
    return next(q for q in about.form(user) if q["id"] == id)["answer"]


def texts(user):
    return [m["text"] for m in user["memory"]]


def test_every_listed_choice_can_be_saved_and_is_in_every_prompt(jordan):
    for id, _, choices in about.QUESTIONS:
        for choice in choices:
            given = {"choice": choice, **({"what": "Rides"} if (id, choice) == ("paid_back", "Yes") else {})}
            assert about.save(jordan, {"work": {"choice": "Working"}, id: given}) == {"saved": True}
            assert answer(jordan, id)["choice"] == choice
            fact = next(m["text"] for m in jordan["memory"] if m["about"]["id"] == id)
            assert fact in memory.prompt_block(jordan, "anything at all")[0]
    assert len(jordan["memory"]) == 6   # one fact a question, not one a try


def test_the_job_questions_are_forgotten_without_a_job(jordan):
    job = {"match": {"choice": "Yes"}, "paid_back": {"choice": "No"}}
    about.save(jordan, {"work": {"choice": "Working"}, **job})
    assert len(jordan["memory"]) == 3
    about.save(jordan, {"work": {"choice": "Retired"}})
    assert texts(jordan) == ["I'm retired."]
    about.save(jordan, {"work": None, **job})
    assert jordan["memory"] == []


def test_answering_again_replaces_and_clearing_forgets(jordan):
    about.save(jordan, {"work": {"choice": "Student"}, "more": {"text": "  I move   in May. "}})
    about.save(jordan, {"work": {"choice": "Working"}})
    assert texts(jordan) == ["I move in May.", "I have a job."]
    about.save(jordan, {"work": None, "more": {"text": " "}})
    assert jordan["memory"] == [] and answer(jordan, "work") is None


def test_an_unchanged_answer_keeps_its_fact(jordan):
    about.save(jordan, {"work": {"choice": "Student"}})
    before = dict(jordan["memory"][0])
    about.save(jordan, {"work": {"choice": "Student"}})
    assert jordan["memory"] == [before]


def test_being_paid_back_for_a_habit_leaves_it_out_of_the_red_flags(jordan):
    flagged = lambda: any(f["flag"] == "Coffee shops" for f in planning.spending_habits(jordan)["flags"])
    assert flagged()
    about.save(jordan, {**JOB, "paid_back": {"choice": "Yes", "what": "Coffee shops", "amount": "10", "unit": "per_week"}})
    assert not flagged()
    about.save(jordan, {**JOB, "paid_back": {"choice": "No"}})
    assert flagged()


def test_being_paid_back_without_a_number_or_for_something_else_is_kept_in_words(jordan):
    about.save(jordan, {**JOB, "paid_back": {"choice": "Yes", "what": "Rides", "amount": ""}})
    assert texts(jordan)[-1] == "My job pays me back for rides." and "covers" not in jordan["memory"][-1]
    about.save(jordan, {**JOB, "paid_back": {"choice": "Yes", "what": about.OTHER, "other": "my phone bill",
                                      "amount": 40, "unit": "monthly_amount"}})
    assert texts(jordan)[1:] == ["My job pays me back for my phone bill, up to $40.00 a month."]


@pytest.mark.parametrize("answers", [
    {"salary": {"choice": "No"}}, {"work": {"choice": "Astronaut"}}, {"paid_back": {"choice": "Yes"}},
    {"paid_back": {"choice": "Yes", "what": about.OTHER}},
    {"paid_back": {"choice": "Yes", "what": "Rides", "amount": "lots"}},
    {"paid_back": {"choice": "Yes", "what": "Rides", "amount": "nan"}},
    {"more": {"text": "x" * 301}}])
def test_a_bad_answer_is_refused(jordan, answers):
    assert "error" in about.save(jordan, answers)


def test_an_answer_edited_in_settings_shows_as_edited_in_the_questions(jordan):
    about.save(jordan, {"more": {"text": "I move in May."}})
    memory.update(jordan, jordan["memory"][0]["id"], text="I move in June.")
    assert answer(jordan, "more") == {"text": "I move in June."}
