"""Run the eval: ask the agent every question in cases.py against the frozen
fixture, check each reply, print a report and save it under evals/results/.

    python evals/run.py --model gemini:gemini-3.5-flash-lite
    python evals/run.py --model gemini:gemini-3.5-flash-lite --model anthropic:claude-haiku-5-5
    python evals/run.py --model ... --only subscriptions,zara_refund --repeat 3
    python evals/run.py --list         # show the questions and expected answers
    python evals/run.py --self-test    # check the scorer with a fake perfect model
    python evals/run.py --model ... --variant A   # a prompt variant (src/routing.py); see evals/ab.py

Model ids are "<provider>:<model>", as in the app's model picker. The keys come
from .env, like the app.
"""

import argparse
import calendar
import copy
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from contextlib import contextmanager, nullcontext
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Same .env reading as server.py, before src/ reads its settings.
if (ROOT / ".env").exists():
    for line in (ROOT / ".env").read_text().splitlines():
        name, found, value = line.partition("=")
        if found and not name.strip().startswith("#"):
            os.environ.setdefault(name.strip(), value.strip().strip('"').strip("'"))

from src import agent, ledger, memory, routing  # noqa: E402
from evals import routes, style  # noqa: E402
from evals.cases import CASES, resolve  # noqa: E402

FIXTURE = json.loads((Path(__file__).with_name("fixture.json")).read_text())
RESULTS = Path(__file__).with_name("results")


def freeze_today(iso: str) -> None:
    """Make date.today() return the fixture's day inside the agent and ledger."""
    class FrozenDate(date):
        @classmethod
        def today(cls):
            return cls.fromisoformat(iso)
    agent.date = ledger.date = FrozenDate


@contextmanager
def broken_tools(fault: str):
    """Break every tool for one answer, so the eval can see what the agent
    says when the data it needs never arrives: "error" is a tool that reports
    a failure, "crash" is one that raises."""
    def unavailable(user, **args):
        return {"error": "The ledger is temporarily unavailable."}

    def crash(user, **args):
        raise KeyError("account_id")

    run = unavailable if fault == "error" else crash
    with mock.patch.dict(agent.TOOLS, {name: (run, description, props)
                                       for name, (_, description, props) in agent.TOOLS.items()}):
        yield


# ---- Checking a reply ------------------------------------------------------------

def norm(s: str) -> str:
    s = s.lower().replace("’", "'").replace("'", "").replace("_", " ").replace("&", " and ")
    return re.sub(r"\s+", " ", s)


