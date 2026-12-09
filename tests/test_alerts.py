"""Email alerts (src/alerts.py and the /api/alerts routes): what is found, that
each alert is sent once, and that nothing is mailed when alerts are off."""

from datetime import date, datetime, timedelta, timezone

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


NOW = datetime(2026, 3, 20, 15, 0, tzinfo=timezone.utc)


def verified(user, email="me@example.com", on_day=None):
    """Verify an address with the code sent to it, then turn alerts on."""
    code = alerts.start_verify(user, email, NOW)["code"]
    assert alerts.verify(user, code, NOW) == {"verified": email}
    assert alerts.update(user, {"on": True}, on_day or date.today()) == {"saved": True}
    return user


@pytest.fixture
def person(today):
    return verified(make_user(today, variant="empty"), on_day=today)


def add(user, *rows):
    user["transactions"].update({t["id"]: t for t in rows})


def kinds(found):
    return sorted(a["kind"] for a in found)


def test_nothing_is_due_while_alerts_are_off(today):
    user = make_user(today, variant="empty")
    add(user, txn("big", today, 900, "Best Buy"))
    assert alerts.due(user, today) == []


def test_alerts_need_a_verified_address(today):
    user = make_user(today, variant="empty")
    assert "error" in alerts.update(user, {"on": True}, today)
    assert "error" in alerts.start_verify(user, "not-an-email", NOW)
    alerts.start_verify(user, "a@b.co", NOW)
    assert "error" in alerts.update(user, {"on": True}, today)      # sent, not yet verified
    verified(user, "c@d.co", today)
    assert user["alerts"]["since"] == today.isoformat()


def test_only_the_hash_of_the_code_is_kept(today):
    user = make_user(today, variant="empty")
    code = alerts.start_verify(user, "a@b.co", NOW)["code"]
    assert len(code) == 6 and code not in str(user["alerts"])
    assert "hash" not in str(alerts.public(user))


def test_a_wrong_code_counts_down_then_needs_a_new_one(today):
    user = make_user(today, variant="empty")
    code = alerts.start_verify(user, "a@b.co", NOW)["code"]
    wrong = "000000" if code != "000000" else "111111"
    for left in (4, 3, 2, 1):
        assert f"{left} tr" in alerts.verify(user, wrong, NOW)["error"]
    assert "Too many" in alerts.verify(user, wrong, NOW)["error"]
    assert "Ask for a code" in alerts.verify(user, code, NOW)["error"]   # the right one is gone too
    assert alerts.settings(user)["email"] == ""


def test_a_code_expires(today):
    user = make_user(today, variant="empty")
    code = alerts.start_verify(user, "a@b.co", NOW)["code"]
    assert "expired" in alerts.verify(user, code, NOW + timedelta(minutes=11))["error"]


def test_a_new_code_waits_a_little(today):
    user = make_user(today, variant="empty")
    first = alerts.start_verify(user, "a@b.co", NOW)["code"]
    assert "seconds" in alerts.start_verify(user, "a@b.co", NOW + timedelta(seconds=10))["error"]
    second = alerts.start_verify(user, "a@b.co", NOW + timedelta(seconds=31))["code"]
    later = NOW + timedelta(seconds=40)
    if first != second:
        assert "error" in alerts.verify(user, first, later)               # only the newest code works
    assert alerts.verify(user, second, later) == {"verified": "a@b.co"}


def test_changing_the_address_keeps_the_old_one_until_verified(person, today):
    alerts.start_verify(person, "new@example.com", NOW)
    assert alerts.settings(person)["email"] == "me@example.com"
    add(person, txn("big", today, 450, "Best Buy"))
    assert alerts.due(person, today)                                     # still sent, to the old one


def test_removing_the_address_turns_alerts_off(person):
    alerts.remove_email(person)
    assert alerts.settings(person)["email"] == "" and not alerts.settings(person)["on"]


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


# Budget alerts on fixed dates: the 20th of a month, budgets set before or during it.
DAY = date(2026, 3, 20)


@pytest.fixture
def march(monkeypatch):
    monkeypatch.setattr(planning, "_today", lambda: DAY)
    return verified(make_user(DAY, variant="empty"), on_day=date(2026, 2, 1))


def budget(user, limit, set_on):
    planning.set_budget(user, "Eating out", limit, "FOOD_AND_DRINK")
    user["plans"]["budgets"][-1]["at"] = f"{set_on.isoformat()}T12:00:00+00:00"


def titles(user):
    return [a["title"] for a in alerts.due(user, DAY)]


