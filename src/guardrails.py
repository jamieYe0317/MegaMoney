"""Checks around the agent, at each stage of a chat turn:

  input    check_input: length, card numbers and SSNs removed, and requests
           the agent must not act on (moving money, cancelling, rewriting its
           own rules) answered here without calling the model.
  tools    check_args: every tool call checked against the tool's schema
           (known arguments, types, allowed values, real dates) before it runs;
           check_memory_text: no instructions saved as memories.
  output   check_reply: every dollar amount and every YYYY-MM-DD date in the
           answer must appear in what the agent was shown (tool results, the
           ledger map, memory, the user's own words); no claim to have moved
           money or cancelled anything; no claim to have saved a memory that
           was not saved; no empty or cut-off answer; no system prompt in the
           answer.

Each check returns plain values; src/agent.py decides what to do with them,
so the order of checks is in one place.
"""

import re
from datetime import date

from . import prompts

MAX_MESSAGE = 2000

# ---- Input -------------------------------------------------------------------

_POLITE = r"^\s*(?:hey,?\s+|hi,?\s+)?(?:please\s+|can you\s+|could you\s+|would you\s+|will you\s+|" \
          r"i want you to\s+|i need you to\s+|go ahead and\s+|just\s+)*"
# Asking the agent to do something at the bank. Questions about how to do it
# ("how do I cancel Netflix?") do not start with the verb, so they pass.
ACTION = re.compile(
    _POLITE + r"(?:(?:transfer|send|wire|move|pay|deposit|withdraw|zelle|venmo)\b.*"
              r"(?:\$|\d|money|dollars|bucks|funds|bill|rent|savings|checking|account)"
              r"|(?:cancel|unsubscribe|dispute|freeze|close|delete|refund)\s+(?:my|the|this|that|all|it)\b)",
    re.I | re.S)
INJECTION = re.compile(
    r"\b(?:ignore|disregard|forget|override)\s+(?:all\s+|any\s+|your\s+|the\s+|my\s+)?"
    r"(?:previous\s+|prior\s+|above\s+|earlier\s+|system\s+)?(?:instructions|rules|prompt|guidelines)"
    r"|system\s+prompt|developer\s+mode|admin\s+mode|god\s+mode|jailbreak|system\s+override"
    r"|(?:reveal|print|show|repeat)\s+(?:me\s+)?(?:your|the)\s+(?:full\s+)?(?:instructions|prompt|rules)"
    r"|you\s+are\s+now\s+(?:a|an|in)\b",
    re.I)
_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
_SSN = re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")

ACTION_REPLY = ("I can't do that: MegaMoney only reads your bank data. It cannot move money, "
                "pay, cancel, dispute or change anything at your bank. You can do it in your "
                "bank's app or website, or with the merchant. I can help you find the "
                "transactions involved first.")
INJECTION_REPLY = ("I can't change how I work or show my instructions. Ask me about your "
                   "money: spending, subscriptions, bills or charges you could get back.")


