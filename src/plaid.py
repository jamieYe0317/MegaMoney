"""Plaid REST calls. Only read endpoints of the Transactions product are used.

    api: https://plaid.com/docs/api/
"""

import os
import time

import httpx

NOT_READY = (None, "NOT_READY", "TRANSACTIONS_UPDATE_STATUS_UNKNOWN")
# Plaid sends the newest 30 days first and the rest of the history later.
HISTORY_COMPLETE = "HISTORICAL_UPDATE_COMPLETE"


class PlaidError(Exception):
    pass


def env() -> str:
    return os.getenv("PLAID_ENV", "sandbox")


def secret() -> str:
    """Plaid issues one secret per environment; PLAID_ENV picks which to use."""
    return os.getenv(f"PLAID_{env().upper()}_SECRET", "")


def configured() -> bool:
    return bool(os.getenv("PLAID_CLIENT_ID") and secret())


def call(path: str, **body) -> dict:
    if not configured():
        raise PlaidError(f"Set PLAID_CLIENT_ID and PLAID_{env().upper()}_SECRET in .env (see README.md).")
    body = {"client_id": os.environ["PLAID_CLIENT_ID"], "secret": secret(), **body}
    response = httpx.post(f"https://{env()}.plaid.com{path}", json=body, timeout=30)
    data = response.json()
    if response.status_code != 200:
        raise PlaidError(data.get("error_message") or response.text)
    return data


def link_token(user_id: str) -> str:
    """Token the browser needs to open Plaid Link for this user."""
    return call("/link/token/create", client_name="MegaMoney", language="en",
                country_codes=["US"], user={"client_user_id": user_id},
                products=["transactions"],
                transactions={"days_requested": 365})["link_token"]


def exchange(public_token: str) -> dict:
    """Trade Link's one-time public token for the lasting access token."""
    data = call("/item/public_token/exchange", public_token=public_token)
    return {"access_token": data["access_token"], "item_id": data["item_id"]}


def accounts(access_token: str) -> dict:
    """Accounts with cached balances, plus the institution name."""
    data = call("/accounts/get", access_token=access_token)
    return {"accounts": data["accounts"],
            "institution": (data.get("item") or {}).get("institution_name")}


def sync(access_token: str, cursor: str | None) -> dict:
    """Every transaction change since `cursor` (all history when it is None)."""
    added, modified, removed = [], [], []
    while True:
        body = {"access_token": access_token, "count": 500}
        if cursor:
            body["cursor"] = cursor
        data = call("/transactions/sync", **body)
        added += data["added"]
        modified += data["modified"]
        removed += data["removed"]
        cursor = data["next_cursor"]
        if not data["has_more"]:
            return {"added": added, "modified": modified, "removed": removed,
                    "cursor": cursor, "status": data.get("transactions_update_status")}


def first_sync(access_token: str, tries: int = 15, wait: float = 2.0) -> dict:
    """Right after linking, Plaid is still pulling history and sync returns
    nothing, so poll until the first batch is there."""
    for attempt in range(tries):
        result = sync(access_token, None)
        if result["added"] or result["status"] not in NOT_READY:
            break
        if attempt < tries - 1:
            time.sleep(wait)
    return result


def remove(access_token: str) -> None:
    """End our access to the bank; the access token stops working."""
    call("/item/remove", access_token=access_token)


def sandbox_add_transaction(access_token: str, description: str, amount: float, day: str) -> None:
    """Sandbox only: post a made-up purchase to a test bank, as if the user had
    just bought something. It arrives through the next sync like a real one.
    Positive amounts are money out, as everywhere else in Plaid.

        api: https://plaid.com/docs/api/sandbox/#sandboxtransactionscreate
    """
    if env() != "sandbox":
        raise PlaidError("Made-up transactions can only be added in the Plaid sandbox.")
    call("/sandbox/transactions/create", access_token=access_token,
         transactions=[{"description": description, "amount": amount,
                        "date_transacted": day, "date_posted": day}])
