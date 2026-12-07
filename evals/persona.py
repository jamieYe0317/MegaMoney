"""A made-up customer with chaotic money habits, for the live demo.

"Jordan" is 24, earns $2,150 every other Friday, and spends like the money
never runs out:

  - Starbucks twice every workday, once most weekends
  - food delivery four nights a week
  - clothes most weeks, and a splurge the two days after each payday
  - Klarna and Afterpay plans stacked on top of each other
  - two music apps, five video apps and four fitness memberships at once
  - sports betting most Sundays
  - overdraft, ATM, late and interest fees nearly every month
  - surprise one-offs: a new iPhone, concert tickets, an emergency vet bill

Everything is dated relative to today, so "this month" and "the last 7 days"
always have activity. The same seed gives the same ledger every time.

    python evals/persona.py <username>        # load Jordan into that account
    python evals/persona.py --json out.json   # or just write the user out

The account must exist (register it in the app first). Its bank, accounts,
transactions, memory, plans and chat are replaced. Do not press Sync on it:
there is no real Plaid connection behind this data.
"""

import calendar
import json
import random
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = 7

# Plaid's top-level categories; every subcategory below starts with one.
PRIMARY = ("INCOME", "TRANSFER_IN", "TRANSFER_OUT", "LOAN_PAYMENTS", "BANK_FEES", "ENTERTAINMENT",
           "FOOD_AND_DRINK", "GENERAL_MERCHANDISE", "HOME_IMPROVEMENT", "MEDICAL", "PERSONAL_CARE",
           "GENERAL_SERVICES", "GOVERNMENT_AND_NON_PROFIT", "TRANSPORTATION", "TRAVEL", "RENT_AND_UTILITIES")

CHECKING, SAVINGS, CARD = "jordan-checking", "jordan-savings", "jordan-card"
ACCOUNTS = [
    {"id": CHECKING, "name": "Everyday Checking", "mask": "4821", "type": "depository", "subtype": "checking",
     "balance": 38.47, "available": 12.47, "currency": "USD"},
    {"id": SAVINGS, "name": "Rainy Day Savings", "mask": "9930", "type": "depository", "subtype": "savings",
     "balance": 25.00, "available": 25.00, "currency": "USD"},
    {"id": CARD, "name": "Rewards Credit Card", "mask": "7765", "type": "credit", "subtype": "credit card",
     "balance": 4712.38, "available": 287.62, "currency": "USD"},
]

# Subscriptions: (merchant, bank line, day of month, amount, category, account,
# price before a rise, months since the rise).
SUBSCRIPTIONS = [
    ("Netflix", "NETFLIX.COM", 3, 22.99, "ENTERTAINMENT_TV_AND_MOVIES", CARD, 17.99, 4),
    ("Hulu", "HULU 877-8244858", 6, 18.99, "ENTERTAINMENT_TV_AND_MOVIES", CARD, None, 0),
    ("Disney+", "DISNEYPLUS", 9, 13.99, "ENTERTAINMENT_TV_AND_MOVIES", CARD, None, 0),
    ("Max", "MAX.COM", 14, 16.99, "ENTERTAINMENT_TV_AND_MOVIES", CARD, None, 0),
    ("YouTube Premium", "GOOGLE *YOUTUBEPREMIUM", 19, 13.99, "ENTERTAINMENT_TV_AND_MOVIES", CARD, None, 0),
    ("Spotify", "SPOTIFY USA", 11, 11.99, "ENTERTAINMENT_MUSIC_AND_AUDIO", CARD, 10.99, 5),
    ("Apple Music", "APPLE.COM/BILL", 16, 10.99, "ENTERTAINMENT_MUSIC_AND_AUDIO", CARD, None, 0),
    ("Audible", "AUDIBLE*MEMBERSHIP", 21, 14.95, "ENTERTAINMENT_MUSIC_AND_AUDIO", CARD, None, 0),
    ("Equinox", "EQUINOX FITNESS", 2, 285.00, "PERSONAL_CARE_GYMS_AND_FITNESS_CENTERS", CHECKING, 260.00, 3),
    ("Planet Fitness", "PLANET FITNESS CLUB FEES", 17, 24.99, "PERSONAL_CARE_GYMS_AND_FITNESS_CENTERS", CHECKING, None, 0),
    ("ClassPass", "CLASSPASS.COM", 8, 49.00, "PERSONAL_CARE_GYMS_AND_FITNESS_CENTERS", CARD, None, 0),
    ("Peloton", "PELOTON* APP MEMBERSHIP", 24, 12.99, "PERSONAL_CARE_GYMS_AND_FITNESS_CENTERS", CARD, None, 0),
    ("ChatGPT Plus", "OPENAI *CHATGPT SUBSCR", 12, 20.00, "GENERAL_SERVICES_OTHER_GENERAL_SERVICES", CARD, None, 0),
    ("iCloud+", "APPLE.COM/BILL ICLOUD", 27, 2.99, "GENERAL_SERVICES_OTHER_GENERAL_SERVICES", CARD, None, 0),
    ("Verizon", "VERIZON WIRELESS PAYMENT", 22, 85.00, "RENT_AND_UTILITIES_TELEPHONE", CHECKING, None, 0),
]
CLOTHES = [("Zara", "ZARA USA 3421", 39, 139), ("SHEIN", "SHEIN.COM", 18, 74), ("ASOS", "ASOS.COM US", 32, 118),
           ("Urban Outfitters", "URBAN OUTFITTERS 0234", 36, 128), ("Nike", "NIKE.COM", 55, 189),
           ("Lululemon", "LULULEMON ATHLETICA", 68, 148), ("H&M", "H&M 0612", 19, 64),
           ("Aritzia", "ARITZIA SOHO", 58, 198)]
