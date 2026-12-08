"""Compare prompt variants (src/routing.py) run on the same questions: a table
of machine scores, and a page where a person judges the answers blind.

    python evals/run.py --model gemini:gemini-3.5-flash --variant current
    python evals/run.py --model gemini:gemini-3.5-flash --variant A
    python evals/run.py --model gemini:gemini-3.5-flash --variant AB
    python evals/ab.py --latest                  # the newest saved run of each variant
    python evals/ab.py RUN1.json RUN2.json ...   # or name the runs

Writes evals/results/ab-<time>.md (the scores) and evals/review/ab-<time>.html
(open it in a browser: one question at a time, the answers side by side in a
shuffled order, pick the best and flag problems, then reveal which was which).
"""

import json
import random
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).parent
RESULTS = HERE / "results"
REVIEW = HERE / "review"
ORDER = {"current": 0, "A": 1, "AB": 2}
NAMES = {"current": "Current (everything, every time)", "A": "A (router)",
         "AB": "A+B (router + tool guides)"}

# (label, key in summary or summary["style"], format, better)
ROWS = [
    ("Correct: cases passed", "pass_rate", "pct", "high"),
    ("Correct: mean check score", "mean_score", "num", "high"),
    ("Messiness (0-100)", "style.mean_messiness", "num", "low"),
    ("Words per answer", "style.mean_words", "num", "low"),
    ("Answers over length budget", "style.over_budget_rate", "pct", "low"),
    ("Answer in first sentence", "style.answer_first_rate", "pct", "high"),
    ("List items per answer", "style.mean_bullets", "num", "low"),
    ("Headings per answer", "style.mean_headings", "num", "low"),
    ("Bold phrases per answer", "style.mean_bold", "num", "low"),
    ("Amounts said twice", "style.mean_repeated_amounts", "num", "low"),
    ("Chart values repeated in text", "style.mean_chart_echo", "num", "low"),
    ("Caveats and hedges", "style.mean_caveats", "num", "low"),
    ("Amounts beyond those needed", "style.mean_extra_amounts", "num", "low"),
    ("Router picked the needed sections", "route_ok_rate", "pct", "high"),
    ("Prompt sections sent (of 4)", "mean_sections", "num", "low"),
    ("System prompt words", "mean_system_words", "int", "low"),
    ("Seconds per answer", "mean_seconds", "num", "low"),
]


def get(summary: dict, key: str):
    node = summary
    for part in key.split("."):
        node = (node or {}).get(part)
    return node


def fmt(value, kind: str) -> str:
    if value is None:
        return "-"
    return f"{value:.0%}" if kind == "pct" else f"{value:,.0f}" if kind == "int" else f"{value:g}"


def latest() -> list[Path]:
    newest = {}
    for path in sorted(RESULTS.glob("*.json")):
        run = json.loads(path.read_text())
        newest[run.get("variant", "current")] = path
    return [newest[v] for v in sorted(newest, key=lambda v: ORDER.get(v, 9))]


def table(runs: list[dict]) -> str:
    head = "| | " + " | ".join(NAMES.get(r.get("variant", "current"), r.get("variant")) for r in runs) + " |"
    lines = [head, "|---" * (len(runs) + 1) + "|"]
    for label, key, kind, better in ROWS:
        values = [get(r["summary"], key) for r in runs]
        known = [v for v in values if v is not None]
        best = (max if better == "high" else min)(known) if len(known) > 1 and len(set(known)) > 1 else None
        cells = [f"**{fmt(v, kind)}**" if v is not None and v == best else fmt(v, kind) for v in values]
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def per_case(runs: list[dict]) -> list[dict]:
    """Each question with every variant's answer, for the review page."""
    ids = list(dict.fromkeys(x["id"] for r in runs for x in r["runs"]))
    out = []
    for case in ids:
        answers = []
        for r in runs:
            mine = next((x for x in r["runs"] if x["id"] == case), None)
            if mine:
                answers.append({"variant": r.get("variant", "current"), "reply": mine["reply"],
                                "charts": mine.get("charts") or [], "passed": mine["passed"],
                                "missing": mine.get("missing", []), "forbidden": mine.get("forbidden", []),
                                "blocked": mine.get("blocked", False), "error": mine.get("error", ""),
                                "route": mine.get("route"), "route_ok": mine.get("route_ok"),
                                "tools": [t["tool"] for t in mine.get("tools", [])],
                                "style": mine.get("style", {})})
        first = next(x for r in runs for x in r["runs"] if x["id"] == case)
        same = len({a["reply"] for a in answers}) == 1
        out.append({"id": case, "group": first["group"], "ask": first["ask"], "answers": answers,
                    "reviewable": len(answers) > 1 and not same and not any(a["blocked"] or a["error"] for a in answers)})
    return out


def page(runs: list[dict], cases: list[dict], markdown_table: str, stamp: str) -> str:
    rng = random.Random(stamp)
    review = [c for c in cases if c["reviewable"]]
    rng.shuffle(review)

    # The questions whose answers differ most come first, so a short session sees them.
    def spread(c):
        ms = [a["style"].get("messiness", 0) for a in c["answers"]]
        words = [a["style"].get("words", 0) for a in c["answers"]]
        return (max(ms) - min(ms)) + (max(words) - min(words)) / 10
    review.sort(key=spread, reverse=True)
    for c in review:
        rng.shuffle(c["answers"])
    data = {"id": f"ab-{stamp}", "names": NAMES, "model": runs[0].get("model", ""),
            "rows": [{"label": label, "kind": kind, "better": better,
                      "values": [get(r["summary"], key) for r in runs]} for label, key, kind, better in ROWS],
            "variants": [r.get("variant", "current") for r in runs],
            "review": review, "all": cases}
    blob = json.dumps(data).replace("</", "<\\/")
    return ((HERE / "review_template.html").read_text()
            .replace("/*STYLE*/", (HERE / "review.css").read_text())
            .replace("/*RENDER*/", (HERE / "render.js").read_text()).replace("/*DATA*/null", blob))


def main(args: list[str]) -> None:
    paths = latest() if args[:1] == ["--latest"] or not args else [Path(a) for a in args]
    if len(paths) < 2:
        sys.exit("Need at least two saved runs with different variants. " + __doc__)
    pairs = sorted(((json.loads(p.read_text()), p) for p in paths),
                   key=lambda rp: ORDER.get(rp[0].get("variant", "current"), 9))
    runs, paths = [r for r, _ in pairs], [p for _, p in pairs]
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    md = table(runs)
    print("Runs:\n" + "\n".join(f"  {r.get('variant', 'current'):8} {p.name}" for r, p in zip(runs, paths)) + "\n")
    print(md)
    cases = per_case(runs)
    report = RESULTS / f"ab-{stamp}.md"
    report.write_text(f"# Prompt variants, {runs[0].get('model', '')}\n\n"
                      + "\n".join(f"- {r.get('variant', 'current')}: {p.name}" for r, p in zip(runs, paths))
                      + "\n\n" + md + "\n\nBold marks the best value in each row. Messiness is defined in "
                      "evals/style.py.\n")
    REVIEW.mkdir(exist_ok=True)
    html = REVIEW / f"ab-{stamp}.html"
    html.write_text(page(runs, cases, md, stamp))
    print(f"\n{sum(c['reviewable'] for c in cases)} questions to review blind")
    print(f"saved {report.relative_to(HERE.parent)}\nsaved {html.relative_to(HERE.parent)}")


if __name__ == "__main__":
    main(sys.argv[1:])
