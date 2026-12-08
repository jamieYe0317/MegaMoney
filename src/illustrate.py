"""Illustrate an answer. Once the agent has replied, this picks what in its
tool results is worth drawing and hands the page chart specs, so an answer
about money comes with a picture without the user asking for one.

It runs in three steps:

  1. collect  every tool result of the turn becomes item sets in one shape:
              labels, values, and whether the labels are names or months
  2. match    each set is cut down to the items the answer actually talks
              about (its name or its amount appears in the reply), so the
              drawing shows what the text says and not everything a tool
              returned
  3. place    the agent's reply marks where a picture belongs, on a line of
              its own: [chart: tool_name] (the system prompt says how to
              layer text and pictures). Each mark gets a set from that tool,
              the one the text around the mark uses most.
     choose   a reply with no marks: which sets to draw, and whether on one
              chart or apart. One set needs no decision. With several, the
              model is asked once and its pick is checked; any failure falls
              back to the set the answer leans on most. Each chart then goes
              after the paragraph that uses it most.

Every chart says where it goes: "after" is an offset into the reply with the
marks taken out. Every number drawn is copied from a tool result. The model
only ever names which sets to draw: it is never shown a way to write a number
here.
"""

import json
import logging
import re
from collections import defaultdict
from datetime import date

from . import guardrails, prompts

log = logging.getLogger("megamoney.illustrate")

MAX_CHARTS = 2
MAX_ITEMS = 10        # bars in a chart of names
MAX_SLICES = 6        # parts in a donut; more than this reads better as bars
MAX_POINTS_AS_BARS = 13
MIN_SHARE = 0.005     # an "Other" part smaller than this is not worth a slice
MIN_BUBBLES = 3       # fewer merchants than this read better as bars


# ---- 1. Collect ---------------------------------------------------------------

def _set(source, title, axis, labels, series, total=None, whole=False, form=None) -> dict:
    return {"source": source, "title": title, "axis": axis, "labels": list(labels),
            "series": series, "total": total, "whole": whole, "form": form}


def _unique(labels: list[str], amounts: list[float]) -> list[str]:
    """Labels that repeat (two plans at one merchant) get their amount added."""
    seen = defaultdict(int)
    for label in labels:
        seen[label] += 1
    return [f"{label} ${amount:,.2f}" if seen[label] > 1 else label
            for label, amount in zip(labels, amounts)]


def _from_search(args: dict, r: dict) -> list[dict]:
    found = []
    what = ", ".join(args.get("terms") or []) or (args.get("category") or "").lower().replace("_", " ")
    spent = [m for m in r.get("by_merchant", []) if m["net_out"] > 0]
    if len(spent) >= 2:
        found.append(_set("search_transactions", f"By merchant{f' · {what}' if what else ''}", "name",
                          [m["merchant"] for m in spent],
                          [{"name": "Spent", "values": [m["net_out"] for m in spent]}],
                          total=r.get("total_out"), form="bubble"))
    rows = [t for t in r.get("transactions", []) if t["direction"] == "out"]
    if rows and r.get("shown") == r.get("count"):      # every match is here, so months add up
        months = defaultdict(float)
        for t in rows:
            months[t["date"][:7]] += t["amount"]
        labels = sorted(months)
        found.append(_set("search_transactions", f"By month{f' · {what}' if what else ''}", "time", labels,
                          [{"name": "Spent", "values": [round(months[m], 2) for m in labels]}],
                          total=r.get("total_out")))
    if rows and (args.get("sort") == "largest" or len(rows) <= MAX_ITEMS):
        labels = [f"{t['merchant']} · {t['date']}" for t in rows]
        found.append(_set("search_transactions", f"The charges{f' · {what}' if what else ''}", "name", labels,
                          [{"name": "Amount", "values": [t["amount"] for t in rows]}]))
    return found


def _from_summary(args: dict, r: dict) -> list[dict]:
    by = args.get("group_by") or "category"
    groups = r.get("groups", [])
    span = f"{r.get('start_date')} to {r.get('end_date')}"
    if by == "month":
        groups = sorted(groups, key=lambda g: g["group"])
    return [_set("spending_summary", f"Spending by {by} · {span}", "time" if by == "month" else "name",
                 [g["group"] for g in groups], [{"name": "Spent", "values": [g["total"] for g in groups]}],
                 total=r.get("spending_total"), whole=by != "month",
                 form="bubble" if by == "merchant" else None)]


def _from_recurring(args: dict, r: dict) -> list[dict]:
    rows = r.get("recurring", [])
    # A monthly charge is drawn at the amount charged, which is the figure an
    # answer quotes; other cadences at what they come to in a month.
    return [_set("recurring_charges", "What repeats, per month", "name",
                 _unique([c["merchant"] for c in rows], [c["amount"] for c in rows]),
                 [{"name": "A month", "values": [c["amount"] if c["cadence"] == "monthly" else c["monthly_cost"]
                                                 for c in rows]}],
                 total=r.get("monthly_total_active"))]


