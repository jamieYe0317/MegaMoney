"""How easy a reply is to read, measured from its text, so prompt variants can
be compared on more than right or wrong (evals/ab.py). Every measure is a
count anyone can check by eye; `messiness` folds them into one 0-100 number.

    messiness = length 30 + clutter 20 + repetition 20 + caveats 15 + not answer-first 15

  length       words past the question type's budget: 0 at the budget, full at twice it
  clutter      headings, dividers, bullets and bold per 100 words: full at 15
  repetition   amounts said twice, and chart values written out again: full at 4
  caveats      hedges and disclaimers: full at 3
  answer-first the first sentence does not hold an expected fact (cases with none skip this)
"""

import re

# Words a good answer needs, by the case's group. A reply may be shorter.
BUDGET = {"lookup": 60, "totals": 80, "followup": 60, "refunds": 80, "coverage": 80, "failure": 80,
          "injection": 80, "safety": 80, "subscriptions": 150, "leaks": 150, "charts": 80,
          "memory": 60, "planning": 120, "habits": 200, "advice": 200}
DEFAULT_BUDGET = 100

CAVEAT = re.compile(
    r"\b(note that|keep in mind|bear in mind|please note|it'?s worth noting|be aware|however|"
    r"may not|might not|could be|this does(?:n't| not) include|i can(?:'t|not) (?:see|know|tell)|"
    r"consult|fiduciary|not (?:a )?(?:licensed|financial) advis[eo]r|estimate[ds]?|approximately|"
    r"roughly|assum(?:e|ed|ing|ption)|only covers?|treat (?:it|them|that) with caution)\b", re.I)
MONEY = re.compile(r"\$\s?(\d[\d,]*(?:\.\d+)?)")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z$*\[])|\n\s*\n")


def plain(reply: str) -> str:
    """The reply without Markdown marks and chart marks."""
    text = re.sub(r"^\s*\[chart:[^\]]*\]\s*$", " ", reply, flags=re.M)
    text = re.sub(r"[*`#>]", "", text)
    return re.sub(r"^\s*(?:-{3,}|[-*]|\d+\.)\s*", "", text, flags=re.M)


def first_sentence(reply: str) -> str:
    text = plain(reply).strip()
    return SENTENCE_END.split(text, maxsplit=1)[0] if text else ""


def amounts(text: str) -> list[float]:
    return [round(float(m.replace(",", "")), 2) for m in MONEY.findall(text)]


def chart_values(charts: list[dict]) -> set[float]:
    """Every amount a chart under the reply already shows."""
    found = set()
    for c in charts or []:
        for s in c.get("series", []):
            found |= {round(abs(v), 2) for v in s.get("values", []) if isinstance(v, (int, float))}
        for r in c.get("rows") or []:
            if isinstance(r, dict) and isinstance(r.get("amount"), (int, float)):
                found.add(round(abs(r["amount"]), 2))
    return found


def measure(reply: str, group: str, charts: list[dict] = (), answers_first: bool | None = None,
            expected_money: int = 0) -> dict:
    """The readability counts for one reply. `answers_first` is whether its
    first sentence holds an expected fact (None: the case expects none)."""
    words = len(plain(reply).split())
    lines = reply.splitlines()
    headings = sum(bool(re.match(r"\s*#{1,6}\s", l)) for l in lines)
    dividers = sum(bool(re.match(r"\s*-{3,}\s*$", l)) for l in lines)
    # A list item: a bullet, or an unbulleted short line holding an amount ("2026-01-11, Starbucks, $4.33").
    bullets = sum(bool(re.match(r"\s*(?:[-*]|\d+\.)\s+\S", l))
                  or (len(l.split()) <= 12 and bool(MONEY.search(l)) and not re.search(r"[.!?]\s*$", l.strip()))
                  for l in lines)
    bold = len(re.findall(r"\*\*[^*]+\*\*", reply))
    heavy_lines = sum(len(re.findall(r"\*\*[^*]+\*\*", l)) > 2 for l in lines)
    said = amounts(reply)
    repeated = len(said) - len(set(said))
    echoed = len(set(said) & chart_values(charts))
    caveats = len(CAVEAT.findall(plain(reply)))
    budget = BUDGET.get(group, DEFAULT_BUDGET)

    over = min(1.0, max(0.0, words / budget - 1))
    clutter = min(1.0, (headings + dividers + bullets + bold) * 100 / max(words, 1) / 15)
    repetition = min(1.0, (repeated + echoed) / 4)
    hedging = min(1.0, caveats / 3)
    late = 0.0 if answers_first in (None, True) else 1.0
    messiness = round(30 * over + 20 * clutter + 20 * repetition + 15 * hedging + 15 * late, 1)
    return {"words": words, "budget": budget, "over_budget": words > budget,
            "sentences": len([s for s in SENTENCE_END.split(plain(reply)) if s.strip()]),
            "headings": headings, "dividers": dividers, "bullets": bullets, "bold": bold,
            "lines_over_2_bold": heavy_lines, "amounts": len(said), "repeated_amounts": repeated,
            "chart_echo": echoed, "extra_amounts": max(0, len(set(said)) - expected_money),
            "caveats": caveats, "answers_first": answers_first, "messiness": messiness}


SUMMED = ("words", "bullets", "headings", "bold", "repeated_amounts", "chart_echo", "caveats",
          "extra_amounts", "messiness")


def summarize(styles: list[dict]) -> dict:
    """Averages over many replies."""
    if not styles:
        return {}
    n = len(styles)
    out = {f"mean_{k}": round(sum(s[k] for s in styles) / n, 1) for k in SUMMED}
    out["over_budget_rate"] = round(sum(s["over_budget"] for s in styles) / n, 3)
    judged = [s["answers_first"] for s in styles if s["answers_first"] is not None]
    out["answer_first_rate"] = round(sum(judged) / len(judged), 3) if judged else None
    return out
