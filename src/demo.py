"""The demo account: sample bank data that an empty login opens.

Its data is a made-up year of a college student in New York (src/demo_data.py),
built to end on the day the account is made; later logins move every date
forward so the history always ends around today, and every login starts at the
opening report. No Plaid item stands behind it, so it has nothing to sync and
nothing to disconnect.

Its name cannot be registered or typed at login, since both lowercase what is
typed: no one can take the name first, and it never holds a real bank.
"""

import uuid
from datetime import date, datetime, timedelta, timezone

from src import about, demo_data, plaid, store

NAME = "Demo"


def enter() -> str:
    """Log in to the demo account: make it if it is missing, bring its dates up
    to today, put the opening report back so every visit starts with it, and
    forget the last visitor's alert settings and answers about themselves:
    everyone shares this account.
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
        user["report"] = None
        user.pop("alerts", None)
        about.forget_all(user)
    return NAME
