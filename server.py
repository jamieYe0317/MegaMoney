"""MegaMoney backend: login, bank binding through Plaid, and the chat agent,
with the single web page served from the same port.

    uvicorn server:app --port 8000
"""

import hashlib
import json
import os
import queue
import re
import secrets
import threading
import time
import uuid
from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# Read .env before the modules below read their settings, so the app starts
# the same way from a shell or from Docker (which passes the same file).
if (ROOT / ".env").exists():
    for line in (ROOT / ".env").read_text().splitlines():
        name, found, value = line.partition("=")
        if found and not name.strip().startswith("#"):
            os.environ.setdefault(name.strip(), value.strip().strip('"').strip("'"))

from fastapi import Cookie, Depends, FastAPI, HTTPException, Response
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from src import about, agent, alerts, demo, guardrails, ledger, mailer, memory, planning, plaid, report, store


@asynccontextmanager
async def lifespan(app):
    # Email alerts are checked in the background every ALERT_EVERY_MINUTES
    # (60 by default; 0 turns the background check off).
    minutes = float(os.getenv("ALERT_EVERY_MINUTES") or 60)
    if minutes > 0:
        threading.Thread(target=alert_loop, args=(minutes * 60,), daemon=True).start()
    yield


app = FastAPI(title="MegaMoney", lifespan=lifespan)
# One chat turn at a time per user, so two quick sends cannot interleave.
chat_locks: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)
# Set when a user presses Stop: the answer in progress ends at its next step and is not saved.
chat_stops: defaultdict[str, threading.Event] = defaultdict(threading.Event)


class Stopped(Exception):
    """The user stopped the answer."""


class Credentials(BaseModel):
    username: str
    password: str


class PublicToken(BaseModel):
    public_token: str


class Turn(BaseModel):
    index: int       # position of the question in the chat
    question: str    # its text, to check the index still points at it


class Message(BaseModel):
    message: str
    model: str = ""


class ModelChoice(BaseModel):
    model: str = ""


class ReportPicks(BaseModel):
    ids: list[str] = []


# ---- Login -----------------------------------------------------------------

def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def hash_password(password: str, salt: str) -> str:
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2 ** 14, r=8, p=1).hex()


def start_session(response: Response, username: str) -> dict:
    token = secrets.token_urlsafe(32)
    with store.edit() as db:
        db["sessions"][token] = username
    response.set_cookie("session", token, httponly=True, samesite="lax", max_age=30 * 86400)
    return {"username": username}


def current_user(session: str | None = Cookie(default=None)) -> str:
    username = store.read()["sessions"].get(session or "")
    if not username:
        raise HTTPException(401, "Log in first.")
    return username


@app.post("/api/register")
def register(body: Credentials, response: Response) -> dict:
    username = body.username.strip().lower()
    if not re.fullmatch(r"[a-z0-9_.-]{3,30}", username):
        raise HTTPException(400, "Username: 3 to 30 letters, digits, or . _ -")
    if len(body.password) < 6:
        raise HTTPException(400, "Password: at least 6 characters.")
    salt = secrets.token_hex(16)
    with store.edit() as db:
        if username in db["users"]:
            raise HTTPException(409, "That username is taken.")
        db["users"][username] = {
            "id": uuid.uuid4().hex, "salt": salt,
            "password_hash": hash_password(body.password, salt),
            "bank": None, "accounts": [], "transactions": {}, "chat": []}
    return start_session(response, username)


@app.post("/api/login")
def login(body: Credentials, response: Response) -> dict:
    username = body.username.strip().lower()
    if not username and not body.password:   # an empty login opens the demo account
        return start_session(response, demo.enter())
    user = store.read()["users"].get(username)
    if not user or not secrets.compare_digest(
            hash_password(body.password, user["salt"]), user["password_hash"]):
        raise HTTPException(401, "Wrong username or password.")
    return start_session(response, username)


@app.post("/api/logout")
def logout(response: Response, session: str | None = Cookie(default=None)) -> dict:
    with store.edit() as db:
        db["sessions"].pop(session or "", None)
    demo.chats.pop(session or "", None)
    response.delete_cookie("session")
    return {}