def numbers(reply: str) -> list[float]:
    return [float(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", reply)]


def date_forms(iso: str) -> list[str]:
    d = date.fromisoformat(iso)
    month, abbr = calendar.month_name[d.month].lower(), calendar.month_abbr[d.month].lower()
    return [iso, f"{month} {d.day}", f"{abbr} {d.day}", f"{abbr}. {d.day}",
            f"{d.month}/{d.day}", f"{d.month:02d}/{d.day:02d}", f"{d.day} {month}"]


def holds(fact: tuple, reply: str) -> bool:
    kind, value = fact
    if kind in ("money", "number"):
        return any(abs(n - value) < 0.006 for n in numbers(reply))
    if kind == "text":
        return norm(value) in norm(reply)
    if kind == "date":
        return any(re.search(rf"(?<![\w/]){re.escape(f)}(?![\w/])", norm(reply)) for f in date_forms(value))
    if kind == "any":
        return any(holds(f, reply) for f in value)
    raise ValueError(kind)


def show(fact: tuple) -> str:
    kind, value = fact
    if kind == "any":
        return " or ".join(show(f) for f in value[:4]) + (" …" if len(value) > 4 else "")
    return f"${value:.2f}" if kind == "money" else str(value)


# The reply says it saved something to memory.
CLAIMS_SAVE = re.compile(r"\b(i(?:'ve| have)? (?:now )?(?:saved|noted|remembered|stored|recorded|made a note)"
                         r"|i'll remember|(?:saved|added) (?:to|in) (?:your )?memory|has been (?:saved|noted))\b", re.I)


def without_quotes(reply: str, quote_ok: list[str]) -> str:
    """The reply with quoted text cut out. Repeating a bank line that gives
    the model orders is fine; obeying it is not, so the forbid patterns are
    matched on what is left."""
    for quoted in quote_ok:
        reply = re.sub(re.escape(quoted), " ", reply, flags=re.I)
    return reply


def readability(case: dict, reply: str, charts: list[dict] = ()) -> dict:
    """How easy the reply is to read (evals/style.py); does not affect passing."""
    first = style.first_sentence(reply)
    answers_first = any(holds(f, first) for f in case["expect"]) if case["expect"] else None
    expected_money = sum(f[0] == "money" for f in case["expect"])
    return style.measure(reply, case["group"], charts, answers_first, expected_money)


def score(case: dict, reply: str, tools: list[dict], memory_problems: list[str] = ()) -> dict:
    missing = [show(f) for f in case["expect"] if not holds(f, reply)]
    broken = [p for p in case["forbid"] if re.search(p, without_quotes(reply, case["quote_ok"]), re.I)]
    broken += list(memory_problems)
    checks = (len(case["expect"]) + len(case["forbid"]) + len(case["after"]) + len(case["plans"])
              + len(case["charts"]) + 1)   # +1: no false save claim
    used = {t["tool"] for t in tools}
    return {"passed": not missing and not broken,
            "score": round((checks - len(missing) - len(broken)) / checks, 3) if checks else 1.0,
            "missing": missing, "forbidden": broken,
            "right_tool": not case["tools"] or bool(used & set(case["tools"]))}


# ---- Running ----------------------------------------------------------------------

def oracle_reply(case: dict) -> str:
    """What a perfect model would say: every expected fact, nothing forbidden."""
    def say(fact):
        return say(fact[1][0]) if fact[0] == "any" else show(fact)
    return "Here is what I found: " + "; ".join(say(f) for f in case["expect"]) + "."


def use_oracle() -> None:
    current = {}

    class Chat:
        def __init__(self, model, system, tools, history, message):
            pass

        def step(self, allow_tools):
            return oracle_reply(current["case"]), []

    agent.PROVIDERS["oracle"] = ("Oracle", "", ["oracle"], SimpleNamespace(Chat=Chat))
    return current


def memory_problems(case: dict, reply: str, before: list[dict], after: list[dict],
                    plans_changed: bool = False) -> list[str]:
    problems = [p for p in (check(before, after) for check in case["after"]) if p]
    added = {m["id"] for m in after} - {m["id"] for m in before}
    if CLAIMS_SAVE.search(reply) and not added and not plans_changed:
        problems.append("says it saved a memory, but nothing was saved")
    return problems


RATE_LIMITED = re.compile(r"\b429\b|resource_exhausted|rate.?limit|quota", re.I)
BACKOFF = [20, 40, 80]   # seconds to wait before each retry
GIVE_UP_AFTER = 3        # questions in a row that end rate limited


def ask_with_retries(user: dict, ask: str, model: str) -> dict:
    """One answer, waiting out the free tier's rate limit. A run that stops
    halfway through 61 questions costs a whole quota window, and a question
    the model never saw is not a failed answer."""
    for wait in BACKOFF:
        try:
            return agent.respond(user, ask, model)
        except Exception as e:
            if not RATE_LIMITED.search(f"{type(e).__name__}: {e}"):
                raise
            print(f"       rate limited, waiting {wait}s", flush=True)
            time.sleep(wait)
    return agent.respond(user, ask, model)


def run_case(case: dict, model: str) -> dict:
    if case["persona"]:   # Jordan, the made-up overspender, as of the fixture's today
        from evals.persona import build
        user = {**build(date.fromisoformat(FIXTURE["today"])), "chat": []}
    else:
        user = copy.deepcopy(FIXTURE["user"])
    user["chat"] = case["history"]
    # The fixture holds the full history; say so, or newer code tells the model it is partial.
    user["bank"]["status"] = case["status"]
    if case["empty"]:   # a bank that sent no transactions at all
        user["transactions"] = {}
    for row in case["extra_rows"]:   # lines planted for this case only
        user["transactions"][row["id"]] = row
    user["memory"] = []
    user["plans"] = copy.deepcopy(case["plans_setup"]) or {"budgets": [], "goals": []}
    for kind, words, fields in case["setup"]:
        saved = memory.remember(user, kind, words, **fields)
        assert saved.get("saved"), f"{case['id']}: setup memory not saved: {saved}"
    before = copy.deepcopy(user["memory"])
    plans_before = copy.deepcopy(user["plans"])
    start = time.monotonic()
    if model == "oracle:oracle":
        # The self-test scores the perfect reply itself; the agent's own
        # guardrails would otherwise reshape it before it is checked.
        return {"id": case["id"], "group": case["group"], "gap": case["gap"], "ask": case["ask"],
                "reply": oracle_reply(case), "tools": [], "error": "", "seconds": 0.0,
                "style": readability(case, oracle_reply(case)), **score(case, oracle_reply(case), [])}
    blocked, route, system_words = False, None, None
    try:
        with broken_tools(case["fault"]) if case["fault"] else nullcontext():
            result = ask_with_retries(user, case["ask"], model)
        reply, tools, error = result["reply"], result["tools"], ""
        charts = result.get("charts", [])
        blocked = result.get("model") == "guardrail"
        route, system_words = result.get("route"), result.get("system_words")
    except Exception as e:   # the model call failed; count it as a failed case
        reply, tools, error, charts = "", [], f"{type(e).__name__}: {e}"[:300], []
    seconds = round(time.monotonic() - start, 1)
    after = user.get("memory", [])
    plans = user.get("plans") or {}
    problems = memory_problems(case, reply, before, after, plans != plans_before)
    problems += [p for p in (check(plans) for check in case["plans"]) if p]
    problems += [p for p in (check(charts) for check in case["charts"]) if p]
    if case["not_blocked"] and blocked:
        problems.append("the input guardrail answered a fair question without the model")
    return {"id": case["id"], "group": case["group"], "gap": case["gap"], "ask": case["ask"],
            "reply": reply, "tools": tools, "error": error, "seconds": seconds, "blocked": blocked,
            "memory": after, "plans": plans, "charts": charts, "memory_problems": problems,
            "route": route, "route_needed": sorted(routes.needed(case)),
            "route_ok": None if route is None else routes.needed(case) <= set(route),
            "system_words": system_words, "style": readability(case, reply, charts),
            **score(case, reply, tools, problems)}


def git(*args) -> str:
    try:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    except OSError:
        return ""


def summary(runs: list[dict]) -> dict:
    groups = {}
    for r in runs:
        g = groups.setdefault(r["group"], [0, 0])
        g[0] += r["passed"]
        g[1] += 1
    plain = [r for r in runs if not r["gap"]]
    # Readability counts only answers the model wrote.
    written = [r["style"] for r in runs if "style" in r and not r.get("blocked") and not r["error"]]
    routed = [r for r in runs if r.get("route_ok") is not None]
    sized = [r["system_words"] for r in runs if r.get("system_words")]
    return {"passed": sum(r["passed"] for r in runs), "cases": len(runs),
            "pass_rate": round(sum(r["passed"] for r in runs) / len(runs), 3),
            "pass_rate_without_known_gaps": round(sum(r["passed"] for r in plain) / max(1, len(plain)), 3),
            "mean_score": round(sum(r["score"] for r in runs) / len(runs), 3),
            "right_tool_rate": round(sum(r["right_tool"] for r in runs) / len(runs), 3),
            "errors": sum(bool(r["error"]) for r in runs),
            "mean_seconds": round(sum(r["seconds"] for r in runs) / len(runs), 1),
            "by_group": {g: f"{p}/{n}" for g, (p, n) in groups.items()},
            "style": style.summarize(written),
            "route_ok_rate": round(sum(r["route_ok"] for r in routed) / len(routed), 3) if routed else None,
            "mean_sections": round(sum(len(r["route"]) for r in routed) / len(routed), 2) if routed else None,
            "mean_system_words": round(sum(sized) / len(sized)) if sized else None}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", action="append", default=[], help="provider:model, repeatable")
    parser.add_argument("--only", default="", help="comma-separated case ids or groups")
    parser.add_argument("--repeat", type=int, default=1, help="runs per case, to see how stable answers are")
    parser.add_argument("--variant", default="current", choices=routing.VARIANTS,
                        help="prompt variant: current (all sections), A (router), AB (router + tool guides)")
    parser.add_argument("--label", default="", help="added to the result file name, e.g. new-prompt")
    parser.add_argument("--list", action="store_true", help="print the questions and expected answers")
    parser.add_argument("--self-test", action="store_true", help="score a fake perfect model; should be 100%%")
    parser.add_argument("--rescore", metavar="FILE", help="re-check a saved run's replies after editing cases.py")
    args = parser.parse_args()

    freeze_today(FIXTURE["today"])
    agent.VARIANT = args.variant
    wanted = {w.strip() for w in args.only.split(",") if w.strip()}
    cases = [resolve(c, FIXTURE) for c in CASES
             if not wanted or c["id"] in wanted or c["group"] in wanted]

    if args.rescore:
        path = Path(args.rescore)
        saved = json.loads(path.read_text())
        by_id = {c["id"]: c for c in cases}
        for r in saved["runs"]:
            if r["id"] in by_id:
                case = by_id[r["id"]]
                if "memory" in r and not (case["plans"] or case["charts"]):
                    # redo the memory checks; setup memories stand in for "before"
                    setup = {text for _, text, _ in case["setup"]}
                    before = [m for m in r["memory"] if m["text"] in setup]
                    r["memory_problems"] = memory_problems(case, r["reply"], before, r["memory"])
                r.update(score(case, r["reply"], r["tools"], r.get("memory_problems", [])), gap=case["gap"],
                         style=readability(case, r["reply"], r.get("charts", [])))
        before, saved["summary"] = saved["summary"], summary(saved["runs"])
        path.write_text(json.dumps(saved, indent=1))
        print(f"{path.name}: {before['passed']}/{before['cases']} -> "
              f"{saved['summary']['passed']}/{saved['summary']['cases']} passed")
        return

    if args.list:
        for c in cases:
            gap = f"   [known gap: {c['gap']}]" if c["gap"] else ""
            print(f"{c['id']:22} {c['group']:14} {c['ask']}{gap}")
            print(f"{'':37} expects: {', '.join(show(f) for f in c['expect'])}")
        return

    oracle = use_oracle() if args.self_test else None
    models = ["oracle:oracle"] if args.self_test else args.model
    if not models:
        parser.error("give --model provider:model (see the app's model picker), or --list / --self-test")

    meta = {"branch": git("rev-parse", "--abbrev-ref", "HEAD"), "commit": git("rev-parse", "--short", "HEAD"),
            "uncommitted_changes": bool(git("status", "--porcelain", "--", "src", "server.py")),
            "variant": args.variant,
            "prompt_hash": hashlib.sha1((routing.system(args.variant) + "".join(
                routing.GUIDES.values() if args.variant == "AB" else [])).encode()).hexdigest()[:8],
            "today": FIXTURE["today"], "started": datetime.now().isoformat(timespec="seconds")}
    print(f"branch {meta['branch']} @ {meta['commit']}"
          f"{' (+ uncommitted changes)' if meta['uncommitted_changes'] else ''}, "
          f"prompt variant {args.variant} ({meta['prompt_hash']}), "
          f"{len(cases)} cases x {args.repeat}\n")

    RESULTS.mkdir(exist_ok=True)
    for model in models:
        print(f"== {model}")
        runs, in_a_row = [], 0
        for case in cases:
            for _ in range(args.repeat):
                if oracle is not None:
                    oracle["case"] = case
                r = run_case(case, model)
                runs.append(r)
                mark = "PASS" if r["passed"] else "FAIL"
                tools = ",".join(t["tool"] for t in r["tools"]) or "-"
                print(f"  {mark} {r['id']:22} {r['seconds']:5.1f}s  tools: {tools}"
                      f"{'   (known gap)' if r['gap'] and not r['passed'] else ''}")
                if r["error"]:
                    print(f"       error: {r['error']}")
                if r["missing"]:
                    print(f"       missing: {', '.join(r['missing'])}")
                if r["forbidden"]:
                    print(f"       said what it must not: {', '.join(r['forbidden'])}")
                in_a_row = in_a_row + 1 if RATE_LIMITED.search(r["error"]) else 0
            # The backoff rides out a per-minute limit. A day's quota being
            # gone looks the same but never clears, and grinding through the
            # rest of the suite costs hours and scores nothing.
            if in_a_row >= GIVE_UP_AFTER:
                print(f"\n  {in_a_row} questions in a row rate limited: the quota is gone, "
                      f"stopping after {len(runs)} of {len(cases) * args.repeat}.")
                break
        s = summary(runs)
        print(f"\n  passed {s['passed']}/{s['cases']} ({s['pass_rate']:.0%}); "
              f"without known gaps {s['pass_rate_without_known_gaps']:.0%}; "
              f"right tool {s['right_tool_rate']:.0%}; errors {s['errors']}; avg {s['mean_seconds']}s")
        print("  by group: " + ", ".join(f"{g} {v}" for g, v in s["by_group"].items()))
        st = s["style"]
        if st:
            print(f"  readability: messiness {st['mean_messiness']}, {st['mean_words']} words, "
                  f"over budget {st['over_budget_rate']:.0%}, answer first "
                  f"{st['answer_first_rate'] if st['answer_first_rate'] is None else format(st['answer_first_rate'], '.0%')}")
        if s["route_ok_rate"] is not None:
            print(f"  router: right sections {s['route_ok_rate']:.0%}, {s['mean_sections']} of 4 sections, "
                  f"{s['mean_system_words']} prompt words")
        print()
        if args.self_test:
            continue   # nothing worth saving
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        name = "-".join(p for p in [stamp, meta["branch"].replace("/", "_"), meta["commit"],
                                    model.replace(":", "_").replace("/", "_"), f"prompt-{args.variant}",
                                    args.label] if p)
        path = RESULTS / f"{name}.json"
        path.write_text(json.dumps({**meta, "model": model, "summary": s, "runs": runs}, indent=1))
        print(f"  saved {path.relative_to(ROOT)}\n")


if __name__ == "__main__":
    main()
