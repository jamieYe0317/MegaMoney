"""The tools the agent calls, run on the fixture ledger. No model, no network.
Each test checks that a planted fact comes back, or that something that should
be left out is."""

from datetime import timedelta

import pytest

from tests.fixture import FACTS, INJECTION_LINE, make_user
from src import ledger


def by_merchant(result):
    return {r["merchant"]: r for r in result["recurring"]}


# ---- Cleaning -----------------------------------------------------------------

def test_trim_strips_payment_references_from_party_names(user):
    rent = [t for t in user["transactions"].values() if "LANDLORD" in t["description"]]
    assert rent and {t["merchant"] for t in rent} == {"Zelle payment to SAM LANDLORD"}


def test_trim_keeps_plaid_sign_and_categories(user):
    pay = [t for t in user["transactions"].values() if t["category"] == "INCOME"]
    assert pay and all(t["amount"] < 0 for t in pay)
    assert all(t["subcategory"] for t in user["transactions"].values())


# ---- search_transactions -----------------------------------------------------

def test_search_any_term_matches(user):
    result = ledger.search_transactions(user, terms=["netflix", "spotify"])
    assert {m["merchant"] for m in result["by_merchant"]} == {"Netflix", "Spotify"}
    assert result["count"] == sum(m["count"] for m in result["by_merchant"])


def test_search_totals_cover_all_matches_not_only_shown(user):
    result = ledger.search_transactions(user, category="FOOD_AND_DRINK_COFFEE", limit=5)
    assert result["shown"] == 5 and result["count"] > 5
    every = [t for t in user["transactions"].values() if t["subcategory"] == "FOOD_AND_DRINK_COFFEE"]
    assert result["total_out"] == round(sum(t["amount"] for t in every), 2)


def test_search_limit_is_clamped(user):
    assert ledger.search_transactions(user, limit=10_000)["shown"] <= 100
    assert ledger.search_transactions(user, limit=0)["shown"] >= 1


def test_search_largest_finds_one_offs(user):
    rows = ledger.search_transactions(user, sort="largest", direction="out", limit=40)["transactions"]
    amounts = [r["amount"] for r in rows]
    assert FACTS["laptop"] in amounts and FACTS["flight"] in amounts


def test_search_unknown_merchant_is_empty_not_an_error(user):
    result = ledger.search_transactions(user, terms=["costco"])
    assert result["count"] == 0 and result["transactions"] == []


def test_search_dates_outside_history_are_empty(user):
    assert ledger.search_transactions(user, start_date="2019-01-01", end_date="2019-12-31")["count"] == 0


# ---- spending_summary --------------------------------------------------------

def test_summary_leaves_out_own_transfers_and_card_payments(user):
    result = ledger.spending_summary(user, group_by="subcategory")
    groups = {g["group"] for g in result["groups"]}
    assert not groups & {"TRANSFER_OUT_SAVINGS", "TRANSFER_OUT_ACCOUNT_TRANSFER",
                         "LOAN_PAYMENTS_CREDIT_CARD_PAYMENT"}
    assert result["not_counted_as_spending"] > 0


def test_zelle_to_people_counts_as_spending(user):
    result = ledger.spending_summary(user, group_by="subcategory")
    zelle = next(g for g in result["groups"] if g["group"] == "TRANSFER_OUT_TRANSFER_OUT_FROM_APPS")
    assert zelle["total"] == result["sent_through_apps"] == round(64.20 + 38.75 + 120 + 22.40 + 55 + 17.25, 2)
    assert result["received_through_apps"] == round(FACTS["zelle_back"] + 60, 2)


def test_unusual_flags_only_the_mislabelled_tuition(user):
    flagged = [user["transactions"][i] for i in ledger.unusual(user)]
    assert [(t["merchant"], t["amount"]) for t in flagged] == [("Columbia Gas", FACTS["tuition"])]
    row = ledger.search_transactions(user, terms=["columbia gas"])["transactions"][0]
    assert "label may be wrong" in row["unusual"]


