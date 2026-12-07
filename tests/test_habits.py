"""spending_habits in src/planning.py, on the made-up demo customer Jordan
(evals/persona.py), whose habits are known because we planted them."""

from datetime import date

import pytest

from evals.persona import build
from src import guardrails, ledger, planning

TODAY = date(2026, 12, 7)


@pytest.fixture
def jordan(monkeypatch):
    class Frozen(date):
        @classmethod
        def today(cls):
            return TODAY
    monkeypatch.setattr(ledger, "date", Frozen)
    return {**build(TODAY), "memory": [], "plans": {"budgets": [], "goals": []}}


def flags(user):
    return {f["flag"]: f for f in planning.spending_habits(user)["flags"]}


def test_the_persona_is_the_same_every_time():
    assert build(TODAY) == build(TODAY)


def test_spending_more_than_income_comes_first(jordan):
    result = planning.spending_habits(jordan)
    assert result["monthly_spending"] > result["monthly_income"] > 0
    assert result["flags"][0]["flag"] == "Spending more than you earn"


def test_twice_a_day_coffee_gets_a_machine_estimate(jordan):
    coffee = flags(jordan)["Coffee shops"]
    assert "Starbucks" in coffee["what"] and coffee["severity"] == "high"
    estimates = coffee["estimates"]
    assert estimates["machine_price_estimate"] == planning.ESTIMATE["coffee_machine"]
    assert 0 < estimates["payback_days_estimate"] < 60 and estimates["first_year_saving_estimate"] > 1000


def test_clothes_show_the_payday_splurge(jordan):
    clothes = flags(jordan)["Clothes and shopping"]
    assert clothes["payday_share_percent"] >= 50


def test_betting_is_serious_and_counts_winnings(jordan):
    betting = flags(jordan)["Betting"]
    assert betting["severity"] == "high" and betting["won_back"] >= 0
    assert "1-800-GAMBLER" in betting["suggestion"]


def test_overlapping_services_and_fees_and_plans(jordan):
    found = flags(jordan)
    assert len(found["Overlapping fitness"]["services"]) == 4
    assert set(found["Overlapping music streaming"]["services"]) == {"Spotify", "Apple Music"}
    assert "Overdraft Fee" in found["Bank fees"]["what"]
    assert "Buy now, pay later plans" in found


def test_one_offs_are_not_made_yearly(jordan):
    one_offs = flags(jordan)["Big one-off purchases"]
    assert one_offs["yearly_cost"] < one_offs["monthly_cost"] * 12


def test_every_amount_in_the_flags_is_one_the_reply_check_accepts(jordan):
    """The model quotes these flags; their amounts must pass the output check."""
    result = planning.spending_habits(jordan)
    text = " ".join(f["what"] + " " + f["suggestion"] for f in result["flags"])
    assert guardrails.unsupported_amounts(text, guardrails.known_numbers(result)) == []


def test_a_quiet_month_raises_no_habit_flags(jordan):
    quiet = {**jordan, "transactions": {k: t for k, t in jordan["transactions"].items()
                                        if t["merchant"] in {"Greenpoint Lofts", "Brightline Media Payroll"}}}
    assert planning.spending_habits(quiet)["flags"] == []


def test_two_prices_on_one_day_do_not_crash_recurring_charges(jordan):
    rows = {f"t{i}": {"id": f"t{i}", "account_id": "jordan-card", "date": d, "merchant": "Klarna",
                      "description": "KLARNA", "amount": a, "currency": "USD", "category": "LOAN_PAYMENTS",
                      "subcategory": "LOAN_PAYMENTS_OTHER_PAYMENT", "pending": False}
            for i, (d, a) in enumerate([("2026-10-01", 40.0), ("2026-10-15", 40.0),
                                        ("2026-10-29", 40.0), ("2026-10-29", 55.0), ("2026-11-12", 55.0)])}
    ledger.recurring_charges({**jordan, "transactions": rows}, TODAY)   # used to raise IndexError


# ---- Found from the data, over a whole year --------------------------------------

def coffee_rows(user, start, end):
    return [t for t in user["transactions"].values()
            if t["merchant"] == "Starbucks" and start <= t["date"] <= end and t["amount"] > 0]


def test_the_twice_a_day_pattern_is_found_in_the_transactions(jordan):
    """Nobody tells the tool about Starbucks: it reads two charges on most workdays."""
    coffee = flags(jordan)["Coffee shops"]
    assert "twice a day on workdays" in coffee["pattern"]
    assert coffee["workdays_with_2_or_more_percent"] >= 90
    assert 1.8 <= coffee["per_workday"] <= 2.2


def test_the_default_window_is_a_whole_year(jordan):
    result = planning.spending_habits(jordan)
    assert result["from"] == "2025-12-07" and result["to"] == "2026-12-07"
    assert result["months_covered"] >= 11.9


def test_yearly_cost_is_the_real_twelve_month_total_not_a_month_times_twelve(jordan):
    coffee = flags(jordan)["Coffee shops"]
    rows = coffee_rows(jordan, "2025-12-07", "2026-12-07")
    assert coffee["count"] == len(rows)
    assert coffee["yearly_cost"] == round(sum(t["amount"] for t in rows), 2)
    assert coffee["yearly_is"] == "actual"


def test_a_shorter_window_says_its_yearly_cost_is_projected(jordan):
    coffee = {f["flag"]: f for f in planning.spending_habits(jordan, months=3)["flags"]}["Coffee shops"]
    assert coffee["yearly_is"] == "projected from 3 months"
