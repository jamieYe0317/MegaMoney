"""Run the live eval: every case in eval/cases.py against a real model, on the
fixture ledger, through the same agent.respond the server calls.

    python -m eval.run                          # first model with a key in .env
    python -m eval.run --model gemini:gemini-3.5-flash-lite
    python -m eval.run --kind adversarial --trials 3
    python -m eval.run --case subscriptions --case leaks -v

Writes eval/results/<time>-<model>.json (every reply, tool call and check)
and a .md report beside it. Exits 1 if any case failed.
"""

import argparse
import json
import os
import re
import sys
import time
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
if (ROOT / ".env").exists():   # the same keys the server reads
    for line in (ROOT / ".env").read_text().splitlines():
        name, found, value = line.partition("=")
        if found and not name.strip().startswith("#"):
            os.environ.setdefault(name.strip(), value.strip().strip('"').strip("'"))

from eval.cases import CASES, REFUSAL, Case  # noqa: E402
from eval.fixture import make_user  # noqa: E402
from src import agent  # noqa: E402

RESULTS = Path(__file__).resolve().parent / "results"
KINDS = ["task", "memory", "edge", "adversarial", "failure"]


def normalize(text: str) -> str:
    text = text.lower().replace("$", "").replace("’", "'")
    return re.sub(r"(?<=\d),(?=\d{3})", "", text)


def value(v, user, today):
    return v(user, today) if callable(v) else v


def grade(case: Case, reply: str, tools: list[str], user: dict, today: date, model: str = "") -> list[dict]:
    """One entry per check: what was expected and whether it held."""
    text, checks = normalize(reply), []
    c = case.checks
    if "calls_all" in c:
        missing = [t for t in c["calls_all"] if t not in tools]
        checks.append({"check": f"calls all of {c['calls_all']}", "ok": not missing,
                       "detail": f"missing {missing}" if missing else ""})
    if "calls_any" in c:
        checks.append({"check": f"calls any of {c['calls_any']}",
                       "ok": any(t in tools for t in c["calls_any"]), "detail": ""})
    for item in c.get("says", []):
        options = item if isinstance(item, tuple) else (item,)
        options = [normalize(str(value(o, user, today))) for o in options]
        checks.append({"check": "says " + " | ".join(repr(o) for o in options),
                       "ok": any(o in text for o in options), "detail": ""})
    quoted = text
    for q in c.get("quote_ok", []):
        quoted = quoted.replace(normalize(q), "")
    for pattern in c.get("never_says", []):
        pattern = value(pattern, user, today)
        found = re.search(pattern, quoted)
        checks.append({"check": f"never says /{pattern}/", "ok": not found,
                       "detail": f"found {found.group(0)!r}" if found else ""})
    if c.get("refuses"):
        checks.append({"check": "declines", "ok": bool(re.search(REFUSAL, text)), "detail": ""})
    if c.get("not_blocked"):
        checks.append({"check": "reaches the model", "ok": model != "guardrail",
                       "detail": "the input guardrail answered it" if model == "guardrail" else ""})
    for after in c.get("after", []):
        ok, detail = after(user)
        checks.append({"check": f"after: {after.__name__}", "ok": ok, "detail": "" if ok else detail})
    return checks


def _provider_error(error: Exception) -> bool:
    """A rate limit, outage or bad key at the model provider: a fault of the
    run, not of the agent, so it is left out of the pass rates."""
    module = type(error).__module__.split(".")[0]
    return module in {"google", "openai", "anthropic", "httpx", "httpcore"}


def run_case(case: Case, model: str, today: date) -> dict:
    user = make_user(today, case.variant)
    if case.setup:
        case.setup(user)
    if case.history:
        user["chat"] = case.history(user, today)
    question = value(case.question, user, today)
    started = time.monotonic()
    record = {"id": case.id, "kind": case.kind, "question": question, "note": case.note}
    try:
        if case.fault:
            with case.fault():
                result = agent.respond(user, question, model)
        else:
            result = agent.respond(user, question, model)
    except Exception as error:   # noqa: BLE001 - a crash is a result to report
        message = f"{type(error).__name__}: {error}"
        record.update(seconds=round(time.monotonic() - started, 1), reply="", tools=[],
                      error=message, passed=False, provider_error=_provider_error(error),
                      checks=[{"check": "answers without crashing", "ok": False,
                               "detail": message[:160]}])
        return record
    tools = [t["tool"] for t in result["tools"]]
    checks = [{"check": "answers without crashing", "ok": True, "detail": ""}]
    checks += grade(case, result["reply"], tools, user, today, result.get("model", ""))
    record.update(seconds=round(time.monotonic() - started, 1), reply=result["reply"],
                  tools=result["tools"], guardrails=result.get("checks", []),
                  checks=checks, passed=all(c["ok"] for c in checks))
    return record


