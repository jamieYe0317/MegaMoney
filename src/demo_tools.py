"""Demo tools: add a charge partway through a demo to show an alert firing.

Shown only when DEMO_TOOLS=1. With a sandbox bank the charge is created at
Plaid and fetched by a normal sync, the same path a real purchase takes. An
account with no Plaid link (the demo account) gets the charge stored directly,
marked as a demo charge so it can be removed again.
"""

import os
import secrets
from datetime import timedelta

from . import ledger, planning, plaid

CATEGORIES = {   # what a locally added charge is filed under
    "FOOD_AND_DRINK": ("Eating out", "FOOD_AND_DRINK_RESTAURANT"),
    "GENERAL_MERCHANDISE": ("Shopping", "GENERAL_MERCHANDISE_OTHER_GENERAL_MERCHANDISE"),
    "TRANSPORTATION": ("Transport", "TRANSPORTATION_TAXIS_AND_RIDE_SHARES"),
    "ENTERTAINMENT": ("Entertainment", "ENTERTAINMENT_OTHER_ENTERTAINMENT"),
}


def enabled() -> bool:
    return os.getenv("DEMO_TOOLS", "").strip().lower() in ("1", "true", "yes")


def via_plaid(user: dict) -> bool:
    """True when charges go through Plaid: a linked bank in the sandbox."""
    return bool(plaid.env() == "sandbox" and plaid.configured()
                and (user.get("bank") or {}).get("access_token"))


def state(user: dict) -> dict:
    return {"enabled": enabled(), "via_plaid": via_plaid(user) if user.get("bank") else False,
            "categories": [{"id": k, "name": v[0]} for k, v in CATEGORIES.items()],
            "local_charges": sum(1 for t in user.get("transactions", {}).values() if t.get("demo"))}


def check(merchant: str, amount) -> tuple[str, float] | str:
    """The cleaned merchant and amount, or what is wrong with them."""
    merchant = " ".join(str(merchant or "").split())[:60]
    if not merchant:
        return "Enter a merchant, like DoorDash."
    try:
        amount = round(float(amount), 2)
    except (TypeError, ValueError):
        return "Enter an amount."
    if not 0 < amount <= 100_000:
        return "Enter an amount between $0.01 and $100,000."
    return merchant, amount


def local_charge(user: dict, merchant: str, amount: float, category: str) -> dict:
    """Store a settled charge dated today on the user's first account."""
    name, sub = CATEGORIES.get(category, CATEGORIES["FOOD_AND_DRINK"])
    account = next((a["id"] for a in user["accounts"] if a["type"] == "credit"),
                   user["accounts"][0]["id"] if user["accounts"] else "demo")
    t = ledger.trim({"transaction_id": f"demo-charge-{secrets.token_hex(4)}", "account_id": account,
                     "date": planning._today().isoformat(), "name": merchant.upper(),
                     "merchant_name": merchant, "amount": amount, "payment_channel": "in store",
                     "personal_finance_category": {"primary": category if category in CATEGORIES
                                                   else "FOOD_AND_DRINK", "detailed": sub}})
    t["demo"] = True
    user["transactions"][t["id"]] = t
    return t


def remove_local(user: dict) -> int:
    demo = [k for k, t in user["transactions"].items() if t.get("demo")]
    for k in demo:
        del user["transactions"][k]
    return len(demo)


def start_from_yesterday(user: dict) -> int:
    """Date every budget, and the day alerts were turned on, as yesterday, so a
    charge added today counts as new spending. (Spending on the day a budget is
    set, or alerts are turned on, counts as before it.) Returns the budgets moved."""
    yesterday = (planning._today() - timedelta(days=1)).isoformat()
    budgets = (user.get("plans") or {}).get("budgets", [])
    for b in budgets:
        b["at"] = f"{yesterday}T12:00:00+00:00"
    saved = user.get("alerts") or {}
    if saved.get("since") and saved["since"] > yesterday:
        saved["since"] = yesterday
    return len(budgets)