DELIVERY = [("DoorDash", "DOORDASH*{}", ["CHIPOTLE", "SWEETGREEN", "JOE'S PIZZA", "XI'AN FAMOUS", "SHAKE SHACK"]),
            ("Uber Eats", "UBER *EATS {}", ["PENDING", "HELP.UBER.COM"]),
            ("Grubhub", "GRUBHUB*{}", ["THAI VILLA", "DOS TOROS"])]
BARS = [("The Dead Rabbit", "THE DEAD RABBIT NY"), ("Lucky Jack's", "LUCKY JACKS LES"),
        ("Bar Goto", "BAR GOTO"), ("Le Bain", "LE BAIN STANDARD HTL")]
FRIENDS = ["Maya", "Chris", "Priya", "Sam", "Dev"]
# Big surprises: (days ago, merchant, bank line, amount, category).
ONE_OFFS = [
    (338, "Ticketmaster", "TICKETMASTER *TAYLOR", 684.00, "ENTERTAINMENT_SPORTING_EVENTS_AMUSEMENT_PARKS_AND_MUSEUMS"),
    (301, "JetBlue", "JETBLUE 2792145 AIRWAYS", 486.40, "TRAVEL_FLIGHTS"),
    (262, "Bellagio Las Vegas", "BELLAGIO HOTEL LV", 612.18, "TRAVEL_LODGING"),
    (261, "DraftKings", "DRAFTKINGS *SPORTSBOOK", 400.00, "ENTERTAINMENT_CASINOS_AND_GAMBLING"),
    (203, "BluePearl Pet Hospital", "BLUEPEARL VET EMERGENCY", 740.00, "MEDICAL_VETERINARY_SERVICES"),
    (149, "Sephora", "SEPHORA.COM", 312.47, "PERSONAL_CARE_HAIR_AND_BEAUTY"),
    (96, "Apple Store", "APPLE STORE R095 SOHO", 1099.00, "GENERAL_MERCHANDISE_ELECTRONICS"),
    (58, "StubHub", "STUBHUB *TICKETS", 410.75, "ENTERTAINMENT_SPORTING_EVENTS_AMUSEMENT_PARKS_AND_MUSEUMS"),
    (19, "Calm", "CALM.COM ANNUAL", 69.99, "GENERAL_SERVICES_OTHER_GENERAL_SERVICES"),   # free trial turned annual
    (6, "Dyson", "DYSON.COM", 499.99, "GENERAL_MERCHANDISE_ELECTRONICS"),
]


