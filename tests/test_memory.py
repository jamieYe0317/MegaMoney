"""The memory store in src/memory.py: corrections change the data every tool
reads, notes are retrieved by the question's words, and bad saves are refused."""

import copy

from tests.fixture import FACTS
from src import ledger, memory


def fix_tuition(user, **extra):
    return memory.remember(user, "correction", "The Columbia payment is tuition, not a gas bill.",
                           merchant="Columbia Gas", amount=FACTS["tuition"],
                           category="GENERAL_SERVICES_EDUCATION", **extra)


# ---- Corrections -------------------------------------------------------------

def test_correction_relabels_what_every_tool_reads(user):
    assert fix_tuition(user)["transactions_changed"] == 1
    view = memory.view(user)
    groups = {g["group"]: g["total"] for g in ledger.spending_summary(view, group_by="subcategory")["groups"]}
    assert groups["GENERAL_SERVICES_EDUCATION"] == FACTS["tuition"]
    assert groups["RENT_AND_UTILITIES_GAS_AND_ELECTRICITY"] < 2000   # only the real bills are left
    row = ledger.search_transactions(view, terms=["columbia"])["transactions"][0]
    assert row["category"] == "GENERAL_SERVICES_EDUCATION"
    assert "was Columbia Gas" in row["corrected_by_user"]


def test_correction_leaves_stored_data_as_the_bank_sent_it(user):
    before = copy.deepcopy(user["transactions"])
    fix_tuition(user, rename="Columbia tuition")
    memory.view(user)
    assert user["transactions"] == before


def test_corrected_charge_is_no_longer_unusual(user):
    fix_tuition(user)
    assert ledger.unusual(memory.view(user)) == {}


def test_not_recurring_hides_a_charge_the_user_says_is_not_a_subscription(user):
    assert "Blink Fitness" in [r["merchant"] for r in ledger.recurring_charges(user)["recurring"]]
    memory.remember(user, "correction", "Blink Fitness is pay as you go, not a subscription.",
                    merchant="Blink Fitness", not_recurring=True)
    assert "Blink Fitness" not in [r["merchant"] for r in ledger.recurring_charges(memory.view(user))["recurring"]]


def test_correction_matching_nothing_is_refused(user):
    result = memory.remember(user, "correction", "x", merchant="No Such Shop", category="TRAVEL")
    assert "matches no transaction" in result["error"] and not user.get("memory")


def test_correction_without_a_change_is_refused(user):
    assert "needs category" in memory.remember(user, "correction", "x", merchant="Netflix")["error"]


def test_duplicate_and_bad_kind_are_refused(user):
    memory.remember(user, "note", "My food budget is $300.")
    assert memory.remember(user, "note", "my food budget is $300.")["saved"] is False
    assert "kind" in memory.remember(user, "wish", "x")["error"]
    assert len(user["memory"]) == 1


def test_memory_is_capped(user):
    user["memory"] = [{"id": str(i), "kind": "note", "text": f"n{i}", "at": "2026"} for i in range(memory.MAX_MEMORIES)]
    assert "full" in memory.remember(user, "note", "one more")["error"]


# ---- Retrieval ---------------------------------------------------------------

def test_only_notes_that_share_words_are_retrieved(user):
    memory.remember(user, "note", "My eating out budget is $300 a month.", keywords=["restaurants"])
    memory.remember(user, "note", "Saving for a trip to Japan in June.")
    assert [m["text"] for m in memory.relevant(user, "How am I doing on eating out?")] == \
        ["My eating out budget is $300 a month."]
    assert [m["text"] for m in memory.relevant(user, "any restaurants this week?")] == \
        ["My eating out budget is $300 a month."]
    assert memory.relevant(user, "What's my checking balance?") == []


def test_prompt_block_lists_corrections_and_says_what_was_left_out(user):
    fix_tuition(user)
    memory.remember(user, "note", "Saving for a trip to Japan in June.")
    text, retrieved = memory.prompt_block(user, "What's my biggest expense?")
    assert "tuition" in text and "1 other note" in text and "Japan" not in text
    assert retrieved == []   # nothing matched the question's words
    _, retrieved = memory.prompt_block(user, "how much was tuition")
    assert [m["kind"] for m in retrieved] == ["correction"]


def test_recall_and_forget(user):
    saved = memory.remember(user, "note", "Saving for a trip to Japan in June.")
    assert memory.recall(user, "japan trip")["count"] == 1
    assert memory.recall(user, "netflix")["count"] == 0
    assert memory.recall(user)["count"] == 1
    assert memory.forget(user, saved["id"])["forgotten"] and user["memory"] == []
    assert "No memory" in memory.forget(user, "nope")["error"]