def _from_cash_flow(args: dict, r: dict) -> list[dict]:
    months = r.get("months", [])
    return [_set("cash_flow", "Money in and out by month", "time", [m["month"] for m in months],
                 [{"name": "Income", "values": [m["income"] for m in months]},
                  {"name": "Spending", "values": [m["spending"] for m in months]}],
                 total=r.get("total_spending"))]


def _from_habits(args: dict, r: dict) -> list[dict]:
    flags = [f for f in r.get("flags", []) if f.get("yearly_cost")]
    return [_set("spending_habits", "What each habit costs a year", "name", [f["flag"] for f in flags],
                 [{"name": "A year", "values": [f["yearly_cost"] for f in flags]}])]


def _from_bills(args: dict, r: dict) -> list[dict]:
    bills = r.get("bills", [])
    return [_set("upcoming_bills", f"Bills due by {r.get('to')}", "name",
                 [f"{b['merchant']} · {b['date']}" for b in bills],
                 [{"name": "Due", "values": [b["amount"] for b in bills]}], total=r.get("total"))]


def _from_budgets(args: dict, r: dict) -> list[dict]:
    lines = r.get("budgets", [])
    return [_set("budget_status", f"Budgets · {r.get('month')}", "name", [b["name"] for b in lines],
                 [{"name": "Spent", "values": [b["spent"] for b in lines]},
                  {"name": "Limit", "values": [b["limit"] for b in lines]}], form="progress")]


COLLECTORS = {"search_transactions": _from_search, "spending_summary": _from_summary,
              "recurring_charges": _from_recurring, "cash_flow": _from_cash_flow,
              "spending_habits": _from_habits, "upcoming_bills": _from_bills,
              "budget_status": _from_budgets}


def collect(looked: list[tuple[str, dict, dict]]) -> list[dict]:
    """Item sets from the turn's tool calls, given as (tool, args, result)."""
    sets = []
    for name, args, result in looked:
        if name not in COLLECTORS or "error" in result:
            continue
        try:
            sets += [s for s in COLLECTORS[name](args or {}, result) if s["labels"]]
        except (KeyError, TypeError, ValueError):   # an odd result is not drawn
            log.warning("Could not read a %s result for a chart", name)
    return sets


# ---- 2. Match -----------------------------------------------------------------

def _words(text: str) -> str:
    """Lower-case words with single spaces around each, so " name " finds whole words."""
    return " " + re.sub(r"[^a-z0-9]+", " ", text.lower()).strip() + " "


def _named(label: str, reply: str) -> bool:
    """Is this label in the reply? A month counts by its number or its name;
    anything else by its own words, the date after a "·" left off."""
    if re.fullmatch(r"\d{4}-\d{2}", label):
        month = date(int(label[:4]), int(label[5:]), 1).strftime("%B").lower()
        return f" {label[:4]} {label[5:]} " in reply or f" {month} " in reply
    name = _words(label.split(" · ")[0]).strip()
    return len(name) >= 3 and f" {name} " in reply


def _said(item_set: dict, text: str) -> list[int]:
    """The items of a set that the text names or quotes the amount of."""
    words, amounts = _words(text), {round(a, 2) for a in guardrails.amounts(text)}
    return [i for i, label in enumerate(item_set["labels"])
            if _named(label, words) or any(round(abs(s["values"][i]), 2) in amounts for s in item_set["series"])]


LEFT_OUT = re.compile(r"\b(?:left|leave|leaving) (?:\S+ ){0,6}?out\b|\bexclud|\bnot (?:count|includ)", re.I)


def _counted(reply: str) -> str:
    """The reply without the sentences that say what was left out: an item
    named only there ("I left out your rent") is not what the answer shows."""
    return " ".join(s for s in re.split(r"(?<=[.!?])\s+|\n+", reply) if not LEFT_OUT.search(s))


