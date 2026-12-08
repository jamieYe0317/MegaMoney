"""Ask any question of every prompt variant at once and see the answers side
by side, live (src/routing.py: current, A, AB).

    python evals/live.py                 # http://localhost:8005
    python evals/live.py --port 8006
    python evals/live.py --fake          # a stand-in model, to try the page with no key

It answers as the eval's frozen users (Jordan the overspender, or the fixture
customer), never from data/db.json, so nothing in the app changes. Each column
is its own conversation: follow-ups and saved memories carry on in that column
until "New conversation".
"""

import argparse
import copy
import sys
import threading
import time
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from evals import run, style  # noqa: E402  (run loads .env and the fixture)
from evals.cases import CASES  # noqa: E402
from src import agent, plaid, routing  # noqa: E402

from fastapi import FastAPI, HTTPException  # noqa: E402
from fastapi.responses import HTMLResponse  # noqa: E402
from pydantic import BaseModel  # noqa: E402

app = FastAPI(title="MegaMoney: prompt variants, live")
WHO = {"jordan": "Jordan, the made-up overspender", "fixture": "The fixture customer (Plaid Sandbox)"}
_base: dict[str, dict] = {}
_talks: dict[tuple, dict] = {}   # (conversation, variant, who) -> that column's user
_lock = threading.Lock()


def base(who: str) -> dict:
    """The user a conversation starts from, as the eval builds it."""
    if who not in _base:
        if who == "jordan":
            from evals.persona import build
            user = build(date.fromisoformat(run.FIXTURE["today"]))
        else:
            user = copy.deepcopy(run.FIXTURE["user"])
        user["bank"]["status"] = plaid.HISTORY_COMPLETE
        user.update(chat=[], memory=[], plans={"budgets": [], "goals": []})
        _base[who] = user
    return _base[who]


class Ask(BaseModel):
    question: str
    variant: str
    model: str
    who: str = "jordan"
    conversation: str = "1"


@app.post("/api/ask")
def ask(body: Ask) -> dict:
    if body.variant not in routing.VARIANTS or body.who not in WHO or not body.question.strip():
        raise HTTPException(400, "Unknown variant or person, or an empty question.")
    if body.model not in {m["id"] for m in models()}:
        raise HTTPException(400, f"Unknown model {body.model}.")
    key = (body.conversation, body.variant, body.who)
    with _lock:
        user = _talks.setdefault(key, copy.deepcopy(base(body.who)))
    start = time.monotonic()
    try:
        result = agent.respond(user, body.question[:2000], body.model, variant=body.variant)
    except Exception as error:   # a model or quota failure: show it in that column only
        return {"variant": body.variant, "error": f"{type(error).__name__}: {error}"[:400],
                "seconds": round(time.monotonic() - start, 1)}
    reply, charts = result["reply"], result.get("charts") or []
    user["chat"] += [{"role": "user", "content": body.question},
                     {"role": "assistant", "content": reply, "charts": charts, "model": result["model"]}]
    return {"variant": body.variant, "reply": reply, "charts": charts,
            "tools": [t["tool"] for t in result["tools"]], "checks": [c["summary"] for c in result["checks"]],
            "route": result.get("route") if body.variant != "current" else None,
            "system_words": result.get("system_words"), "memories_saved": len(user.get("memory", [])),
            "blocked": result["model"] == "guardrail", "seconds": round(time.monotonic() - start, 1),
            "style": style.measure(reply, "live", charts)}


def models() -> list[dict]:
    return agent.models()


@app.get("/", response_class=HTMLResponse)
def page() -> str:
    import json
    suggestions = {"jordan": {"good starters": [
        "What are my red flags?", "How much did I spend on food delivery this year?",
        "What subscriptions am I paying for?", "Where does most of my money go?",
        "When was my last Starbucks purchase?", "Remember that my employer pays for 2 lunches a week."]}}
    for case in CASES:
        if not callable(case.get("history")) and not case.get("history") and not case.get("fault") \
                and not case.get("empty") and not case.get("setup"):
            who = "jordan" if case.get("persona") else "fixture"
            suggestions.setdefault(who, {}).setdefault(case["group"], []).append(case["ask"])
    data = {"variants": list(routing.VARIANTS), "names": {
                "current": "Current (everything, every time)", "A": "A (router)", "AB": "A+B (router + tool guides)"},
            "models": models(), "who": WHO, "suggestions": suggestions}
    return ((HERE / "live_template.html").read_text()
            .replace("/*STYLE*/", (HERE / "review.css").read_text())
            .replace("/*RENDER*/", (HERE / "render.js").read_text())
            .replace("/*DATA*/null", json.dumps(data).replace("</", "<\\/")))


def use_fake_model() -> None:
    """A stand-in model that answers at once, to try the page without a key."""
    class Chat:
        def __init__(self, model, system, tools, history, message):
            self.system, self.tools, self.message, self.turns = system, tools, message, len(history)

        def step(self, allow_tools):
            if self.system == routing.ROUTER_SYSTEM:
                return "questions", []
            if not self.tools:
                return "", []
            return (f"This is the stand-in model, not a real answer to **{self.message}**.\n\n"
                    f"### What it was sent\n- A system prompt of {len(self.system.split())} words\n"
                    f"- {self.turns} earlier messages in this column"), []

        def add_results(self, results):
            pass

        def revise(self, reply, note):
            pass

    from types import SimpleNamespace
    agent.PROVIDERS["fake"] = ("Stand-in", "PATH", ["stand-in"], SimpleNamespace(Chat=Chat))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=8005)
    parser.add_argument("--fake", action="store_true", help="add a stand-in model that needs no key")
    args = parser.parse_args()
    run.freeze_today(run.FIXTURE["today"])
    if args.fake:
        use_fake_model()
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
