"""Which instructions the agent is sent, in one of three prompt variants, so
the eval can compare them on the same questions (evals/ab.py):

  current  every section of the system prompt, on every question
  A        a router: a first small call picks the sections a question needs
           (lookups, memory, planning, advice); the core is always sent
  AB       the router, plus each tool's "how to present this" moved out of the
           system prompt and into that tool's result, as how_to_answer

The app runs "current" unless MEGAMONEY_PROMPT says otherwise; the eval sets
agent.VARIANT. Advice briefs reach the model through the advice tool in every
variant: that part was already routed.
"""

import re

from . import prompts

VARIANTS = ("current", "A", "AB")

# The sections a question may need, in the order they sit in the prompt.
ROUTED = ("questions", "memory", "planning", "advice")
_FILES = {
    "current": {"answering": "agent/answering", "questions": "agent/questions", "memory": "agent/memory",
                "planning": "agent/planning", "advice": "advisor/advisor"},
    "AB": {"answering": "variants/ab/answering", "questions": "variants/ab/questions", "memory": "agent/memory",
           "planning": "variants/ab/planning", "advice": "variants/ab/advisor"},
}
_FILES["A"] = _FILES["current"]

ROUTER_SYSTEM = prompts.load("router/route")

# Variant AB: what a tool's result carries about how to present it.
GUIDES = {name: prompts.load(f"tools/{name}") for name in
          ("search_transactions", "spending_summary", "recurring_charges", "find_leaks", "spending_habits",
           "upcoming_bills", "set_budget", "set_goal", "chart", "advice")}


def system(variant: str, sections=ROUTED) -> str:
    """The system prompt template (placeholders unfilled) for these sections."""
    files = _FILES[variant]
    parts = ["agent/role", files["answering"], "agent/layout"]
    parts += [files[s] for s in ROUTED if s in sections]
    return prompts.load(*parts, "agent/rules")


def parse(text: str) -> list[str] | None:
    """The sections a router reply names, or None to send them all."""
    words = set(re.findall(r"[a-z]+", (text or "").lower()))
    if not words or "all" in words:
        return None
    found = [s for s in ROUTED if s in words]
    return found or None


def route(message: str, history: list[dict], ask) -> tuple[list[str], str]:
    """The sections to send and why. `ask(system, prompt)` is one model call
    with no tools. A reply that cannot be read, or that is unsure, sends all."""
    earlier = [m["content"] for m in history if m["role"] == "user"][-1:]
    prompt = (f"Earlier message: {earlier[0][:400]}\n" if earlier else "") + f"Message: {message[:1000]}"
    try:
        reply = ask(ROUTER_SYSTEM, prompt)
    except Exception as error:   # the router failing must not cost the answer
        return list(ROUTED), f"router failed ({type(error).__name__}): sent everything"
    picked = parse(reply)
    if picked is None:
        return list(ROUTED), "router unsure: sent everything"
    return picked, "routed"


def guide(variant: str, tool: str) -> str | None:
    """How to present a tool's result, for variant AB."""
    return GUIDES.get(tool) if variant == "AB" else None