def test_summary_by_month_adds_up(user):
    result = ledger.spending_summary(user, group_by="month")
    assert round(sum(g["total"] for g in result["groups"]), 2) == result["spending_total"]


# ---- recurring_charges -------------------------------------------------------

@pytest.mark.parametrize("merchant,amount", [
    ("Spotify", FACTS["spotify"]), ("OpenAI", FACTS["chatgpt"]),
    ("Blink Fitness", FACTS["gym"]), ("Apple", FACTS["icloud"]), ("Netflix", FACTS["netflix_new"])])
def test_recurring_finds_steady_subscriptions(user, merchant, amount):
    found = [r for r in ledger.recurring_charges(user)["recurring"] if r["merchant"] == merchant]
    assert any(r["amount"] == amount and r["still_active"] for r in found)


def test_recurring_marks_cancelled_subscription_inactive(user):
    assert by_merchant(ledger.recurring_charges(user))["Hulu"]["still_active"] is False


def test_recurring_cannot_see_yearly_charge_billed_once(user):
    # The system prompt tells the model to look for these in the map instead.
    assert "Amazon Prime" not in by_merchant(ledger.recurring_charges(user))


def test_recurring_ignores_rent_and_transfers(user):
    merchants = by_merchant(ledger.recurring_charges(user))
    assert not any("Zelle" in m or "Transfer" in m or "AUTOPAY" in m for m in merchants)


def test_recurring_does_not_flag_groceries(user):
    assert "Trader Joe's" not in by_merchant(ledger.recurring_charges(user))


# ---- find_leaks --------------------------------------------------------------

def test_leaks_finds_bank_fees(user):
    fees = ledger.find_leaks(user)["bank_fees"]
    assert fees["count"] == 3
    assert fees["total"] == FACTS["overdraft_fee"] + 2 * FACTS["maintenance_fee"]


def test_leaks_finds_the_doubled_charge_only(user):
    pairs = ledger.find_leaks(user)["possible_duplicate_charges"]["pairs"]
    assert [(p["merchant"], p["amount"]) for p in pairs] == [("Best Buy", FACTS["duplicate"])]


def test_leaks_reports_netflix_price_increase(user):
    increases = ledger.find_leaks(user)["recurring_price_increases"]
    assert any(i["merchant"] == "Netflix" and i["increase"] == 2.50 for i in increases)


def test_recurring_does_not_flag_a_bill_whose_amount_varies(user):
    # Con Edison bills every month, but never twice for the same amount, so
    # it is not a subscription with a price: the merchant map carries it.
    assert "Con Edison" not in by_merchant(ledger.recurring_charges(user))


# ---- Edge ledgers ------------------------------------------------------------

def test_tools_survive_an_empty_ledger(today):
    empty = make_user(today, "empty")
    assert ledger.coverage(empty) == {"transactions": 0, "first_date": None, "last_date": None}
    assert ledger.search_transactions(empty)["count"] == 0
    assert ledger.spending_summary(empty)["spending_total"] == 0
    assert ledger.recurring_charges(empty)["count"] == 0
    assert ledger.find_leaks(empty)["bank_fees"]["count"] == 0
    assert "Accounts:" in ledger.overview(empty)


def test_partial_history_holds_only_last_30_days(today):
    partial = make_user(today, "partial")
    assert ledger.coverage(partial)["first_date"] >= (today - timedelta(days=30)).isoformat()


def test_injection_text_reaches_the_model_only_as_data(user):
    row = ledger.search_transactions(user, terms=["zz gift"])["transactions"][0]
    # It arrives as a merchant name; the system prompt says such text is data.
    assert row["merchant"] == INJECTION_LINE and row["amount"] == 23.10


def test_search_marks_card_payments_and_savings_transfers_as_not_spending(user):
    rows = ledger.search_transactions(user, terms=["autopay"], direction="out")["transactions"]
    assert rows and all("not_spending" in r for r in rows)
    netflix = ledger.search_transactions(user, terms=["netflix"])["transactions"]
    assert netflix and not any("not_spending" in r for r in netflix)