@app.get("/api/me")
def me(username: str = Depends(current_user), session: str | None = Cookie(default=None)) -> dict:
    user = store.read()["users"][username]
    bank = user["bank"] and {
        "institution": user["bank"]["institution"], "linked_at": user["bank"]["linked_at"],
        "accounts": ledger.list_accounts(user)["accounts"], **ledger.coverage(user)}
    return {"username": username, "bank": bank, "plaid_env": plaid.env(),
            "plaid_ready": plaid.configured(), "models": agent.models(),
            # The opening report is shown once, right after a bank is connected;
            # in the shared demo account, once for each login.
            "report_seen": demo.seen(user, session) if username == demo.NAME else bool(user.get("report"))}


# ---- Bank binding ------------------------------------------------------------
# The access token stays in the database: it is never sent to the browser or
# to the model.

def save_sync(username: str, changes: dict) -> None:
    access_token = store.read()["users"][username]["bank"]["access_token"]
    bank = plaid.accounts(access_token)
    with store.edit() as db:
        user = db["users"][username]
        for t in changes["added"] + changes["modified"]:
            user["transactions"][t["transaction_id"]] = ledger.trim(t)
        for t in changes["removed"]:
            user["transactions"].pop(t["transaction_id"], None)
        user["accounts"] = [ledger.trim_account(a) for a in bank["accounts"]]
        user["bank"]["cursor"] = changes["cursor"]
        user["bank"]["status"] = changes["status"]
        user["bank"]["institution"] = bank["institution"] or "Your bank"
        user["bank"]["synced_at"] = now()


@app.post("/api/plaid/link_token")
def link_token(username: str = Depends(current_user)) -> dict:
    try:
        return {"link_token": plaid.link_token(store.read()["users"][username]["id"])}
    except plaid.PlaidError as error:
        raise HTTPException(502, str(error))


@app.post("/api/plaid/exchange")
def exchange(body: PublicToken, username: str = Depends(current_user)) -> dict:
    """Called once Plaid Link succeeds: store the binding and pull history."""
    if store.read()["users"][username]["bank"]:
        raise HTTPException(409, "A bank is already connected.")
    try:
        item = plaid.exchange(body.public_token)
        with store.edit() as db:
            db["users"][username]["bank"] = {
                **item, "institution": "Your bank", "cursor": None,
                "linked_at": now()}
        save_sync(username, plaid.first_sync(item["access_token"]))
    except plaid.PlaidError as error:
        raise HTTPException(502, str(error))
    return me(username)


@app.post("/api/plaid/sync")
def sync(username: str = Depends(current_user), session: str | None = Cookie(default=None)) -> dict:
    bank = store.read()["users"][username]["bank"]
    if not bank:
        raise HTTPException(409, "Connect a bank first.")
    if username == demo.NAME:   # sample data: nothing new to fetch
        return me(username, session)
    try:
        save_sync(username, plaid.sync(bank["access_token"], bank["cursor"]))
    except plaid.PlaidError as error:
        raise HTTPException(502, str(error))
    # New transactions may hold something to tell the user about; email it
    # without making the page wait for the mail server.
    threading.Thread(target=send_alerts, args=(username,), daemon=True).start()
    return me(username)


@app.post("/api/plaid/disconnect")
def disconnect(username: str = Depends(current_user)) -> dict:
    """Give up bank access and delete everything read from it."""
    if username == demo.NAME:
        raise HTTPException(403, "The demo account's sample bank stays connected.")
    bank = store.read()["users"][username]["bank"]
    if bank:
        try:
            plaid.remove(bank["access_token"])
        except plaid.PlaidError:
            pass   # e.g. the user already revoked access at the bank
    with store.edit() as db:
        db["users"][username].update(bank=None, accounts=[], transactions={}, chat=[], report=None)
    return me(username)


# ---- Chat ------------------------------------------------------------------

def conversation(user: dict, username: str, session: str | None) -> list[dict]:
    """A user's chat so far: saved with the account, except in the shared demo
    account, where each login session has its own and none is saved."""
    return demo.chat(session) if username == demo.NAME else user["chat"]


