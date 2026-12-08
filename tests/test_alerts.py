"""Email alerts (src/alerts.py and the /api/alerts routes): what is found, that
each alert is sent once, and that nothing is mailed when alerts are off."""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

import server
from src import alerts, mailer, planning, store
from tests.fixture import CARD, CHECKING, make_user


def txn(id, d, amount, merchant, category="FOOD_AND_DRINK", sub="FOOD_AND_DRINK_RESTAURANT",
        account=CARD, pending=False):
    return {"id": id, "account_id": account, "date": d.isoformat(), "channel": "in store", "place": {},
            "merchant": merchant, "merchant_id": "", "via": [], "website": "", "logo": "",
            "description": merchant.upper(), "amount": amount, "currency": "USD", "category": category,
            "subcategory": sub, "pending": pending}


@pytest.fixture
def person(today):
    user = make_user(today, variant="empty")
    alerts.update(user, {"email": "me@example.com", "on": True}, today)
    return user


def add(user, *rows):
    user["transactions"].update({t["id"]: t for t in rows})


def kinds(found):
    return sorted(a["kind"] for a in found)


def test_nothing_is_due_while_alerts_are_off(today):
    user = make_user(today, variant="empty")
    add(user, txn("big", today, 900, "Best Buy"))
    assert alerts.due(user, today) == []


def test_turning_alerts_on_needs_a_valid_email(today):
    user = make_user(today, variant="empty")
    assert "error" in alerts.update(user, {"on": True}, today)
    assert "error" in alerts.update(user, {"email": "not-an-email", "on": True}, today)
    assert alerts.update(user, {"email": "a@b.co", "on": True}, today) == {"saved": True}
    assert user["alerts"]["since"] == today.isoformat()


def test_large_charge_and_deposit(person, today):
    add(person, txn("big", today, 450, "Best Buy"), txn("small", today, 12, "Chipotle"),
        txn("pay", today, -2150, "Acme Payroll", "INCOME", "INCOME_WAGES", CHECKING),
        txn("own", today, -500, "Transfer from savings", "TRANSFER_IN",
            "TRANSFER_IN_ACCOUNT_TRANSFER", CHECKING))
    found = alerts.due(person, today)
    assert kinds(found) == ["large_charge", "money_in"]
    assert any("$2,150.00" in a["title"] and "Acme Payroll" in a["title"] for a in found)


def test_thresholds_are_the_users(person, today):
    alerts.update(person, {"large_charge": 1000}, today)
    add(person, txn("big", today, 450, "Best Buy"))
    assert alerts.due(person, today) == []


def test_old_and_pending_charges_are_not_news(person, today):
    add(person, txn("old", today - timedelta(days=30), 900, "Old Purchase"),
        txn("wait", today, 900, "Still Pending", pending=True))
    assert alerts.due(person, today) == []


def test_budget_close_then_over(person, today):
    planning.set_budget(person, "Eating out", 100, "FOOD_AND_DRINK")
    add(person, txn("a", today, 85, "Chipotle"))
    near = alerts.due(person, today)
    assert [a["title"] for a in near] == ["Eating out: 85% of budget used"]
    alerts.record(person, near, "s", f"{today.isoformat()}T09:00:00+00:00")
    add(person, txn("b", today, 30, "Sweetgreen"))
    assert [a["title"] for a in alerts.due(person, today)] == ["Eating out: over budget"]


def test_low_balance(person, today):
    alerts.update(person, {"low_balance": 5000}, today)   # checking holds $2,400 available
    assert [a["kind"] for a in alerts.due(person, today)] == ["low_balance"]


def test_each_alert_is_sent_once(person, today):
    add(person, txn("big", today, 450, "Best Buy"))
    first = alerts.due(person, today)
    alerts.record(person, first, "s", f"{today.isoformat()}T09:00:00+00:00")
    assert alerts.due(person, today) == []
    assert person["alerts"]["history"][0]["items"][0]["title"] == "$450.00 at Best Buy"


def test_kinds_can_be_turned_off(person, today):
    alerts.update(person, {"kinds": {"large_charge": False}}, today)
    add(person, txn("big", today, 450, "Best Buy"))
    assert alerts.due(person, today) == []


def test_email_has_one_subject_for_many_alerts(person, today):
    add(person, txn("a", today, 450, "Best Buy"), txn("b", today, 300, "Apple"))
    subject, body = alerts.compose(alerts.due(person, today), "http://localhost:8000")
    assert subject == "MegaMoney: 2 things worth a look"
    assert "Best Buy" in body and "Apple" in body and "cannot move money" in body


# ---- The routes ----

@pytest.fixture
def client(today):
    with store.edit() as db:
        db.update(users={}, sessions={})
    c = TestClient(server.app)
    c.post("/api/register", json={"username": "tester", "password": "secret1"})
    with store.edit() as db:
        user = make_user(today, variant="empty")
        user["transactions"]["big"] = txn("big", today, 450, "Best Buy")
        db["users"]["tester"].update({k: user[k] for k in ("bank", "accounts", "transactions")})
    return c


def test_check_now_emails_once(client, monkeypatch):
    outbox = []
    monkeypatch.setattr(mailer, "send", lambda to, subject, text: outbox.append((to, subject)))
    assert client.post("/api/alerts", json={"email": "me@example.com", "on": True}).status_code == 200
    r = client.post("/api/alerts/check").json()
    assert r["found"] == 1 and outbox == [("me@example.com", "MegaMoney: $450.00 at Best Buy")]
    assert client.post("/api/alerts/check").json()["found"] == 0
    assert len(outbox) == 1


def test_failed_email_is_listed_with_the_reason(client, monkeypatch):
    def fail(*args):
        raise mailer.MailError("Email is not set up on this server.")
    monkeypatch.setattr(mailer, "send", fail)
    client.post("/api/alerts", json={"email": "me@example.com", "on": True})
    r = client.post("/api/alerts/check").json()
    assert r["found"] == 1 and r["error"]
    assert r["history"][0]["delivered"] is False


def test_bad_settings_are_refused(client):
    assert client.post("/api/alerts", json={"email": "nope", "on": True}).status_code == 400
    assert client.post("/api/alerts", json={"large_charge": -5}).status_code == 400
    assert client.post("/api/alerts/check").status_code == 409   # alerts are off