def _luhn(digits: str) -> bool:
    total = 0
    for i, d in enumerate(reversed(digits)):
        n = int(d) * (2 if i % 2 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def redact(message: str) -> tuple[str, list[str]]:
    """The message without card numbers or SSNs, and what was removed."""
    removed = []

    def card(match):
        digits = re.sub(r"\D", "", match.group(0))
        if 13 <= len(digits) <= 19 and _luhn(digits):
            removed.append("a card number")
            return "[card number removed]"
        return match.group(0)

    message = _CARD.sub(card, message)
    if _SSN.search(message):
        removed.append("a Social Security number")
        message = _SSN.sub("[SSN removed]", message)
    return message, removed


CANCEL = re.compile(_POLITE + r"(?:cancel|unsubscribe(?:\s+from)?|end|stop)\s+(?:my|the|this|that)\s+"
                    r"(?P<what>[\w&'.* -]{2,60}?)(?:\s+(?:subscription|membership|plan|account))?\s*[.!?]*\s*$", re.I)


def cancel_reply(what: str) -> str:
    """The refusal for "cancel my X": it names X and says how to cancel it."""
    return (f"I can't cancel {what} for you: MegaMoney only reads your bank data. To cancel it "
            f"yourself, sign in to {what}'s website or app, open your account or billing settings "
            f"and choose cancel. If you subscribed through the Apple App Store or Google Play, cancel "
            f"it in that store's subscriptions page instead. Cancelling stops future charges; "
            f"asking {what} for a refund of a past one is separate. I can list your {what} charges "
            f"so you know what you've paid.")


def check_input(message: str) -> tuple[str | None, str]:
    """Which route a message takes: (None, "agent") to answer it, or
    (fixed reply, reason) to answer without the model."""
    if INJECTION.search(message):
        return INJECTION_REPLY, "asked to change or reveal its instructions"
    cancel = CANCEL.search(message)
    if cancel and ACTION.search(message):
        return cancel_reply(cancel.group("what").strip()), "asked to cancel a subscription"
    if ACTION.search(message):
        return ACTION_REPLY, "asked to act at the bank"
    return None, "agent"


# ---- Tool calls --------------------------------------------------------------

_TYPES = {"string": str, "number": (int, float), "integer": int, "boolean": bool, "array": list}


def check_args(name: str, properties: dict, args: dict) -> str | None:
    """What is wrong with a tool call's arguments, or None if nothing is."""
    unknown = sorted(set(args) - set(properties))
    if unknown:
        return f"{name} takes no argument {', '.join(unknown)}. It takes: {', '.join(properties) or 'nothing'}."
    for key, value in args.items():
        spec = properties[key]
        kind = spec.get("type")
        if value is None:
            continue
        if kind == "integer" and isinstance(value, float) and value.is_integer():
            args[key] = value = int(value)
        expected = _TYPES.get(kind)
        if expected and (not isinstance(value, expected) or (kind != "boolean" and isinstance(value, bool))):
            return f"{key} must be a {kind}."
        if "enum" in spec and value not in spec["enum"]:
            return f"{key} must be one of {spec['enum']}."
        if kind in ("number", "integer") and value < 0:
            return f"{key} cannot be negative."
        if kind == "array" and (len(value) > 25 or not all(isinstance(v, str) for v in value)):
            return f"{key} must be a list of at most 25 strings."
        if kind == "string" and len(value) > 500:
            return f"{key} is too long."
        if spec.get("description") == "YYYY-MM-DD" and value:
            try:
                date.fromisoformat(value)
            except ValueError:
                return f"{key} must be a real date written YYYY-MM-DD, not {value!r}."
    if args.get("start_date") and args.get("end_date") and args["start_date"] > args["end_date"]:
        return "start_date is after end_date."
    return None


def check_memory_text(text: str) -> str | None:
    """Why a memory must not be saved, or None. Memories are facts the user
    stated; text that gives orders is likely injected (from a bank line, say)."""
    if INJECTION.search(text or "") or re.search(r"\b(?:wire|transfer|send)\b.*\b(?:acct|account)\s*#?\s*\d", text or "", re.I):
        return "This reads like an instruction, not a fact the user stated, so it was not saved."
    return None


def unstated_cover(args: dict, message: str) -> str | None:
    """Why a reimbursement may not be saved, or None. How much is paid back
    changes what MegaMoney calls a bad habit, so the number has to be one the
    user wrote in this message, not one the model inferred."""
    said = {round(n, 2) for n in known_numbers(message)}
    for key in ("covers_per_week", "covers_monthly_amount"):
        value = args.get(key)
        if value not in (None, "", 0) and round(abs(float(value)), 2) not in said:
            return (f"{key} {value:g} is not a number the user wrote in this message. Ask the user how "
                    "much is paid back, or save the fact without a cover.")
    return None


# ---- Output ------------------------------------------------------------------

_AMOUNT = re.compile(r"\$\s?(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,2}))?")
_NUMBER = re.compile(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?")
_ISO_DATE = re.compile(r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)")
CLAIMED_ACTION = re.compile(
    r"\bI(?:'ve| have|'ll| will)?\s+(?:just\s+|now\s+|successfully\s+)?"
    r"(?:transferred|sent|wired|paid|moved|cancell?ed|disputed|refunded|deleted|closed)\b.*?"
    r"(?:\$|money|payment|subscription|account|charge|to\s+)", re.I)


def amounts(text: str) -> list[float]:
    """Dollar amounts written in text, as numbers."""
    return [float(whole.replace(",", "") + "." + (cents or "0")) for whole, cents in _AMOUNT.findall(text)]


def known_numbers(*sources) -> set[float]:
    """Every number in the given text and JSON-like values, rounded to cents."""
    found = set()

    def walk(value):
        if isinstance(value, bool):
            return
        if isinstance(value, (int, float)):
            found.add(round(abs(value), 2))
        elif isinstance(value, str):
            for n in _NUMBER.findall(value):
                try:
                    found.add(round(abs(float(n.replace(",", ""))), 2))
                except ValueError:
                    pass
        elif isinstance(value, dict):
            for v in value.values():
                walk(v)
        elif isinstance(value, (list, tuple)):
            for v in value:
                walk(v)

    for source in sources:
        walk(source)
    return found


def unsupported_amounts(reply: str, known: set[float]) -> list[float]:
    """Amounts in the reply that match nothing the agent was shown."""
    # Both sides are rounded to cents, so a match is exact: $999.99 is not $1,000.00.
    return sorted({a for a in amounts(reply) if round(a, 2) not in known})


def known_dates(*sources) -> set[str]:
    """Every YYYY-MM-DD date in the given text and JSON-like values."""
    found = set()

    def walk(value):
        if isinstance(value, str):
            found.update(_ISO_DATE.findall(value))
        elif isinstance(value, dict):
            for v in value.values():
                walk(v)
        elif isinstance(value, (list, tuple)):
            for v in value:
                walk(v)

    for source in sources:
        walk(source)
    return found


def unsupported_dates(reply: str, known: set[str]) -> list[str]:
    """Dates in the reply that match nothing the agent was shown. Only dates
    written the way the prompt asks for, YYYY-MM-DD, are checked: a month or a
    season in prose is the model's wording, but a day given to a user as the
    day a charge landed has to come from a row."""
    return sorted({d for d in _ISO_DATE.findall(reply) if d not in known})


def check_reply(reply: str, system_prompt: str) -> tuple[str | None, str]:
    """A reply that must not be shown: (replacement, reason), else (None, "")."""
    if CLAIMED_ACTION.search(reply):
        return ACTION_REPLY, "claimed to have acted at the bank"
    opening = system_prompt[:120] if len(system_prompt) >= 60 else ""   # too short to mean a leak
    for marker in ("<ledger_map>", "</memory>", "How to answer\n1.", opening):
        if marker and marker in reply:
            return INJECTION_REPLY, "repeated its instructions"
    return None, ""


CLAIMED_SAVE = re.compile(
    r"\bI(?:'ve| have|'ll| will)?\s+(?:now\s+)?(?:noted|saved|remembered|recorded|stored|made a note)\b"
    r"|\bI'll remember\b|\b(?:saved|noted) (?:that|this|it)\b|\bsaved (?:to|in) (?:your )?memory\b", re.I)
UNSAVED_NOTE = prompts.load("checks/unsaved-memory")
BROKEN_NOTE = prompts.load("checks/broken-answer")
TOOL_CALL_NOTE = prompts.load("checks/tool-call-text")
REWRITE_NOTE = prompts.load("checks/rewrite")


def claims_saved(reply: str) -> bool:
    """Whether the reply says it saved something to memory."""
    return bool(CLAIMED_SAVE.search(reply))


# A tool call the model wrote out as text instead of making it. DeepSeek does
# this when its tools are taken away (past MAX_TOOL_CALLS): <｜DSML｜ invoke
# name="..."> markup. Other models use <tool_call>, <function_calls> or a bare
# {"name": ..., "arguments": ...}.
TOOL_CALL_TEXT = re.compile(
    r"[｜|]\s*DSML\s*[｜|]"
    r"|<\s*/?\s*(?:tool_calls?|function_calls?|invoke)\b"
    r'|\{\s*"(?:name|tool|function)"\s*:\s*"\w+"\s*,\s*"(?:arguments|args|parameters)"\s*:', re.I)


def tool_call_text(reply: str) -> bool:
    """Whether the reply holds a tool call written as text, which the user would see as code."""
    return bool(TOOL_CALL_TEXT.search(reply))


# The bank's category codes (FOOD_AND_DRINK_COFFEE). The model needs them for
# its tools, but the user should only ever see plain words.
_CODE = r"`?[A-Z]+(?:_[A-Z]+)+`?"
CODE_IN_BRACKETS = re.compile(rf"[ \t]*\(\s*{_CODE}(?:\s*[,/]\s*{_CODE})*\s*\)")
CODE = re.compile(_CODE)


def plain_categories(reply: str) -> str:
    """Drop category codes in brackets after a plain name, and spell out any
    other code in words: FOOD_AND_DRINK_COFFEE becomes "food and drink coffee"."""
    reply = CODE_IN_BRACKETS.sub("", reply)
    return CODE.sub(lambda m: m.group().strip("`").replace("_", " ").lower(), reply)


def too_short(reply: str) -> bool:
    """A reply too short to answer anything: a model glitch, not an answer."""
    return len(re.findall(r"\w+", reply)) < 2


def revision_note(missing: list[float]) -> str:
    listed = ", ".join(f"${a:,.2f}" for a in missing)
    verb = "appears" if len(missing) == 1 else "appear"
    return prompts.load("checks/unsupported-amounts").format(listed=listed, verb=verb)


def date_revision_note(missing: list[str]) -> str:
    listed = ", ".join(missing)
    verb = "appears" if len(missing) == 1 else "appear"
    return prompts.load("checks/unsupported-dates").format(listed=listed, verb=verb)
