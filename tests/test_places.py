"""The map: where a city is (src/places.py), and what was spent in each
(planning.spending_by_city)."""

import pytest

from src import places, planning


def buy(id, amount, city="", region="", merchant="Shop", day="2026-03-02", category="FOOD_AND_DRINK"):
    place = {"city": city, "region": region} if city else {}
    return {"id": id, "account_id": "a", "date": day, "merchant": merchant, "description": merchant,
            "amount": amount, "currency": "USD", "category": category, "subcategory": "", "pending": False,
            "channel": "in store" if city else "online", "place": place}


def person(*rows):
    return {"transactions": {t["id"]: t for t in rows}, "accounts": []}


@pytest.mark.parametrize("city, state, near", [
    ("New York", "NY", (40.71, -74.01)), ("BROOKLYN", "ny", (40.65, -73.95)),
    ("St. Louis", "MO", (38.63, -90.24)), ("Ft Lauderdale", "FL", (26.14, -80.14)),
    ("San Francisco", "CA", (37.77, -122.42)), ("Nashville", "TN", (36.16, -86.78)),
    ("Edison", "NJ", (40.50, -74.36)), ("Washington", "DC", (38.90, -77.02))])
def test_cities_are_found_however_the_bank_writes_them(city, state, near):
    assert places.find(city, state) == pytest.approx(near, abs=.06)


def test_unknown_places_are_not_guessed():
    assert places.find("Nowhereville", "NY") is None
    assert places.find("Paris", "") is None and places.find("", "") is None and places.find(None, None) is None


def test_spending_is_added_up_by_city():
    found = planning.spending_by_city(person(
        buy("1", 10, "New York", "NY", "Cafe"), buy("2", 30, "NEW YORK", "NY", "Deli"),   # one city, two spellings
        buy("3", 5, "Naperville", "IL"), buy("4", 20), buy("5", 7, "Nowhereville", "NY")))
    assert [(c["city"], c["spent"], c["purchases"]) for c in found["cities"]] == [
        ("New York, NY", 40, 2), ("Naperville, IL", 5, 1)]
    assert found["cities"][0]["top"] == ["Deli", "Cafe"]
    assert found["not_shown"] == {"purchases": 2, "spent": 27}   # online, and a city not on the list


def test_refunds_and_transfers_are_not_purchases():
    found = planning.spending_by_city(person(
        buy("1", 10, "New York", "NY"), buy("2", -10, "New York", "NY"),
        buy("3", 500, "Naperville", "IL", category="TRANSFER_OUT")))
    assert [(c["city"], c["spent"]) for c in found["cities"]] == [("New York, NY", 10)]


def test_no_map_without_a_city():
    """Transactions saved before places were kept have no "place" at all."""
    old = buy("1", 10)
    del old["place"]
    assert planning.spending_by_city(person(old)) is None
    assert planning.spending_by_city(person()) is None