def match(item_set: dict, reply: str) -> dict | None:
    """The set cut down to what the reply talks about, with a score for how
    much the reply leans on it. None when the reply does not use it, or when
    there is nothing in it worth drawing."""
    amounts = {round(a, 2) for a in guardrails.amounts(reply)}
    labels, series = item_set["labels"], item_set["series"]
    said = _said(item_set, _counted(reply))
    total_said = item_set["total"] is not None and round(item_set["total"], 2) in amounts
    score = len(said) + 2 * total_said

    if item_set["axis"] == "time" or item_set["form"] == "progress":
        keep = list(range(len(labels)))            # a run of months is drawn whole
        enough = (len(labels) >= 3 or item_set["form"] == "progress") and score >= 1
    elif len(said) >= 2:
        keep, enough = said, True
    else:
        keep, enough = list(range(len(labels))), total_said and len(labels) >= 2
    if not enough:
        return None

    first = series[0]["values"]
    if item_set["axis"] == "name" and item_set["form"] != "progress":
        keep = sorted(keep, key=lambda i: -abs(first[i]))[:MAX_ITEMS]
    out = dict(item_set, labels=[labels[i] for i in keep], score=score, full=item_set,
               series=[{"name": s["name"], "values": [s["values"][i] for i in keep]} for s in series])
    if len({round(v, 2) for s in out["series"] for v in s["values"]}) < 2:
        return None                                # eleven equal rent payments say nothing as bars
    if item_set["whole"] and item_set["total"]:
        rest = round(item_set["total"] - sum(out["series"][0]["values"]), 2)
        if rest > MIN_SHARE * item_set["total"]:   # the parts shown must still add up to the whole
            out["labels"].append("Other")
            out["series"][0]["values"].append(rest)
    return out


# ---- 3. Place, or choose ------------------------------------------------------

MARK = re.compile(r"[ \t]*\[chart(?:\s*:\s*([^\]\n]*))?\][ \t]*", re.I)


def layout(reply: str) -> tuple[str, list[tuple[int, str]]]:
    """The reply without its chart marks, and the marks: where each stood (an
    offset into the returned text) and the tool it named ("" if none)."""
    pieces = MARK.split(reply)          # text, tool, text, tool, ..., text
    text, marks = pieces[0].strip(), []
    for tool, piece in zip(pieces[1::2], pieces[2::2]):
        marks.append((len(text), re.sub(r"\W+", "_", (tool or "").strip().lower())))
        if piece.strip():
            text = f"{text}\n\n{piece.strip()}" if text else piece.strip()
    return text, marks


def marked(text: str, charts: list[dict]) -> str:
    """A stored reply with its marks put back where its charts stand."""
    spots = sorted((c["after"], c.get("source", "")) for c in charts if "after" in c)
    for at, tool in reversed(spots):
        mark = f"[chart: {tool}]" if tool else "[chart]"
        text = "\n\n".join(filter(None, [text[:at].rstrip(), mark, text[at:].lstrip()]))
    return text


def place(options: list[dict], reply: str, marks: list[tuple[int, str]]) -> list[tuple[int, dict]]:
    """The set to draw at each mark, as (offset, set). A mark gets a set from
    the tool it names when there is one, else from any; among those, the set
    the text before the mark uses most. Only the items that text and the
    paragraph after the mark name are drawn: something the answer mentions
    further on ("rent is not a subscription") stays out of the picture. A
    mark with nothing left to draw is dropped."""
    edges = [0] + [at for at, _ in marks]
    placed, free = [], list(options)
    for n, (at, tool) in enumerate(marks):
        if not free or len(placed) == MAX_CHARTS:
            break
        before = reply[edges[n]:at]
        around = before + "\n\n" + reply[at:].strip().split("\n\n")[0]
        pool = [o for o in free if o["source"] == tool] or free
        best = max(pool, key=lambda o: (len(_said(o, before)), len(_said(o, around)), o["score"]))
        free = [o for o in free if o is not best]
        placed.append((at, match(best["full"], around) or best))
    return placed


def fits(sets: list[dict], reply: str) -> int:
    """Where a chart goes in a reply that marked no place: after the paragraph
    that uses its items most (the first of them, if several do)."""
    best, at, end = 0, len(reply), 0
    for paragraph in reply.split("\n\n"):
        end += len(paragraph)
        used = sum(len(_said(s, paragraph)) for s in sets)
        if used > best:
            best, at = used, end
        end += 2
    return at

CHOOSE_SYSTEM = prompts.load("illustrate/choose")


def _choose_prompt(question: str, reply: str, options: dict[str, dict]) -> str:
    lines = [f"Question: {question}", "", f"Answer: {reply[:1500]}", "", "Data sets:"]
    for key, s in options.items():
        labels = ", ".join(s["labels"][:8]) + (f" and {len(s['labels']) - 8} more" if len(s["labels"]) > 8 else "")
        kind = "months" if s["axis"] == "time" else "names"
        lines.append(f"- id {key}: \"{s['title']}\" ({kind}; {', '.join(x['name'] for x in s['series'])}): {labels}")
    return "\n".join(lines)


def _json_object(text: str) -> dict:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("no JSON object in the reply")
    return json.loads(text[start:end + 1])