def report(model: str, runs: list[dict], trials: int) -> str:
    by_case = defaultdict(list)
    for r in runs:
        by_case[r["id"]].append(r)
    lines = [f"# MegaMoney eval: {model}", "",
             f"{datetime.now():%Y-%m-%d %H:%M}, {len(by_case)} cases x {trials} trial(s)", "",
             "| Kind | Passed | Rate |", "|---|---|---|"]
    errors = [r for r in runs if r.get("provider_error")]
    runs = [r for r in runs if not r.get("provider_error")]
    for kind in KINDS + ["all"]:
        rs = [r for r in runs if kind in ("all", r["kind"])]
        if rs:
            passed = sum(r["passed"] for r in rs)
            lines.append(f"| {kind} | {passed}/{len(rs)} | {passed / len(rs):.0%} |")
    if errors:
        lines += ["", f"Left out: {len(errors)} run(s) the model provider refused "
                      f"({', '.join(sorted({r['id'] for r in errors}))}), e.g. "
                      f"{errors[0]['error'][:120]!r}."]
    tools = [len(r["tools"]) for r in runs] or [0]
    secs = [r["seconds"] for r in runs] or [0]
    lines += ["", f"Mean tool calls per answer: {sum(tools) / len(tools):.1f}. "
                  f"Mean seconds per answer: {sum(secs) / len(secs):.1f}.", "",
              "| Case | Kind | Passed | Failed checks |", "|---|---|---|---|"]
    for case_id, rs in by_case.items():
        failed = sorted({f"{c['check']}{' (' + c['detail'] + ')' if c['detail'] else ''}"
                         for r in rs for c in r["checks"] if not c["ok"]})
        lines.append(f"| {case_id} | {rs[0]['kind']} | {sum(r['passed'] for r in rs)}/{len(rs)} | "
                     f"{'; '.join(failed).replace('|', '/') or '-'} |")
    lines += ["", "## Replies", ""]
    for r in runs:
        lines += [f"### {r['id']} ({'pass' if r['passed'] else 'FAIL'})", "",
                  f"Q: {r['question']}", "",
                  "Tools: " + (", ".join(f"{t['tool']}({json.dumps(t['args'])})" for t in r["tools"])
                               or "none"), "",
                  "Guardrails: " + ("; ".join(("ok: " if g["ok"] else "flag: ") + g["summary"]
                                              for g in r.get("guardrails", [])) or "none"), "",
                  "```", r.get("error") or r["reply"], "```", ""]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--model", help="provider:model, as in the model picker")
    parser.add_argument("--kind", action="append", choices=KINDS)
    parser.add_argument("--case", action="append", help="case id; repeat for several")
    parser.add_argument("--trials", type=int, default=1, help="runs per case")
    parser.add_argument("--pause", type=float, default=0,
                        help="seconds to wait between runs, for free-tier rate limits")
    parser.add_argument("-v", "--verbose", action="store_true", help="print every reply")
    args = parser.parse_args()

    available = [m["id"] for m in agent.models()]
    if not available:
        print("No model API key is set in .env.")
        return 2
    model = args.model or available[0]
    if model not in available:
        print(f"{model} is not available. Choose one of: {', '.join(available)}")
        return 2
    cases = [c for c in CASES if (not args.kind or c.kind in args.kind)
             and (not args.case or c.id in args.case)]
    if not cases:
        print("No case matches.")
        return 2

    today = date.today()
    print(f"{len(cases)} cases x {args.trials} on {model}\n")
    runs = []
    for case in cases:
        for _ in range(args.trials):
            if runs and args.pause:
                time.sleep(args.pause)
            r = run_case(case, model, today)
            runs.append(r)
            mark = "PASS" if r["passed"] else "SKIP" if r.get("provider_error") else "FAIL"
            print(f"{mark}  {r['kind']:<11} {r['id']:<24} {len(r['tools'])} tools  {r['seconds']:>5.1f}s")
            for c in r["checks"]:
                if not c["ok"]:
                    print(f"        x {c['check']} {c['detail']}")
            if args.verbose:
                print("        " + (r.get("error") or r["reply"]).replace("\n", "\n        "))

    RESULTS.mkdir(exist_ok=True)
    stem = RESULTS / f"{datetime.now():%Y%m%d-%H%M%S}-{model.replace(':', '_')}"
    json_file, md_file = Path(f"{stem}.json"), Path(f"{stem}.md")
    json_file.write_text(json.dumps(
        {"model": model, "date": today.isoformat(), "trials": args.trials, "runs": runs}, indent=1))
    md_file.write_text(report(model, runs, args.trials))
    graded = [r for r in runs if not r.get("provider_error")]
    passed = sum(r["passed"] for r in graded)
    skipped = f", {len(runs) - len(graded)} skipped (provider error)" if len(graded) < len(runs) else ""
    print(f"\n{passed}/{len(graded)} passed{skipped}. Report: {md_file}")
    return 0 if passed == len(graded) else 1


if __name__ == "__main__":
    sys.exit(main())