def build(today: date | None = None) -> dict:
    """Jordan's user record (bank, accounts, transactions) as the app stores it."""
    today = today or date.today()
    rng = random.Random(SEED)
    rows = []

    def add(day, account, merchant, line, amount, subcategory):
        primary = next(p for p in PRIMARY if subcategory == p or subcategory.startswith(p + "_"))
        rows.append({"id": f"jordan-{len(rows) + 1:05d}", "account_id": account, "date": day.isoformat(),
                     "merchant": merchant, "description": line, "amount": round(amount, 2), "currency": "USD",
                     "category": primary, "subcategory": subcategory,
                     "pending": day >= today - timedelta(days=1)})

    start, end = today - timedelta(days=365), today - timedelta(days=1)
    first_friday = start + timedelta(days=(4 - start.weekday()) % 7)
    paydays = {first_friday + timedelta(days=14 * k) for k in range(30)}
    plans = []   # buy-now-pay-later plans: [merchant, amount, payments left, next date]
    day = start
    while day <= end:
        wd, ago = day.weekday(), (today - day).days
        months_ago = (today.year - day.year) * 12 + today.month - day.month

        # Money in and fixed bills
        if day in paydays:
            add(day, CHECKING, "Brightline Media Payroll", "BRIGHTLINE MEDIA DIRECT DEP", -2150.00, "INCOME_WAGES")
        if day.day == 1:
            add(day, CHECKING, "Greenpoint Lofts", "GREENPOINT LOFTS RENT", 1650.00, "RENT_AND_UTILITIES_RENT")
        if day.day == 25:
            add(day, CHECKING, "Con Edison", "CON ED OF NY", rng.uniform(68, 131), "RENT_AND_UTILITIES_GAS_AND_ELECTRICITY")
            # Only ever the minimum on the card, then interest on the rest.
            add(day, CHECKING, "Rewards Card Payment", "ONLINE PMT RWDS CARD 7765", 150.00,
                "LOAN_PAYMENTS_CREDIT_CARD_PAYMENT")
        if day.day == 28:
            add(day, CARD, "Interest Charge", "INTEREST CHARGE ON PURCHASES", rng.uniform(79, 97), "BANK_FEES_INTEREST_CHARGE")
        for merchant, line, dom, amount, cat, acct, before, since in SUBSCRIPTIONS:
            if day.day == min(dom, calendar.monthrange(day.year, day.month)[1]):
                add(day, acct, merchant, line, before if before and months_ago >= since else amount, cat)

        # Starbucks: twice every workday, once on most weekends
        cups = 2 if wd < 5 else (1 if rng.random() < 0.65 else 0)
        for i in range(cups):
            price = rng.choice([6.45, 6.95, 7.15]) if i == 0 else rng.choice([5.25, 5.45, 6.75])
            add(day, CARD, "Starbucks", f"STARBUCKS STORE {rng.choice(['08812', '11934', '24410'])}", price,
                "FOOD_AND_DRINK_COFFEE")

        # Food delivery about four nights a week
        if rng.random() < 0.6:
            merchant, pattern, spots = rng.choice(DELIVERY)
            add(day, CARD, merchant, pattern.format(rng.choice(spots)), rng.uniform(24, 58), "FOOD_AND_DRINK_RESTAURANT")

        # Rides, more on weekends
        for _ in range(rng.random() < 0.3 and 1 + (wd >= 4 and rng.random() < 0.5)):
            add(day, CARD, "Uber", "UBER *TRIP", rng.uniform(13, 48) * (1.6 if rng.random() < 0.1 else 1),
                "TRANSPORTATION_TAXIS_AND_RIDE_SHARES")

        # Clothes most weeks, and a splurge the two days after payday
        splurge = any(day - p in (timedelta(0), timedelta(1), timedelta(2)) for p in paydays)
        for _ in range((rng.random() < 0.2) + (rng.choice([1, 1, 2]) if splurge else 0)):
            merchant, line, low, high = rng.choice(CLOTHES)
            amount = rng.uniform(low, high) * (1.35 if splurge else 1)
            add(day, CARD, merchant, line, amount, "GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES")
            if rng.random() < 0.12:   # sent some of it back
                add(day + timedelta(days=rng.randint(6, 12)), CARD, merchant, f"{line} RETURN",
                    -round(amount * rng.uniform(0.4, 1.0), 2), "GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES")

        # A new buy-now-pay-later plan every couple of weeks
        if wd == 2 and rng.random() < 0.22:
            merchant = rng.choice(["Klarna", "Afterpay", "Affirm"])
            plans.append([merchant, round(rng.uniform(38, 96), 2), 4, day])
        for plan in plans:
            if plan[2] and plan[3] == day:
                add(day, CHECKING, plan[0], f"{plan[0].upper()} INSTALLMENT", plan[1], "LOAN_PAYMENTS_OTHER_PAYMENT")
                plan[2] -= 1
                plan[3] = day + timedelta(days=14)

        # Friday and Saturday nights out, paid back and forth on Venmo
        if wd in (4, 5) and rng.random() < 0.55:
            merchant, line = rng.choice(BARS)
            add(day, CARD, merchant, line, rng.uniform(45, 142), "FOOD_AND_DRINK_BEER_WINE_AND_LIQUOR")
        if wd in (5, 6) and rng.random() < 0.6:
            friend = rng.choice(FRIENDS)
            add(day, CHECKING, "Venmo", f"VENMO PAYMENT TO {friend.upper()}", rng.choice([20, 35, 40, 60, 85]),
                "TRANSFER_OUT_TRANSFER_OUT_FROM_APPS")

        # Sports betting most Sundays, with the odd small win
        if wd == 6 and rng.random() < 0.75:
            add(day, CARD, "DraftKings", "DRAFTKINGS *SPORTSBOOK", rng.choice([25, 50, 50, 75, 100]),
                "ENTERTAINMENT_CASINOS_AND_GAMBLING")
            if rng.random() < 0.18:
                add(day + timedelta(days=1), CHECKING, "DraftKings", "DRAFTKINGS WITHDRAWAL",
                    -rng.choice([40, 90, 160]), "ENTERTAINMENT_CASINOS_AND_GAMBLING")

        # Cash from other banks' ATMs, with fees on both sides
        if rng.random() < 0.05:
            add(day, CHECKING, "ATM Withdrawal", "NON-NETWORK ATM WITHDRAWAL", rng.choice([60, 100, 200]),
                "TRANSFER_OUT_WITHDRAWAL")
            add(day, CHECKING, "ATM Fee", "NON-NETWORK ATM FEE", 3.50, "BANK_FEES_ATM_FEES")
            add(day, CHECKING, "ATM Operator Fee", "ATM OPERATOR SURCHARGE", 3.00, "BANK_FEES_ATM_FEES")

        # Checking runs dry the week before payday: overdrafts
        if any(p - day == timedelta(days=3) for p in paydays) and rng.random() < 0.55:
            add(day, CHECKING, "Overdraft Fee", "OVERDRAFT ITEM FEE", 35.00, "BANK_FEES_OVERDRAFT_FEES")
        if day.day == 5 and rng.random() < 0.7:
            add(day, CHECKING, "Monthly Service Fee", "MONTHLY MAINTENANCE FEE", 15.00, "BANK_FEES_OTHER_BANK_FEES")
        if day.day == 26 and ago in range(40, 140):   # paid the card late twice
            add(day, CARD, "Late Payment Fee", "LATE FEE - PAYMENT DUE", 40.00, "BANK_FEES_OTHER_BANK_FEES")

        day += timedelta(days=1)

    for ago, merchant, line, amount, cat in ONE_OFFS:
        add(today - timedelta(days=ago), CARD, merchant, line, amount, cat)

    rows.sort(key=lambda t: (t["date"], t["id"]))
    return {"bank": {"institution": "Demo Bank (made-up data)", "linked_at": today.isoformat() + "T00:00:00+00:00",
                     "synced_at": today.isoformat() + "T08:00:00+00:00",
                     "status": "HISTORICAL_UPDATE_COMPLETE", "access_token": "", "cursor": "", "item_id": ""},
            "accounts": ACCOUNTS, "transactions": {t["id"]: t for t in rows}}


def main(args: list[str]) -> None:
    if args[:1] == ["--json"] and len(args) == 2:
        Path(args[1]).write_text(json.dumps(build(), indent=1))
        print(f"Wrote {args[1]}")
        return
    if len(args) != 1:
        sys.exit(__doc__)
    sys.path.insert(0, str(ROOT))
    from src import store
    jordan = build()
    with store.edit() as db:
        user = db["users"].get(args[0])
        if user is None:
            sys.exit(f"No account {args[0]}: register it in the app first.")
        user.update(jordan, memory=[], plans={"budgets": [], "goals": []}, chat=[])
    print(f"Loaded Jordan into {args[0]}: {len(jordan['transactions'])} transactions, "
          f"{jordan['transactions'][min(jordan['transactions'])]['date']} to today.")


if __name__ == "__main__":
    main(sys.argv[1:])