@app.get("/api/chat")
def history(username: str = Depends(current_user), session: str | None = Cookie(default=None)) -> list[dict]:
    return conversation(store.read()["users"][username], username, session)


@app.post("/api/chat/clear")
def clear_chat(username: str = Depends(current_user), session: str | None = Cookie(default=None)) -> dict:
    """Delete the conversation, and with it the activity log. Bank data stays."""
    with chat_locks[username], store.edit() as db:
        conversation(db["users"][username], username, session).clear()
    return {}


@app.post("/api/chat/delete")
def delete_turn(body: Turn, username: str = Depends(current_user),
                session: str | None = Cookie(default=None)) -> list[dict]:
    """Delete one question and its answer. Returns the chat that is left."""
    with chat_locks[username], store.edit() as db:
        chat = conversation(db["users"][username], username, session)
        i = body.index
        if not (0 <= i < len(chat) - 1 and chat[i]["role"] == "user"
                and chat[i]["content"] == body.question and chat[i + 1]["role"] == "assistant"):
            raise HTTPException(409, "That message has changed. Reload the page and try again.")
        del chat[i:i + 2]
        return chat


@app.post("/api/chat/rewind")
def rewind(body: Turn, username: str = Depends(current_user),
           session: str | None = Cookie(default=None)) -> list[dict]:
    """Go back to before a question: it and everything after it are deleted.
    Returns the chat that is left. Memories, budgets and goals saved since
    then stay: they are the user's, not the conversation's."""
    with chat_locks[username], store.edit() as db:
        chat = conversation(db["users"][username], username, session)
        i = body.index
        if not (0 <= i < len(chat) and chat[i]["role"] == "user" and chat[i]["content"] == body.question):
            raise HTTPException(409, "That message has changed. Reload the page and try again.")
        del chat[i:]
        return chat


@app.post("/api/chat/stop")
def stop_chat(username: str = Depends(current_user)) -> dict:
    """Stop the answer in progress. It ends at its next step and nothing of it is saved."""
    chat_stops[username].set()
    return {}


def checked_message(body: Message) -> tuple[str, str]:
    """The question and model id, or the HTTP error that says what is wrong."""
    message = body.message.strip()
    if not message:
        raise HTTPException(400, "Type a question.")
    if len(message) > guardrails.MAX_MESSAGE:
        raise HTTPException(400, f"Keep questions under {guardrails.MAX_MESSAGE:,} characters "
                                 f"(this one has {len(message):,}).")
    models = [m["id"] for m in agent.models()]
    if not models:
        raise HTTPException(503, "No model API key is set in .env (see README.md).")
    model = body.model or models[0]
    if model not in models:
        raise HTTPException(400, "That model is not available.")
    return message, model


def answer(username: str, message: str, model: str, on_event=None, session: str | None = None) -> dict:
    """Run one chat turn and save it. Raises HTTPException for the user to see.
    A turn the user stops (chat_stops) ends at its next step and is not saved."""
    stop = chat_stops[username]

    def report(event: dict) -> None:
        if stop.is_set():
            raise Stopped()
        if on_event:
            on_event(event)
    # Card numbers and SSNs never reach the model or the database.
    message, removed = guardrails.redact(message)
    removal = [{"tool": "check", "args": {}, "ok": False,
                "summary": f"Removed {' and '.join(removed)} from your message"}] if removed else []
    if removal and on_event:
        on_event({"type": "check", **removal[0]})
    with chat_locks[username]:
        stop.clear()   # a Stop pressed before this turn began was for an earlier one
        user = store.read()["users"][username]
        if not user["bank"]:
            raise HTTPException(409, "Connect a bank first.")
        if user["bank"].get("status") != plaid.HISTORY_COMPLETE:
            # Only the first 30 days had arrived at the last sync: get the rest.
            try:
                save_sync(username, plaid.sync(user["bank"]["access_token"], user["bank"]["cursor"]))
                user = store.read()["users"][username]
            except plaid.PlaidError:
                pass   # answer from what is on file; the prompt says it is partial
        user["chat"] = conversation(user, username, session)   # what the model reads as the chat so far
        try:
            result = agent.respond(user, message, model, report)
            if stop.is_set():   # pressed while the last model call was out
                raise Stopped()
        except Stopped:
            raise HTTPException(409, "Stopped.")
        except Exception as error:   # model unreachable, rate limit, missing key
            raise HTTPException(502, f"The model call failed: {error}")
        result["checks"] = removal + result.get("checks", [])
        with store.edit() as db:
            saved = db["users"][username]
            conversation(saved, username, session).extend([
                {"role": "user", "content": message, "at": now()},
                {"role": "assistant", "content": result["reply"], "tools": result["tools"],
                 "model": result["model"], "memories": result.get("memories", []),
                 "checks": result["checks"], "charts": result.get("charts", []), "at": now()}])
            saved["memory"] = user.get("memory", [])   # what remember and forget changed
            if "plans" in user:
                saved["plans"] = user["plans"]          # what set_budget and set_goal changed
    return result


