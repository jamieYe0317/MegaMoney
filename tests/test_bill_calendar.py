"""The bill calendar (planning.bill_calendar) and its .ics file (src/ics.py)."""

from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient

import server
from src import ics, ledger, planning, store

TODAY = date(2026, 12, 9)


@pytest.fixture(autouse=True)
def december(monkeypatch):
    monkeypatch.setattr(planning, "_today", lambda: TODAY)


def charge(merchant, amount, days, category="GENERAL_SERVICES", account="chk"):
    return [{"id": f"{merchant}-{d}", "account_id": account, "date": d, "merchant": merchant, "description": merchant,
             "amount": amount, "currency": "USD", "category": category, "subcategory": "", "pending": False} for d in days]


def person(cash=500.0):
    rows = charge("Landlord", 900, ["2026-09-15", "2026-10-15", "2026-11-15"]) \
        + charge("Netflix", 17.99, ["2026-09-20", "2026-10-20", "2026-11-20"]) \
        + charge("Job", -1200, ["2026-09-30", "2026-10-30", "2026-11-30"], "INCOME") \
        + charge("Interest", -1.2, ["2026-09-28", "2026-10-28", "2026-11-28"], "INCOME")
    return {"transactions": {t["id"]: t for t in rows},
            "accounts": [{"id": "chk", "name": "Checking", "mask": "1234", "type": "depository", "subtype": "checking",
                          "balance": cash, "available": cash, "currency": "USD"}]}


def test_three_whole_months_of_bills_and_paydays():
    found = planning.bill_calendar(person(5000))
    assert (found["from"], found["to"]) == ("2026-12-09", "2027-02-28")
    assert [b["date"] for b in found["bills"] if b["merchant"] == "Landlord"] == ["2026-12-15", "2027-01-15", "2027-02-15"]
    assert {p["source"] for p in found["paydays"]} == {"Job"}   # a dollar of interest is not a payday
    assert found["short"] == []


def test_the_day_the_cash_runs_short():
    short = planning.bill_calendar(person(500))["short"]
    assert [s["date"] for s in short] == ["2026-12-15"] and "Landlord" in short[0]["warning"]


def test_nothing_repeating_means_no_calendar():
    assert planning.bill_calendar({"transactions": {}, "accounts": []}) is None


def unfold(text):
    return text.replace("\r\n ", "").split("\r\n")


def test_the_file_has_one_all_day_event_a_bill():
    text = ics.bills([{"date": "2026-12-31", "merchant": "Landlord", "amount": 1150.0, "cadence": "monthly"}],
                     datetime(2026, 12, 9, 12, tzinfo=timezone.utc))
    lines = unfold(text)
    assert lines[0] == "BEGIN:VCALENDAR" and text.endswith("END:VCALENDAR\r\n")
    assert "DTSTART;VALUE=DATE:20261231" in lines and "DTEND;VALUE=DATE:20270101" in lines
    assert "SUMMARY:Landlord\\, about $1\\,150.00 (expected)" in lines
    assert "DTSTAMP:20261209T120000Z" in lines


def test_a_merchant_name_cannot_add_fields_and_long_lines_are_folded():
    text = ics.bills([{"date": "2026-12-31", "merchant": "Café; A\\B\r\nEND:VEVENT\nATTACH:x " + "é" * 80,
                       "amount": 5, "cadence": "weekly"}])
    assert text.count("\r\nEND:VEVENT") == 1 and "\r\nATTACH" not in text
    assert all(len(line.encode()) <= 75 for line in text.split("\r\n"))
    assert any(line.startswith("SUMMARY:Café\\; A\\\\B END:VEVENT ATTACH:x é") for line in unfold(text))


def test_a_bill_keeps_its_id_when_its_date_moves_a_little():
    def ids(*rows):
        return [l for l in unfold(ics.bills([dict(zip(("date", "merchant", "amount", "cadence"), r)) for r in rows]))
                if l.startswith("UID:")]
    assert ids(("2026-12-20", "Netflix", 17.99, "monthly")) == ids(("2026-12-21", "Netflix", 19.99, "monthly"))
    two = ids(("2026-12-20", "Apple", 2.99, "monthly"), ("2026-12-20", "Apple", 9.99, "monthly"))
    assert len(set(two)) == 2


def test_the_download(monkeypatch):
    with store.edit() as db:
        db.update(users={}, sessions={})
    c = TestClient(server.app)
    assert c.get("/api/bills.ics").status_code == 401
    c.post("/api/register", json={"username": "tester", "password": "secret1"})
    assert c.get("/api/bills.ics").status_code == 409
    with store.edit() as db:
        db["users"]["tester"].update(person())
    r = c.get("/api/bills.ics")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/calendar")
    assert "megamoney-bills.ics" in r.headers["content-disposition"]
    assert r.text.count("BEGIN:VEVENT") == 6
    assert "1234" not in r.text and "Checking" not in r.text   # no account details leave the app


def test_the_recurring_list_and_the_calendar_agree_on_the_next_date():
    """A monthly bill from the 1st is next due on the 1st, not 30 days later."""
    user = person(5000)
    user["transactions"].update({t["id"]: t for t in charge("Gym", 25, ["2026-10-01", "2026-11-01", "2026-12-01"])})
    listed = next(r for r in ledger.recurring_charges(user, TODAY)["recurring"] if r["merchant"] == "Gym")
    due = next(b for b in planning.bill_calendar(user)["bills"] if b["merchant"] == "Gym")
    assert listed["next_expected"] == due["date"] == "2027-01-01"
