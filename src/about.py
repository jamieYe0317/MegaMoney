"""About you: a few questions whose answers the bank cannot show.

Asked in the opening report, and again when the user wants from Settings, where
the answers are listed under Profile. Every question is optional. An answer is saved as a profile fact (src/memory.py), so it is in
every prompt, with the question it answers beside it: answering again replaces
the fact, and clearing the answer forgets it.
"""

from . import memory

# What an employer might pay back, from the habits planning.py tracks.
PAID_BACK = ("Coffee shops", "Food delivery", "Rides", "Clothes and shopping", "Bars and nights out")
OTHER = "Something else"
# id, the question, and each choice with the fact it saves.
QUESTIONS = (
    ("work", "What do you do?", {
        "Student": "I'm a student.", "Working": "I have a job.",
        "Student and working": "I'm a student and I also work.",
        "Retired": "I'm retired.", "Not working now": "I'm not working right now."}),
    ("match", "Does your job match what you save for retirement?", {
        "Yes": "My job matches what I save for retirement.",
        "No": "My job doesn't match what I save for retirement.",
        "Not sure": "I'm not sure whether my job matches what I save for retirement."}),
    ("paid_back", "Does your job pay you back for anything?", {
        "No": "My job doesn't pay me back for anything I buy.", "Yes": ""}),
    ("age", "How old are you?", {
        "Under 25": "I'm under 25.", "25 to 34": "I'm between 25 and 34.",
        "35 to 49": "I'm between 35 and 49.", "50 or older": "I'm 50 or older."}),
    ("support", "Who do you support with your money?", {
        "Just me": "I only support myself.", "Me and a partner": "I support myself and a partner.",
        "Kids": "I support kids.", "Parents or family": "I support my parents or other family."}),
    ("split", "Do you split rent or bills with anyone?", {
        "No": "I don't split rent or bills with anyone.", "Rent": "I split rent with someone.",
        "Bills": "I split bills with someone.", "Both": "I split rent and bills with someone."}),
    ("more", "Anything else we should know?", {}),
)
# Asked only of people with a job, and forgotten when they no longer have one.
JOB_ONLY = ("match", "paid_back")
HAS_JOB = ("Working", "Student and working")
UNITS = {"per_week": "purchases a week", "monthly_amount": "dollars a month"}


def _saved(user: dict) -> dict:
    return {m["about"]["id"]: m for m in user.get("memory", []) if m.get("about")}


def form(user: dict) -> list[dict]:
    """The questions, each with the answer on file (None when there is none)."""
    saved = _saved(user)
    return [{"id": id, "ask": ask, "choices": list(choices),
             "answer": {k: v for k, v in saved[id]["about"].items() if k != "id"} if id in saved else None,
             **({"if_work": list(HAS_JOB)} if id in JOB_ONLY else {}),
             **({"paid_back": [*PAID_BACK, OTHER], "units": UNITS} if id == "paid_back" else {})}
            for id, ask, choices in QUESTIONS]


def _paid_back(answer: dict) -> dict:
    """The fact for "yes, my job pays me back", with a cover when it says how much."""
    what, other = answer.get("what") or "", " ".join(str(answer.get("other") or "").split())[:60]
    if what == OTHER:
        if not other:
            return {"error": "Say what they pay you back for."}
        name = other
    elif what in PAID_BACK:
        name, other = what.lower(), ""
    else:
        return {"error": "Pick what they pay you back for."}
    out = {"text": f"My job pays me back for {name}.", "keep": {"what": what, "other": other}}
    try:
        amount = round(float(answer.get("amount") or 0), 2)
    except (TypeError, ValueError):
        return {"error": "How much they pay back must be a number."}
    if not 0 <= amount <= 1_000_000:
        return {"error": "How much they pay back must be between 0 and 1,000,000."}
    unit = answer.get("unit") or "per_week"
    if unit not in UNITS:
        return {"error": "Pick purchases a week or dollars a month."}
    if amount:
        out["keep"].update(amount=amount, unit=unit)
        if what == OTHER:   # not a habit the app tracks: kept in words only
            much = f"${amount:,.2f} a month" if unit == "monthly_amount" else f"{amount:g} purchases a week"
            out["text"] = f"My job pays me back for {name}, up to {much}."
        else:
            out["cover"] = {"covers_habit": what, f"covers_{unit}": amount}
    return out


def _fact(id: str, choices: dict, answer: dict) -> dict:
    if not choices:
        text = " ".join(str(answer.get("text") or "").split())
        return {"text": text, "keep": {"text": text}}
    choice = answer.get("choice")
    if choice not in choices:
        return {"error": "Pick one of the listed answers."}
    fact = _paid_back(answer) if id == "paid_back" and choice == "Yes" else {"text": choices[choice], "keep": {}}
    return fact if "error" in fact else {**fact, "keep": {"choice": choice, **fact["keep"]}}


def save(user: dict, answers: dict) -> dict:
    """Save the answers given, by question id; None or an empty answer clears
    one. Questions not mentioned are left alone. On an error the caller must
    throw the user away: some answers may already have changed."""
    asked = {id: choices for id, _, choices in QUESTIONS}
    if set(answers) - set(asked):
        return {"error": "That question is not on the list."}
    for id, answer in answers.items():
        old = _saved(user).get(id)
        given = bool(answer) and bool(answer.get("choice") or str(answer.get("text") or "").strip())
        fact = _fact(id, asked[id], answer) if given else None
        if fact and "error" in fact:
            return fact
        about = {"id": id, **fact["keep"]} if fact else None
        if old and old["about"] == about:
            continue   # unchanged: keeps its date, and stays paused if it was
        if old:
            memory.forget(user, old["id"])
        if fact:
            result = memory.remember(user, "profile", fact["text"], **fact.get("cover", {}))
            if "error" in result:
                return result
            saved = next(m for m in user["memory"] if m["id"] == result["id"])
            saved["about"] = about
            saved.pop("paused", None)   # the same fact, paused earlier: they just said it again
    saved = _saved(user)
    if saved.get("work", {"about": {}})["about"].get("choice") not in HAS_JOB:
        for id in JOB_ONLY:
            if id in saved:
                memory.forget(user, saved[id]["id"])
    return {"saved": True}


def forget_all(user: dict) -> None:
    for m in _saved(user).values():
        memory.forget(user, m["id"])