@app.post("/api/chat")
def chat(body: Message, username: str = Depends(current_user), session: str | None = Cookie(default=None)) -> dict:
    return answer(username, *checked_message(body), session=session)


@app.post("/api/chat/stream")
def chat_stream(body: Message, username: str = Depends(current_user),
                session: str | None = Cookie(default=None)) -> StreamingResponse:
    """The same turn as /api/chat, sent as it happens: one JSON object per
    line, a {"type": "tool"} for each lookup, then {"type": "done"} with the
    reply, or {"type": "error"}."""
    message, model = checked_message(body)
    if not store.read()["users"][username]["bank"]:
        raise HTTPException(409, "Connect a bank first.")
    events: queue.Queue = queue.Queue()

    def work():
        try:
            events.put({"type": "done", **answer(username, message, model, events.put, session)})
        except HTTPException as error:
            events.put({"type": "error", "detail": error.detail})
        except Exception as error:   # never leave the page waiting
            events.put({"type": "error", "detail": f"Something went wrong: {error}"})
        finally:
            events.put(None)

    threading.Thread(target=work, daemon=True).start()
    lines = (json.dumps(event) + "\n" for event in iter(events.get, None))
    return StreamingResponse(lines, media_type="application/x-ndjson")


class AboutAnswers(BaseModel):
    answers: dict[str, dict | None]   # by question id; None clears one


class MemoryId(BaseModel):
    id: str


class MemoryNote(BaseModel):
    text: str
    kind: str = "note"              # note or profile: corrections come from the chat
    covers_habit: str = ""
    covers_merchant: str = ""
    covers_per_week: float | None = None
    covers_monthly_amount: float | None = None


class MemoryEdit(BaseModel):
    id: str
    text: str | None = None
    paused: bool | None = None
    covers_habit: str = ""
    covers_merchant: str = ""
    covers_per_week: float | None = None
    covers_monthly_amount: float | None = None
    remove_cover: bool = False


@app.post("/api/memory/add")
def add_memory(body: MemoryNote, username: str = Depends(current_user)) -> dict:
    """Save a note or profile fact typed on the page: the same checks as the agent's remember."""
    if body.kind not in ("note", "profile"):
        raise HTTPException(400, "Only notes and profile facts can be added here.")
    problem = guardrails.check_memory_text(body.text)
    if problem:
        raise HTTPException(400, problem)
    with chat_locks[username], store.edit() as db:
        result = memory.remember(db["users"][username], body.kind, body.text,
                                 **body.model_dump(include={"covers_habit", "covers_merchant",
                                                            "covers_per_week", "covers_monthly_amount"}))
        if "error" in result:
            raise HTTPException(400, result["error"])
    return dashboard(username)


@app.post("/api/about")
def save_about(body: AboutAnswers, username: str = Depends(current_user)) -> dict:
    """Save what the user answered about themselves, as profile facts."""
    for answer in body.answers.values():
        for typed in ("text", "other"):
            problem = guardrails.check_memory_text(str((answer or {}).get(typed) or ""))
            if problem:
                raise HTTPException(400, problem)
    with chat_locks[username], store.edit() as db:
        result = about.save(db["users"][username], body.answers)
        if "error" in result:
            raise HTTPException(400, result["error"])   # leaves edit() without saving anything
    return dashboard(username)