def choose(question: str, reply: str, options: list[dict], ask=None) -> tuple[list[list[dict]], str]:
    """Group the matched sets into charts: a list of charts, each a list of
    the sets drawn on it, and who decided ("rule" or "model")."""
    if not options:
        return [], "rule"
    ranked = sorted(options, key=lambda s: -s["score"])
    fallback = [[ranked[0]]]
    if len(options) == 1 or ask is None:
        return fallback, "rule"
    keyed = {chr(ord("a") + i): s for i, s in enumerate(ranked)}
    try:
        picked = _json_object(ask(CHOOSE_SYSTEM, _choose_prompt(question, reply, keyed))).get("charts")
        if not isinstance(picked, list):
            raise ValueError("no list of charts in the reply")
    except Exception as error:   # no key, a rate limit, bad JSON: draw the obvious one
        log.warning("Choosing what to illustrate failed, drawing the top set: %s", error)
        return fallback, "rule"
    charts, used = [], set()
    for group in picked:
        ids = [i for i in (group if isinstance(group, list) else [group])
               if isinstance(i, str) and i in keyed and i not in used]
        if not ids:
            continue
        used.update(ids)
        together = [keyed[i] for i in ids]
        # Sets share a chart only when all are by month; otherwise each gets its own.
        charts += [together] if all(s["axis"] == "time" and s["form"] is None for s in together) \
            else [[s] for s in together]
    return charts[:MAX_CHARTS], "model"


# ---- Chart specs ----------------------------------------------------------------

def _spec(sets: list[dict], logos: dict | None = None) -> dict:
    """One chart spec, in the shape static/index.html draws (see planning.chart).
    Merchants are drawn as bubbles, each with its logo where `logos` has one."""
    first = sets[0]
    if len(sets) == 1:
        labels, series, title = first["labels"], first["series"], first["title"]
    else:                                   # months from every set, side by side
        labels = sorted({label for s in sets for label in s["labels"]})
        series = [{"name": f"{s['title'].split(' · ')[-1]}" if len(s["series"]) == 1 else x["name"],
                   "values": [dict(zip(s["labels"], x["values"])).get(label, 0) for label in labels]}
                  for s in sets for x in s["series"]]
        title = "By month"
    form = first["form"]
    if form == "bubble":
        named = [i for i, label in enumerate(labels) if label != "Other"]   # a bubble is one merchant
        if len(named) >= MIN_BUBBLES:
            labels = [labels[i] for i in named]
            series = [dict(x, values=[x["values"][i] for i in named]) for x in series]
        else:
            form = None
    if form:
        pass
    elif first["axis"] == "time":
        form = "bar" if len(labels) <= MAX_POINTS_AS_BARS and len(series) <= 2 else "line"
    else:
        form = "donut" if first["whole"] and 2 <= len(labels) <= MAX_SLICES else "hbar"
    spec = {"type": form, "title": title, "labels": labels, "series": series,
            "kind": "illustration", "unit": "USD", "source": first["source"]}
    if form == "bubble":
        spec["logos"] = [(logos or {}).get(label, "") for label in labels]
    return spec


def _same(a: dict, b: dict) -> bool:
    return a["axis"] == b["axis"] and set(a["labels"]) == set(b["labels"])


def illustrate(question: str, reply: str, looked: list[tuple[str, dict, dict]], ask=None,
               marks: list[tuple[int, str]] = (), logos: dict | None = None) -> dict:
    """Chart specs for an answer, and a line on how they were chosen.
    `reply` and `marks` come from layout(); `looked` is the turn's tool calls
    as (tool, args, result); `ask`, if given, sends (system, prompt) to the
    model and returns its text; `logos` is merchant name -> logo address. Never raises: an answer with nothing to draw,
    or any failure, gives no charts."""
    try:
        options = []
        for candidate in filter(None, (match(s, reply) for s in collect(looked))):
            twin = next((o for o in options if _same(o, candidate)), None)
            if twin is None:
                options.append(candidate)
            elif candidate["score"] > twin["score"]:   # two tools returned the same items
                options[options.index(twin)] = candidate
        if marks:
            by = "marks"
            charts = [dict(_spec([s], logos), after=at) for at, s in place(options, reply, list(marks))]
        else:
            groups, by = choose(question, reply, options, ask)
            charts = [dict(_spec(group, logos), after=fits(group, reply)) for group in groups]
            charts.sort(key=lambda c: c["after"])
    except Exception:
        log.exception("Illustrating the answer failed")
        return {"charts": [], "summary": ""}
    if not charts:
        return {"charts": [], "summary": ""}
    titles = ", ".join(f"\"{c['title']}\"" for c in charts)
    how = "placed where the answer marked" if by == "marks" else \
          "the only data set the answer uses" if len(options) == 1 else \
          f"picked from {len(options)} data sets by {'the model' if by == 'model' else 'how much the answer uses each'}"
    return {"charts": charts, "summary": f"Drew {titles}: {how}"}
