"""The HTTP layer in server.py: the checks a chat message passes before it
reaches the agent, and what the user gets when something downstream fails."""

import pytest
from fastapi.testclient import TestClient

import server
from eval.fixture import make_user
from src import agent, plaid, store

MODEL = {"id": "fake:scripted", "name": "scripted", "provider": "Fake"}


@pytest.fixture
def client(monkeypatch, today):
    monkeypatch.setattr(agent, "models", lambda: [MODEL])
    with store.edit() as db:
        db.update(users={}, sessions={})
    c = TestClient(server.app)
    assert c.post("/api/register", json={"username": "tester", "password": "secret1"}).status_code == 200
    return c


def link_bank(today):
    with store.edit() as db:
        db["users"]["tester"].update(
            {k: v for k, v in make_user(today).items() if k in ("bank", "accounts", "transactions")})


def test_chat_needs_login():
    assert TestClient(server.app).post("/api/chat", json={"message": "hi"}).status_code == 401


@pytest.mark.parametrize("username,password", [("ab", "secret1"), ("bad name!", "secret1"),
                                               ("okname", "123")])
def test_register_rejects_bad_credentials(client, username, password):
    assert client.post("/api/register", json={"username": username, "password": password}).status_code == 400


def test_wrong_password_is_refused(client):
    assert client.post("/api/login", json={"username": "tester", "password": "nope00"}).status_code == 401


def test_empty_message_is_refused(client):
    assert client.post("/api/chat", json={"message": "   "}).status_code == 400


def test_unknown_model_is_refused(client, today):
    link_bank(today)
    assert client.post("/api/chat", json={"message": "hi", "model": "openai:gpt-1"}).status_code == 400


def test_no_model_key_is_reported(client, monkeypatch):
    monkeypatch.setattr(agent, "models", lambda: [])
    assert client.post("/api/chat", json={"message": "hi"}).status_code == 503


def test_chat_before_linking_a_bank_is_refused(client):
    assert client.post("/api/chat", json={"message": "hi"}).status_code == 409


def test_model_failure_becomes_502_and_saves_nothing(client, monkeypatch, today):
    link_bank(today)
    def down(*args):
        raise RuntimeError("503 overloaded")
    monkeypatch.setattr(agent, "respond", down)
    response = client.post("/api/chat", json={"message": "hi"})
    assert response.status_code == 502 and "model call failed" in response.json()["detail"]
    assert client.get("/api/chat").json() == []


def test_failed_resync_still_answers_from_partial_history(client, monkeypatch, today):
    link_bank(today)
    with store.edit() as db:
        db["users"]["tester"]["bank"]["status"] = ""
    def plaid_down(*args):
        raise plaid.PlaidError("Plaid unreachable")
    monkeypatch.setattr(plaid, "sync", plaid_down)
    monkeypatch.setattr(agent, "respond", lambda u, m, model: {"reply": "ok", "tools": [], "model": "x"})
    assert client.post("/api/chat", json={"message": "hi"}).status_code == 200


def test_access_token_never_reaches_the_browser(client, today):
    link_bank(today)
    assert "not-a-real-token" not in client.get("/api/me").text


@pytest.mark.xfail(strict=True, reason="Known gap: no length limit on chat messages")
def test_huge_message_is_refused(client, monkeypatch, today):
    link_bank(today)
    monkeypatch.setattr(agent, "respond", lambda u, m, model: {"reply": "ok", "tools": [], "model": "x"})
    assert client.post("/api/chat", json={"message": "a" * 200_000}).status_code == 400