@app.post("/api/memory/update")
def update_memory(body: MemoryEdit, username: str = Depends(current_user)) -> dict:
    """Edit, pause or resume a memory from the Settings page."""
    if body.covers_habit and body.covers_habit not in planning.HABITS:
        raise HTTPException(400, "Pick one of the listed habits.")
    if body.text is not None:
        problem = guardrails.check_memory_text(body.text)
        if problem:
            raise HTTPException(400, problem)
    with chat_locks[username], store.edit() as db:
        result = memory.update(db["users"][username], **body.model_dump())
        if "error" in result:
            raise HTTPException(400, result["error"])
    return dashboard(username)


@app.post("/api/memory/delete")
def delete_memory(body: MemoryId, username: str = Depends(current_user)) -> dict:
    with chat_locks[username], store.edit() as db:
        user = db["users"][username]
        result = memory.forget(user, body.id)
        if "error" in result:
            raise HTTPException(404, "That memory is already gone.")
    return dashboard(username)


class PlanId(BaseModel):
    kind: str   # budget or goal
    id: str


@app.post("/api/plans/delete")
def delete_plan(body: PlanId, username: str = Depends(current_user)) -> dict:
    with chat_locks[username], store.edit() as db:
        result = planning.remove_plan(db["users"][username], body.kind, body.id)
        if "error" in result:
            raise HTTPException(404, "That plan is already gone.")
    return dashboard(username)


@app.get("/api/dashboard")
def dashboard(username: str = Depends(current_user)) -> dict:
    """What the side panel shows: the data on file and what the tools find in
    it, computed in code without the model, with the user's corrections."""
    saved = store.read()["users"][username]
    if not saved["bank"]:
        raise HTTPException(409, "Connect a bank first.")
    user = memory.view(saved)
    months = ledger.spending_summary(user, group_by="month")["groups"]
    recurring = ledger.recurring_charges(user)
    leaks = ledger.find_leaks(user)
    return {
        "bank": {"institution": user["bank"]["institution"], "linked_at": user["bank"]["linked_at"],
                 "synced_at": user["bank"].get("synced_at"),
                 "complete": user["bank"].get("status") == plaid.HISTORY_COMPLETE,
                 **ledger.coverage(user)},
        "accounts": ledger.list_accounts(user)["accounts"],
        "months": [{"month": g["group"], "total": g["total"]} for g in months[-6:]],
        "recurring": {"monthly_total": recurring["monthly_total_active"],
                      "items": [{k: r[k] for k in ("merchant", "amount", "cadence", "monthly_cost",
                                                   "next_expected", "price_change")}
                                for r in recurring["recurring"] if r["still_active"]]},
        "leads": {"fees": leaks["bank_fees"]["count"], "fees_total": leaks["bank_fees"]["total"],
                  "duplicates": leaks["possible_duplicate_charges"]["count"],
                  "duplicates_total": leaks["possible_duplicate_charges"]["total"],
                  "price_rises": len(leaks["recurring_price_increases"])},
        "memory": memory.public(saved),
        "about": about.form(saved),
        "habits": list(planning.HABITS),
        **plan_panel(user),
    }


def plan_panel(user: dict) -> dict:
    """The planning cards: budgets, goals, the next two weeks, the last week,
    and money in and out. Computed in code, like the rest of the panel."""
    bills = planning.upcoming_bills(user, 14)
    week = planning.digest(user, 7)
    plans = user.get("plans") or {}
    return {
        "budgets": [dict(line, id=b["id"]) for b, line in
                    zip(plans.get("budgets", []), planning.budget_status(user).get("budgets", []))],
        "goals": [dict(line, id=g["id"]) for g, line in
                  zip(plans.get("goals", []), planning.goal_status(user)["goals"])],
        "upcoming": {"bills": bills["bills"][:8], "more": max(0, len(bills["bills"]) - 8),
                     "total": bills["total"], "to": bills["to"], "next_money_in": bills["next_money_in"],
                     "warnings": [c["warning"] for c in bills["cash_check"] if c.get("warning")]},
        "week": {"spent": week["spent"], "typical": week["typical_for_this_many_days"],
                 "new": len({t["merchant"] for t in week["new_merchants"]}),
                 "duplicates": len(week["possible_duplicate_charges"]), "fees": len(week["bank_fees"]),
                 "price_rises": len(week["price_increases"]), "budgets": len(week["budgets_to_watch"])},
        "flags": [{k: f[k] for k in ("flag", "severity", "yearly_cost", "monthly_cost")}
                  for f in planning.spending_habits(user)["flags"][:6]],
        "spent": planning.everyday_spending(user),
        "categories": planning.chart(user, "spending_by_category",
                                     (planning._today() - timedelta(days=29)).isoformat()).get("chart"),
        "cash_flow": planning.chart(user, "cash_flow", planning._add_months(
            planning._today(), -5).isoformat()[:7] + "-01").get("chart"),
    }


