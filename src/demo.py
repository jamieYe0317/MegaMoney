"""The demo account: sample bank data that an empty login opens.

Its data is a made-up year of a college student in New York (src/demo_data.py),
built to end on the day the account is made; later logins move every date
forward so the history always ends around today, and every login starts at the
opening report. Everyone shares the account, so whether the report has been seen
is kept for each login session, not for the account: one visitor logging in does
not send another, already in the chat, back to the report. For the same reason
its conversations are never saved: each login session's is held in memory
(chats), begins empty, and is gone when the session or the server ends. No Plaid
item stands behind it, so it has nothing to sync and nothing to disconnect.

Its name cannot be registered or typed at login, since both lowercase what is
typed: no one can take the name first, and it never holds a real bank.
"""

import uuid
from datetime import date, datetime, timedelta, timezone

from src import about, demo_data, plaid, store

NAME = "Demo"

# Each login session's conversation, by session token. Never written to the database.
chats: dict[str, list[dict]] = {}


def chat(session: str | None) -> list[dict]:
    """This login session's conversation so far."""
    return chats.setdefault(session or "", [])


def enter() -> str:
    """Log in to the demo account: make it if it is missing, bring its dates up
    to today, and forget the last visitor's alert settings and answers about
    themselves: everyone shares this account. The session this login starts has
    not seen the opening report, so the visit starts with it.
    Returns the account's name."""
    today = date.today()
    with store.edit() as db:
        user = db["users"].get(NAME)
        if not user or user.get("data_version") != demo_data.VERSION:   # none yet, or made from older sample data
            user = db["users"][NAME] = {"id": uuid.uuid4().hex, "chat": [], **demo_data.build(today),
                                        "as_of": today.isoformat(), "data_version": demo_data.VERSION}
            user["bank"].update(status=plaid.HISTORY_COMPLETE,
                                linked_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
        days = (today - date.fromisoformat(user["as_of"])).days
        for t in user["transactions"].values():
            t["date"] = (date.fromisoformat(t["date"]) + timedelta(days)).isoformat()
        user["as_of"] = today.isoformat()
        user["seen_by"] = [s for s in user.get("seen_by", []) if s in db["sessions"]]   # logged-out sessions go
        for gone in set(chats) - set(db["sessions"]):
            del chats[gone]
        user["chat"] = []   # the saved one stays empty: see chats
        user.pop("alerts", None)
        about.forget_all(user)
    return NAME


def seen(user: dict, session: str | None) -> bool:
    """Whether this login session has been through the opening report."""
    return session in user.get("seen_by", [])


def see(user: dict, session: str | None) -> None:
    """This login session has finished or skipped the opening report."""
    if session and not seen(user, session):
        user.setdefault("seen_by", []).append(session)
