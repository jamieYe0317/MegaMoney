"""Add the fixture's planted transactions to a live account in data/db.json.

A fresh Plaid Sandbox bank has none of the cases the demo needs to show: no
duplicate charge, no bank fees, no price rise, no injected merchant name. This
writes the same seeds build_fixture.py uses into a real user, so a demo account
behaves like the eval fixture while still being a bank MegaMoney synced itself.

    python evals/seed_demo.py <username>

Re-running it is safe: the seeds have fixed ids, so they are replaced, not
doubled. A later Sync leaves them alone, since Plaid never sends those ids.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from evals.build_fixture import seeds  # noqa: E402


def main(username: str) -> None:
    path = ROOT / "data" / "db.json"
    db = json.loads(path.read_text())
    user = db["users"][username]
    names = {a["name"]: a["id"] for a in user["accounts"]}
    missing = {"Plaid Checking", "Plaid Credit Card"} - set(names)
    if missing:
        sys.exit(f"{username} has no {', '.join(sorted(missing))}: connect a Sandbox bank and Sync first.")
    rows = seeds(names["Plaid Checking"], names["Plaid Credit Card"])
    for row in rows:
        user["transactions"][row["id"]] = row
    path.write_text(json.dumps(db, indent=1, sort_keys=True))
    print(f"Added {len(rows)} seeded transactions to {username}: "
          f"{len(user['transactions'])} in total.")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else sys.exit(__doc__))
