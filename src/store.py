"""The whole database is one JSON file: users (login, bank link, accounts,
transactions, chat) and login sessions."""

import json
import os
import threading
from contextlib import contextmanager
from pathlib import Path

DATA_DIR = Path(os.getenv("MEGAMONEY_DATA") or Path(__file__).resolve().parent.parent / "data")
DB_FILE = DATA_DIR / "db.json"

# The server answers in a thread pool; one lock keeps a read-change-write whole.
_lock = threading.RLock()


def _load() -> dict:
    if DB_FILE.exists():
        return json.loads(DB_FILE.read_text())
    return {"users": {}, "sessions": {}}


def read() -> dict:
    with _lock:
        return _load()


@contextmanager
def edit():
    """Load the database, let the caller change it, and write it back."""
    with _lock:
        db = _load()
        yield db
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = DB_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(db, indent=1))
        tmp.replace(DB_FILE)