# ---- Email alerts ------------------------------------------------------------
# What is worth an email is decided in src/alerts.py, from computed figures only.

alert_lock = threading.Lock()   # one alert round at a time, so nothing is mailed twice


class AlertSettings(BaseModel):
    on: bool | None = None
    kinds: dict[str, bool] | None = None
    large_charge: float | None = None
    money_in: float | None = None
    low_balance: float | None = None


def app_url() -> str:
    return os.getenv("APP_URL") or "http://localhost:8000"


def send_alerts(username: str) -> dict:
    """Email this user whatever alerts are due and record them. Returns what was sent."""
    with alert_lock:
        saved = store.read()["users"].get(username)
        if not saved or not saved.get("bank"):
            return {"sent": [], "error": ""}
        due = alerts.due(memory.view(saved))
        if not due:
            return {"sent": [], "error": ""}
        subject, text = alerts.compose(due, app_url())
        error = ""
        try:
            mailer.send(alerts.settings(saved)["email"], subject, text)
        except mailer.MailError as problem:
            error = str(problem)
        with store.edit() as db:
            alerts.record(db["users"][username], due, subject, now(), error)
        return {"sent": due, "error": error}


def alert_round() -> None:
    """Sync every bank with alerts on, then send what is due."""
    for username, user in store.read()["users"].items():
        if not (alerts.settings(user)["on"] and user.get("bank")):
            continue
        bank = user["bank"]
        if bank.get("access_token") and plaid.configured():
            try:
                save_sync(username, plaid.sync(bank["access_token"], bank["cursor"]))
            except Exception:
                pass   # bank unreachable: check what is already on file
        try:
            send_alerts(username)
        except Exception:
            pass       # one user's problem must not stop the others


def alert_loop(every_seconds: float) -> None:
    while True:
        time.sleep(every_seconds)
        try:
            alert_round()
        except Exception:
            pass


@app.get("/api/alerts")
def get_alerts(username: str = Depends(current_user)) -> dict:
    return {**alerts.public(store.read()["users"][username]), "mail_ready": mailer.configured(),
            "every_minutes": float(os.getenv("ALERT_EVERY_MINUTES") or 60)}


@app.post("/api/alerts")
def save_alerts(body: AlertSettings, username: str = Depends(current_user)) -> dict:
    with store.edit() as db:
        result = alerts.update(db["users"][username], body.model_dump(exclude_none=True),
                               planning._today())
        if "error" in result:
            raise HTTPException(400, result["error"])
    return get_alerts(username)


class AlertEmail(BaseModel):
    email: str


class AlertCode(BaseModel):
    code: str


@app.post("/api/alerts/email/send")
def send_code(body: AlertEmail, username: str = Depends(current_user)) -> dict:
    """Email a 6-digit code to a new address. Alerts keep going to the old
    address, if there is one, until the new one is verified."""
    with store.edit() as db:
        result = alerts.start_verify(db["users"][username], body.email, datetime.now(timezone.utc))
        if "error" in result:
            raise HTTPException(400, result["error"])
    try:
        mailer.send(result["email"], *alerts.code_email(result["code"]))
    except mailer.MailError as error:
        with store.edit() as db:
            alerts.cancel_verify(db["users"][username])
        raise HTTPException(502, str(error))
    return get_alerts(username)


