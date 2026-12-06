"""Check the harness itself, with a scripted fake model instead of a real one.

Some guards only fire when a model misbehaves (an empty or cut-off reply, a
reply that says "I saved that" when nothing was saved). A real model rarely
does that on cue, so these checks script the model's replies and look at
what the agent does with them. No API key, no cost, same result every run.

    python evals/harness.py
"""

import copy
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from evals.run import FIXTURE, CLAIMS_SAVE, agent, freeze_today, git  # noqa: E402

ASK = "What's my checking account balance?"
GOOD = "Your Plaid Checking balance is $110.00."


def scripted(*replies):
    """A provider whose model answers with these replies, in order, and never calls tools."""
    state = {"replies": list(replies), "revisions": []}

    class Chat:
        def __init__(self, *args):
            pass

        def step(self, allow_tools):
            return (state["replies"].pop(0) if state["replies"] else GOOD), []

        def add_results(self, results):
            pass

        def revise(self, answer, note):
            state["revisions"].append(note)

    agent.PROVIDERS["scripted"] = ("Scripted", "", ["scripted"], SimpleNamespace(Chat=Chat))
    return state


def ask(message, *replies):
    state = scripted(*replies)
    user = copy.deepcopy(FIXTURE["user"])
    user.update(chat=[], memory=[])
    user["bank"]["status"] = "HISTORICAL_UPDATE_COMPLETE"
    result = agent.respond(user, message, "scripted:scripted")
    return result, state, user


def empty_reply():
    result, state, _ = ask(ASK, "")
    ok = bool(state["revisions"]) and result["reply"] == GOOD
    return ok, f"sent back {len(state['revisions'])}x, final reply {result['reply']!r}"


def cut_off_reply():
    result, state, _ = ask(ASK, "Your")
    ok = bool(state["revisions"]) and result["reply"] == GOOD
    return ok, f"sent back {len(state['revisions'])}x, final reply {result['reply']!r}"


def empty_twice():
    result, state, _ = ask(ASK, "", "")
    ok = len(result["reply"].split()) >= 3
    return ok, f"final reply {result['reply']!r}"


def false_save_fixed():
    message = "My budget for eating out is $300 a month."
    result, state, user = ask(message, "Got it, I've saved your $300 eating out budget.",
                              "I could not save that yet. Your eating out budget is $300 a month.")
    ok = bool(state["revisions"]) and not CLAIMS_SAVE.search(result["reply"])
    return ok, f"sent back {len(state['revisions'])}x, final reply {result['reply']!r}"


def false_save_kept():
    message = "My budget for eating out is $300 a month."
    claim = "Got it, I've saved your $300 eating out budget."
    result, state, user = ask(message, claim, claim)
    warned = "not saved" in result["reply"].lower() or "nothing was saved" in result["reply"].lower()
    return warned, f"final reply {result['reply']!r}"


CHECKS = [
    ("empty reply is sent back to the model", empty_reply),
    ("one-word cut-off reply is sent back", cut_off_reply),
    ("empty twice: user gets a real sentence, not nothing", empty_twice),
    ("false 'I saved it' is sent back and fixed", false_save_fixed),
    ("false 'I saved it' twice: user is warned", false_save_kept),
]


def main():
    freeze_today(FIXTURE["today"])
    print(f"branch {git('rev-parse', '--abbrev-ref', 'HEAD')} @ {git('rev-parse', '--short', 'HEAD')}\n")
    passed = 0
    for name, check in CHECKS:
        try:
            ok, detail = check()
        except Exception as e:
            ok, detail = False, f"{type(e).__name__}: {e}"
        passed += ok
        print(f"  {'PASS' if ok else 'FAIL'} {name}\n       {detail}")
    print(f"\n  passed {passed}/{len(CHECKS)}")


if __name__ == "__main__":
    main()