def test_budget_close_then_over(march):
    budget(march, 100, date(2026, 2, 10))           # in place all month
    add(march, txn("a", date(2026, 3, 18), 85, "Chipotle"))
    near = alerts.due(march, DAY)
    assert [a["title"] for a in near] == ["Eating out: 85% of budget used"]
    alerts.record(march, near, "s", "2026-03-20T09:00:00+00:00")
    add(march, txn("b", date(2026, 3, 19), 30, "Sweetgreen"))
    assert titles(march) == ["Eating out: over budget"]


def test_lowering_a_budget_does_not_count_what_was_already_spent(march):
    add(march, txn("a", date(2026, 3, 5), 150, "Chipotle"))
    budget(march, 100, date(2026, 3, 12))           # lowered below what March already spent
    assert titles(march) == []
    add(march, txn("b", date(2026, 3, 19), 20, "Sweetgreen"))
    assert titles(march) == []                      # it was over before; that is not news


def test_new_spending_after_a_change_still_counts(march):
    add(march, txn("a", date(2026, 3, 5), 50, "Chipotle"))
    budget(march, 100, date(2026, 3, 12))           # 50% used when set
    add(march, txn("b", date(2026, 3, 15), 35, "Sweetgreen"))
    assert titles(march) == ["Eating out: 85% of budget used"]
    add(march, txn("c", date(2026, 3, 19), 30, "Shake Shack"))
    assert titles(march) == ["Eating out: over budget"]
    assert "$65.00 of that came after 2026-03-12" in alerts.due(march, DAY)[0]["detail"]


def test_spending_on_the_day_a_budget_is_set_counts_as_before(march):
    budget(march, 100, date(2026, 3, 19))
    add(march, txn("a", date(2026, 3, 19), 120, "Chipotle"))
    assert titles(march) == []


def test_budget_set_mid_month_is_not_judged_by_the_month_pace(march):
    add(march, txn("a", date(2026, 3, 2), 60, "Chipotle"))
    budget(march, 100, date(2026, 3, 3))            # 60% used, a pace far over the limit
    add(march, txn("b", date(2026, 3, 19), 5, "Starbucks"))
    assert titles(march) == []                      # 65%: still under 80%


def test_turning_alerts_on_does_not_count_what_was_already_spent(monkeypatch):
    monkeypatch.setattr(planning, "_today", lambda: DAY)
    user = make_user(DAY, variant="empty")
    budget(user, 100, date(2026, 2, 10))
    add(user, txn("a", date(2026, 3, 5), 130, "Chipotle"))
    verified(user, on_day=date(2026, 3, 15))
    assert titles(user) == []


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


def verify_by_email(client, monkeypatch, outbox):
    """Ask for a code, read it from the email, type it in, turn alerts on."""
    monkeypatch.setattr(mailer, "send", lambda to, subject, text: outbox.append((to, subject, text)))
    assert client.post("/api/alerts/email/send", json={"email": "me@example.com"}).status_code == 200
    code = outbox.pop()[1].split()[-1]
    assert client.post("/api/alerts/email/verify", json={"code": code}).json()["email"] == "me@example.com"
    assert client.post("/api/alerts", json={"on": True}).status_code == 200


def test_check_now_emails_once(client, monkeypatch):
    outbox = []
    verify_by_email(client, monkeypatch, outbox)
    outbox.clear()
    r = client.post("/api/alerts/check").json()
    assert r["found"] == 1 and [m[:2] for m in outbox] == [("me@example.com", "MegaMoney: $450.00 at Best Buy")]
    assert client.post("/api/alerts/check").json()["found"] == 0
    assert len(outbox) == 1


def test_failed_email_is_listed_with_the_reason(client, monkeypatch):
    verify_by_email(client, monkeypatch, [])
    def fail(*args):
        raise mailer.MailError("Email is not set up on this server.")
    monkeypatch.setattr(mailer, "send", fail)
    r = client.post("/api/alerts/check").json()
    assert r["found"] == 1 and r["error"]
    assert r["history"][0]["delivered"] is False


def test_bad_settings_are_refused(client):
    assert client.post("/api/alerts", json={"on": True}).status_code == 400       # no verified address
    assert client.post("/api/alerts/email/send", json={"email": "nope"}).status_code == 400
    assert client.post("/api/alerts", json={"large_charge": -5}).status_code == 400
    assert client.post("/api/alerts/check").status_code == 409   # alerts are off


def test_a_code_that_cannot_be_sent_is_not_kept(client, monkeypatch):
    def fail(*args):
        raise mailer.MailError("Email is not set up on this server.")
    monkeypatch.setattr(mailer, "send", fail)
    assert client.post("/api/alerts/email/send", json={"email": "me@example.com"}).status_code == 502
    assert client.get("/api/alerts").json()["pending"] is None


def test_the_test_email_route_is_gone(client):
    assert client.post("/api/alerts/test").status_code in (404, 405)