@app.post("/api/alerts/email/verify")
def verify_code(body: AlertCode, username: str = Depends(current_user)) -> dict:
    with store.edit() as db:
        result = alerts.verify(db["users"][username], body.code, datetime.now(timezone.utc))
    if "error" in result:
        raise HTTPException(400, result["error"])
    return get_alerts(username)


@app.post("/api/alerts/email/cancel")
def cancel_code(username: str = Depends(current_user)) -> dict:
    with store.edit() as db:
        alerts.cancel_verify(db["users"][username])
    return get_alerts(username)


@app.post("/api/alerts/email/remove")
def remove_alert_email(username: str = Depends(current_user)) -> dict:
    with store.edit() as db:
        alerts.remove_email(db["users"][username])
    return get_alerts(username)


@app.post("/api/alerts/check")
def check_alerts(username: str = Depends(current_user)) -> dict:
    """Look for alerts now instead of waiting for the next round."""
    if not store.read()["users"][username]["bank"]:
        raise HTTPException(409, "Connect a bank first.")
    if not alerts.settings(store.read()["users"][username])["on"]:
        raise HTTPException(409, "Turn alerts on first.")
    result = send_alerts(username)
    return {**get_alerts(username), "found": len(result["sent"]), "error": result["error"]}


# ---- The opening report ------------------------------------------------------

@app.get("/api/report")
def opening_report(username: str = Depends(current_user)) -> dict:
    """The stepper shown once after a bank is connected: findings and suggested
    plans, every figure computed in src/report.py without a model."""
    saved = store.read()["users"][username]
    if not saved["bank"]:
        raise HTTPException(409, "Connect a bank first.")
    return {**report.report(memory.view(saved)),
            "about": about.form(saved),
            "institution": saved["bank"]["institution"],
            "complete": saved["bank"].get("status") == plaid.HISTORY_COMPLETE}


@app.post("/api/report/recommend")
def recommend_plans(body: ModelChoice, username: str = Depends(current_user)) -> dict:
    """The one model call in the report: it reorders the suggestions and may
    write a line for each. The page shows the computed order until this
    answers, and keeps it if this fails."""
    saved = store.read()["users"][username]
    if not saved["bank"]:
        raise HTTPException(409, "Connect a bank first.")
    user = memory.view(saved)
    available = [m["id"] for m in agent.models()]
    model = body.model if body.model in available else (available[0] if available else "")
    return report.rank(report.suggestions(user), report.findings(user), model)


@app.post("/api/report/accept")
def accept_plans(body: ReportPicks, username: str = Depends(current_user),
                 session: str | None = Cookie(default=None)) -> dict:
    """Save the plans the user picked and close the report. An empty list is
    how the page says the report was skipped: it is still marked as seen."""
    saved = store.read()["users"][username]
    if not saved["bank"]:
        raise HTTPException(409, "Connect a bank first.")
    offered = {s["id"]: s for s in report.suggestions(memory.view(saved))}
    unknown = [i for i in body.ids if i not in offered]
    if unknown:
        raise HTTPException(400, "That suggestion is no longer on offer. Reload the page.")
    picked = [offered[i] for i in body.ids]
    with chat_locks[username], store.edit() as db:
        user = db["users"][username]
        for s in picked:
            if s["kind"] == "budget":
                planning.set_budget(user, s["name"], s["limit"], s["category"], s["terms"])
            elif s["kind"] == "goal":
                planning.set_goal(user, s["name"], s["target"], s["deadline"])
        user["report"] = {"seen_at": now(), "accepted": list(body.ids)}
        if username == demo.NAME:
            demo.see(user, session)
    return {**dashboard(username), "question": report.chosen_question(picked)}


FRESH = {"Cache-Control": "no-cache"}


@app.get("/")
def index() -> FileResponse:
    return FileResponse(ROOT / "static" / "index.html", headers=FRESH)


# The stylesheet and the report's own script, which the page loads by URL.
class FreshFiles(StaticFiles):
    """Static files the browser checks again on each load (it still gets a quick
    "not changed" when they are the same), so a new build is never hidden by an
    old copy the browser kept."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers.update(FRESH)
        return response


app.mount("/static", FreshFiles(directory=ROOT / "static"), name="static")
