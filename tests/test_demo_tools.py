"""Demo tools (src/demo_tools.py and /api/demo/*): adding a charge mid-demo sets
off an alert, through Plaid's sandbox or stored directly. Plaid and mail are
always replaced here: nothing reaches Plaid or sends an email."""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

import server
from src import alerts, demo_tools, ledger, mailer, planning, plaid, store
from tests.fixture import make_user


@pytest.fixture
def outbox(monkeypatch):
    sent = []
    monkeypatch.setattr(mailer, "send", lambda to, subject, text: sent.append(subject))
    return sent


@pytest.fixture
def client(monkeypatch, outbox, today):
    monkeypatch.setenv("DEMO_TOOLS", "1")
    monkeypatch.setattr(plaid, "configured", lambda: False)     # no Plaid unless a test says so
    with store.edit() as db:
        db.update(users={}, sessions={})
    c = TestClient(server.app)
    c.post("/api/register", json={"username": "tester", "password": "secret1"})
    with store.edit() as db:
        user = db["users"]["tester"]
        user.update({k: v for k, v in make_user(today, variant="empty").items()
                     if k in ("bank", "accounts", "transactions")})
        code = alerts.start_verify(user, "me@example.com", server.datetime.now(server.timezone.utc))["code"]
        alerts.verify(user, code, server.datetime.now(server.timezone.utc))
        alerts.update(user, {"on": True}, today - timedelta(days=30))
        planning.set_budget(user, "Eating out", 50, "FOOD_AND_DRINK")
        user["plans"]["budgets"][-1]["at"] = f"{(today - timedelta(days=1)).isoformat()}T12:00:00+00:00"
    return c


def test_off_unless_turned_on(client, monkeypatch):
    monkeypatch.setenv("DEMO_TOOLS", "")
    assert client.post("/api/demo/charge", json={"merchant": "DoorDash", "amount": 45}).status_code == 404
    assert client.get("/api/alerts").json()["demo"]["enabled"] is False


def test_a_local_charge_sets_off_the_budget_alert(client, outbox):
    r = client.post("/api/demo/charge", json={"merchant": "DoorDash", "amount": 45}).json()
    assert r["via_plaid"] is False and r["found"] == 1
    assert outbox == ["MegaMoney: Eating out: 90% of budget used"]
    assert r["demo"]["local_charges"] == 1


def test_demo_charges_can_be_removed(client):
    client.post("/api/demo/charge", json={"merchant": "DoorDash", "amount": 45})
    r = client.post("/api/demo/clear").json()
    assert r["count"] == 1 and r["demo"]["local_charges"] == 0


def test_bad_charges_are_refused(client):
    assert client.post("/api/demo/charge", json={"merchant": " ", "amount": 45}).status_code == 400
    assert client.post("/api/demo/charge", json={"merchant": "X", "amount": 0}).status_code == 400


def test_budgets_and_alerts_can_start_from_yesterday(client, today):
    """A budget set today, and alerts turned on today, would not count today's charges."""
    with store.edit() as db:
        user = db["users"]["tester"]
        user["plans"]["budgets"][-1]["at"] = f"{today.isoformat()}T09:00:00+00:00"
        user["alerts"]["since"] = today.isoformat()
    assert client.post("/api/demo/charge", json={"merchant": "DoorDash", "amount": 45}).json()["found"] == 0
    client.post("/api/demo/clear")
    assert client.post("/api/demo/start-from-yesterday").json()["count"] == 1
    assert client.get("/api/alerts").json()["since"] == (today - timedelta(days=1)).isoformat()
    assert client.post("/api/demo/charge", json={"merchant": "Chipotle", "amount": 45}).json()["found"] == 1


def test_a_sandbox_bank_gets_the_charge_through_plaid(client, monkeypatch, outbox, today):
    """The charge is created at Plaid and comes back through sync, like a real one."""
    monkeypatch.setattr(plaid, "configured", lambda: True)
    monkeypatch.setattr(plaid, "env", lambda: "sandbox")
    created, syncs = [], []
    monkeypatch.setattr(plaid, "sandbox_add_transaction",
                        lambda token, description, amount, day: created.append((description, amount, day)))
    monkeypatch.setattr(plaid, "accounts", lambda token: {"accounts": [], "institution": "Eval Bank"})
    monkeypatch.setattr(server.time, "sleep", lambda s: None)

    def sync(token, cursor):
        syncs.append(cursor)
        added = [] if len(syncs) < 2 else [{    # Plaid hands it back on the second try
            "transaction_id": "plaid-new", "account_id": "acc_checking", "date": today.isoformat(),
            "name": "DoorDash", "merchant_name": "DoorDash", "amount": 45.0,
            "personal_finance_category": {"primary": "FOOD_AND_DRINK",
                                          "detailed": "FOOD_AND_DRINK_RESTAURANT"}}]
        return {"added": added, "modified": [], "removed": [], "cursor": f"c{len(syncs)}",
                "status": plaid.HISTORY_COMPLETE}
    monkeypatch.setattr(plaid, "sync", sync)

    r = client.post("/api/demo/charge", json={"merchant": "DoorDash", "amount": 45}).json()
    assert created == [("DoorDash", 45.0, today.isoformat())]
    assert r["via_plaid"] is True and r["added"]["category"] == "FOOD_AND_DRINK" and r["found"] == 1
    assert len(syncs) == 2 and r["demo"]["local_charges"] == 0


def test_the_plaid_call_refuses_outside_the_sandbox(monkeypatch):
    monkeypatch.setattr(plaid, "env", lambda: "production")
    with pytest.raises(plaid.PlaidError):
        plaid.sandbox_add_transaction("token", "DoorDash", 45, date.today().isoformat())
