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
              its own: [chart: tool_name], or [chart: tool_name: item, item]
              to say which items belong in it (the system prompt says how to
              layer text and pictures). Each mark gets a set from that tool:
              the one holding the items it names, or the one the text around
              the mark uses most.
     choose   a reply with no marks: which sets to draw, and whether on one
              chart or apart. One set needs no decision. With several, the
              model is asked once and its pick is checked; any failure falls
              back to the set the answer leans on most. Each chart then goes
              after the paragraph that uses it most.

  4. form     how each chart is drawn. The data decides which forms fit (a
              ring only for the parts of a total, bubbles only for merchants,
              columns only along time). Where several fit, the model is asked
              once which one suits the question; its pick is checked against
              the fitting forms, and any failure gives the first of them.
  5. unlist   a chart shows each of its items with its name and amount (a
              charge with its date too), so a line of the reply that only
              repeats one of them is taken out: the page shows it once.

Every chart says where it goes: "after" is an offset into the reply with the
marks taken out (and, after step 5, the repeated lines too). Every number
drawn is copied from a tool result. The model only ever names which sets to
draw and in which form: it is never shown a way to write a number here.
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
FORM_NAMES = {"hbar": "bars", "bar": "columns", "line": "a line", "donut": "a ring", "bubble": "bubbles",
              "progress": "meters"}


# ---- 1. Collect ---------------------------------------------------------------

def _set(source, title, axis, labels, series, total=None, whole=False, form=None, rows=None,
         merchants=False, share=False) -> dict:
    """`form` is the form to draw the set in when it fits (see _forms); `rows`, for a set whose
    items are single charges: each item's date, amount and merchant; `merchants`: the labels are
    merchant names; `share`: the set is one part of `total`, drawn against the rest."""
    return {"source": source, "title": title, "axis": axis, "labels": list(labels),
            "series": series, "total": total, "whole": whole or share, "form": form, "rows": rows,
            "merchants": merchants or form == "bubble", "share": share}


def _day(iso: str) -> str:
    """A date as a chart label writes it: "Dec 2"."""
    try:
        d = date.fromisoformat(iso)
    except (TypeError, ValueError):
        return str(iso)
    return f"{d:%b} {d.day}"


def _charges(rows: list[dict]) -> tuple[list[str], list[dict]]:
    """Labels for single charges, and what each one is."""
    return ([f"{t['merchant']} · {_day(t['date'])}" for t in rows],
            [{"date": t["date"], "amount": t["amount"], "merchant": t["merchant"]} for t in rows])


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
        labels, charges = _charges(rows)
        found.append(_set("search_transactions", f"The charges{f' · {what}' if what else ''}", "name", labels,
                          [{"name": "Amount", "values": [t["amount"] for t in rows]}], rows=charges,
                          form="hbar" if args.get("sort") == "largest" else None))
    part, everything = r.get("spending_matched") or 0, r.get("spending_total") or 0
    if what and MIN_SHARE * everything < part < (1 - MIN_SHARE) * everything:
        found.append(_set("search_transactions", f"Share of all spending · {what}", "name",
                          [what[:1].upper() + what[1:]], [{"name": "Spent", "values": [part]}],
                          total=everything, share=True))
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
                 total=r.get("monthly_total_active"), merchants=True)]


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
    labels, charges = _charges(bills)
    return [_set("upcoming_bills", f"Bills due by {r.get('to')}", "name", labels,
                 [{"name": "Due", "values": [b["amount"] for b in bills]}], total=r.get("total"), rows=charges)]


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
        # "2025-12-09" is a day, and does not name the month 2025-12
        return bool(re.search(rf" {label[:4]} {label[5:]} (?!\d\d? )", reply)) or f" {month} " in reply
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


def match(item_set: dict, reply: str, asked: bool = False) -> dict | None:
    """The set cut down to what the reply talks about, with a score for how
    much the reply leans on it. None when the reply does not use it, or when
    there is nothing in it worth drawing. `asked`: the reply marked a place
    for a picture of this tool's result, so it is drawn even when the text
    names none of its items (the answer leaves them to the picture)."""
    amounts = {round(a, 2) for a in guardrails.amounts(reply)}
    labels, series = item_set["labels"], item_set["series"]
    said = _said(item_set, _counted(reply))
    total_said = item_set["total"] is not None and round(item_set["total"], 2) in amounts
    score = len(said) + 2 * total_said

    if item_set["share"]:                          # a part against the rest is what an answer
        keep, enough = [0], total_said             # that gives the total is about, and no other
    elif item_set["axis"] == "time" or item_set["form"] == "progress":
        keep = list(range(len(labels)))            # a run of months is drawn whole
        enough = (len(labels) >= 3 or item_set["form"] == "progress") and (score >= 1 or asked)
    elif len(said) >= 2:
        keep, enough = said, True
    else:
        keep, enough = list(range(len(labels))), (total_said or asked) and len(labels) >= 2
    if not enough:
        return None

    first = series[0]["values"]
    if item_set["axis"] == "name" and item_set["form"] != "progress":
        keep = sorted(keep, key=lambda i: -abs(first[i]))[:MAX_ITEMS]
    out = dict(item_set, labels=[labels[i] for i in keep], score=score, full=item_set,
               rows=[item_set["rows"][i] for i in keep] if item_set["rows"] else None,
               series=[{"name": s["name"], "values": [s["values"][i] for i in keep]} for s in series])
    if not item_set["share"] and len({round(v, 2) for s in out["series"] for v in s["values"]}) < 2:
        return None                                # eleven equal rent payments say nothing as bars
    if item_set["whole"] and item_set["total"]:
        rest = round(item_set["total"] - sum(out["series"][0]["values"]), 2)
        if rest > MIN_SHARE * item_set["total"]:   # the parts shown must still add up to the whole
            out["labels"].append("Other")
            out["series"][0]["values"].append(rest)
    return out


# ---- 3. Place, or choose ------------------------------------------------------

MARK = re.compile(r"[ \t]*\[chart(?:\s*:\s*([^\]\n]*))?\][ \t]*", re.I)


def layout(reply: str) -> tuple[str, list[tuple[int, str, str]]]:
    """The reply without its chart marks, and the marks: where each stood (an
    offset into the returned text), the tool it named and the items it named
    for the picture, as written ("" if none): [chart: tool: item, item]."""
    pieces = MARK.split(reply)          # text, mark, text, mark, ..., text
    text, marks = pieces[0].strip(), []
    for inside, piece in zip(pieces[1::2], pieces[2::2]):
        tool, names = (re.split(r"[:|]", inside or "", maxsplit=1) + [""])[:2]
        marks.append((len(text), re.sub(r"\W+", "_", tool.strip().lower()), names.strip()))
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


def place(options: list[dict], reply: str, marks: list[tuple[int, str, str]]) -> list[tuple[int, dict]]:
    """The set to draw at each mark, as (offset, set). A mark gets a set from
    the tool it names when there is one, else from any; among those, the set
    that holds the items the mark names, then the one the text before the
    mark uses most. What is drawn of it:
      - the items the mark names, when it names any: the answer says what
        belongs in the picture without writing it out for the reader;
      - else, for the parts of a total, the largest parts: a ring of only the
        parts the text happens to mention would hide the biggest in "Other";
      - else the items the text before the mark and the paragraph after it
        name: something the answer mentions further on ("rent is not a
        subscription") stays out of the picture.
    A mark with nothing left to draw is dropped."""
    edges = [0] + [at for at, *_ in marks]
    placed, free = [], list(options)
    for n, (at, tool, names) in enumerate(marks):
        if not free or len(placed) == MAX_CHARTS:
            break
        before = reply[edges[n]:at]
        around = before + "\n\n" + reply[at:].strip().split("\n\n")[0]
        pool = [o for o in free if o["source"] == tool] or free
        best = max(pool, key=lambda o: (len(_said(o["full"], names)) if names else 0,
                                        len(_said(o, before)), len(_said(o, around)), o["score"]))
        free = [o for o in free if o is not best]
        full = best["full"]
        named = match(full, names, True) if names and _said(full, names) else None
        placed.append((at, named or (match(full, "", True) if full["whole"] else match(full, around)) or best))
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



# ---- 5. Unlist ------------------------------------------------------------------

LIST_MARK = re.compile(r"^\s*(?:[-*\u2022\u2013]|\d+[.)])\s+")


def _shown(spec: dict, sets: list[dict]) -> list[dict]:
    """What a chart shows one by one: each item's label and amount, and for a
    single charge its date and merchant."""
    if len(spec["series"]) != 1:
        return []                       # two amounts an item: a line about it says more than one figure
    rows = sets[0]["rows"]
    if rows:
        return [{"label": r["merchant"], **r} for r in rows]
    return [{"label": label, "amount": value}
            for label, value in zip(spec["labels"], spec["series"][0]["values"]) if label != "Other"]


def _restated(line: str, items: list[dict]) -> bool:
    """Is this line only one drawn item over again: its name and its amount
    (for a charge its date and amount, perhaps its merchant), and at most a
    word or two more?"""
    amounts = {round(a, 2) for a in guardrails.amounts(line)}
    if len(amounts) != 1:
        return False
    for item in items:
        if round(abs(item["amount"]), 2) not in amounts:
            continue
        rest = re.sub(r"\$\s?[\d,]+(?:\.\d+)?", " ", LIST_MARK.sub("", line))
        if "date" in item:
            try:
                d = date.fromisoformat(item["date"])
            except (TypeError, ValueError):
                continue
            when = re.compile(rf"{item['date']}|\b{d:%b}[a-z]*\.? 0?{d.day}(?:st|nd|rd|th)?(?:,? {d.year})?\b"
                              rf"|\b0?{d.month}/0?{d.day}(?:/(?:20)?{d.year % 100})?\b", re.I)
            if not when.search(rest):
                continue
            rest = when.sub(" ", rest)
        elif not _named(item["label"], _words(rest)):
            continue
        said = _words(item["label"].split(" · ")[0])
        if re.fullmatch(r"\d{4}-\d{2}", item["label"]):     # a month is written by its name
            said = f" {date(int(item['label'][:4]), int(item['label'][5:]), 1):%B} ".lower()
        return len(_words(rest).replace(said, " ").split()) <= 2
    return False


def unlist(reply: str, drawn: list[tuple[int, list[dict]]]) -> tuple[str, list[int]]:
    """The reply without the lines that only repeat an item a chart shows, and
    where each chart now goes: the end of the paragraph it stood after.
    `drawn` is (offset, what the chart shows) per chart."""
    items = [item for _, shown in drawn for item in shown]
    places = [after for after, _ in drawn]
    if not items:
        return reply, places
    text, ends, at = "", [], 0          # ends: where each paragraph ended, before and after
    for n, piece in enumerate(re.split(r"(\n{2,})", reply)):
        at += len(piece)
        if n % 2:                       # the empty lines between two paragraphs
            continue
        kept = "\n".join(line for line in piece.split("\n") if not _restated(line, items))
        if kept.strip():
            text = f"{text}\n\n{kept}" if text else kept
        ends.append((at, len(text)))
    if not text:
        return reply, places
    return text, [max((new for old, new in ends if old <= after), default=0) for after in places]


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


# ---- 4. Form --------------------------------------------------------------------

FORM_SYSTEM = prompts.load("illustrate/form")


def _forms(sets: list[dict]) -> list[str]:
    """The forms this chart's data can honestly take, the one to use when nobody
    is asked first. A ring needs the parts of one total; bubbles need merchants;
    columns and lines need time; bars in a ranking fit any named items."""
    first = sets[0]
    if first["form"] == "progress":
        return ["progress"]
    if first["axis"] == "time":
        points = len({label for s in sets for label in s["labels"]})
        few = points <= MAX_POINTS_AS_BARS and sum(len(s["series"]) for s in sets) <= 2
        return ["bar", "line"] if few else ["line"]
    labels, values = first["labels"], first["series"][0]["values"]
    fits = ["hbar"]
    if first["rows"] and len({r["merchant"] for r in first["rows"]}) == 1:
        fits.insert(0, "bar")           # one merchant's charges, in date order
    if first["whole"] and first["total"] and len(labels) >= 2 and min(values) > 0:
        fits.insert(0 if len(labels) <= MAX_SLICES else 1, "donut")
    if first["merchants"] and sum(label != "Other" for label in labels) >= MIN_BUBBLES:
        fits.append("bubble")
    if first["form"] in fits:           # the form the set was collected for goes first
        fits.insert(0, fits.pop(fits.index(first["form"])))
    return fits


def _form_prompt(question: str, reply: str, charts: dict[str, tuple[list[dict], list[str]]]) -> str:
    lines = [f"Question: {question}", "", f"Answer: {reply[:1500]}", "", "Charts:"]
    for key, (sets, fits) in charts.items():
        first = sets[0]
        kind = "months" if first["axis"] == "time" else "single charges" if first["rows"] else \
               "merchants" if first["merchants"] else "parts of a total" if first["whole"] else "names"
        title = first["title"] if len(sets) == 1 else " and ".join(s["title"] for s in sets)
        lines.append(f"- id {key}: \"{title}\" ({len(first['labels'])} {kind}). Forms that fit: {', '.join(fits)}")
    return "\n".join(lines)


def forms(question: str, reply: str, groups: list[list[dict]], ask=None) -> tuple[list[str], str]:
    """The form of each chart, and who decided ("rule" or "model"). The model
    is asked only about charts more than one form fits, and only gets to name
    one of those; anything else it says, or any failure, leaves the first."""
    fitting = [_forms(group) for group in groups]
    picked = [fits[0] for fits in fitting]
    open_ = {chr(ord("a") + i): i for i, fits in enumerate(fitting) if len(fits) > 1}
    if not open_ or ask is None:
        return picked, "rule"
    try:
        said = _json_object(ask(FORM_SYSTEM, _form_prompt(
            question, reply, {key: (groups[i], fitting[i]) for key, i in open_.items()})))
    except Exception as error:   # no key, a rate limit, bad JSON: the first fitting form
        log.warning("Choosing a chart form failed, using the first that fits: %s", error)
        return picked, "rule"
    for key, i in open_.items():
        if said.get(key) in fitting[i]:
            picked[i] = said[key]
    return picked, "model"


# ---- Chart specs ----------------------------------------------------------------

def _spec(sets: list[dict], form: str, logos: dict | None = None) -> dict:
    """One chart spec in the given form (one of _forms), in the shape
    static/index.html draws (see planning.chart). Bubbles get each merchant's
    logo where `logos` has one."""
    first = sets[0]
    if len(sets) == 1:
        labels, series, title = first["labels"], first["series"], first["title"]
    else:                                   # months from every set, side by side
        labels = sorted({label for s in sets for label in s["labels"]})
        series = [{"name": f"{s['title'].split(' · ')[-1]}" if len(s["series"]) == 1 else x["name"],
                   "values": [dict(zip(s["labels"], x["values"])).get(label, 0) for label in labels]}
                  for s in sets for x in s["series"]]
        title = "By month"

    def only(keep, more_labels=(), more_values=()):
        return ([labels[i] for i in keep] + list(more_labels),
                [dict(x, values=[x["values"][i] for i in keep] + list(more_values)) for x in series])

    if form == "bubble":                    # a bubble is one merchant
        labels, series = only([i for i, label in enumerate(labels) if label != "Other"])
    elif form == "donut" and len(labels) > MAX_SLICES:      # the small parts become one, and it still adds up
        values = series[0]["values"]
        keep = sorted((i for i, label in enumerate(labels) if label != "Other"), key=lambda i: -values[i])
        keep = keep[:MAX_SLICES - 1]
        labels, series = only(keep, ["Other"], [round(sum(values) - sum(values[i] for i in keep), 2)])
    elif form == "bar" and first["rows"]:   # one merchant's charges: a column a charge, oldest first
        keep = sorted(range(len(labels)), key=lambda i: first["rows"][i]["date"])
        _, series = only(keep)
        labels = [_day(first["rows"][i]["date"]) for i in keep]
    spec = {"type": form, "title": title, "labels": labels, "series": series,
            "kind": "illustration", "unit": "USD", "source": first["source"]}
    if form == "bubble":
        spec["logos"] = [(logos or {}).get(label, "") for label in labels]
    return spec


def _same(a: dict, b: dict) -> bool:
    return a["axis"] == b["axis"] and set(a["labels"]) == set(b["labels"])


def illustrate(question: str, reply: str, looked: list[tuple[str, dict, dict]], ask=None,
               marks: list[tuple[int, str, str]] = (), logos: dict | None = None) -> dict:
    """Chart specs for an answer, a line on how they were chosen, and the reply
    as it reads beside them (see unlist).
    `reply` and `marks` come from layout(); `looked` is the turn's tool calls
    as (tool, args, result); `ask`, if given, sends (system, prompt) to the
    model and returns its text; `logos` is merchant name -> logo address. Never raises: an answer with nothing to draw,
    or any failure, gives no charts."""
    try:
        options, asked = [], {tool for _, tool, _ in marks}
        for candidate in filter(None, (match(s, reply, s["source"] in asked) for s in collect(looked))):
            twin = next((o for o in options if _same(o, candidate)), None)
            if twin is None:
                options.append(candidate)
            elif candidate["score"] > twin["score"]:   # two tools returned the same items
                options[options.index(twin)] = candidate
        if marks:
            by = "marks"
            drawn = [(at, [s]) for at, s in place(options, reply, list(marks))]
        else:
            groups, by = choose(question, reply, options, ask)
            drawn = sorted(((fits(group, reply), group) for group in groups), key=lambda d: d[0])
        picked, form_by = forms(question, reply, [group for _, group in drawn], ask)
        charts = [_spec(group, form, logos) for (_, group), form in zip(drawn, picked)]
        reply, places = unlist(reply, [(at, _shown(chart, group)) for (at, group), chart in zip(drawn, charts)])
        charts = [dict(chart, after=at) for chart, at in zip(charts, places)]
    except Exception:
        log.exception("Illustrating the answer failed")
        return {"charts": [], "summary": ""}
    if not charts:
        return {"charts": [], "summary": ""}
    titles = ", ".join(f"\"{c['title']}\" as {FORM_NAMES[c['type']]}" for c in charts)
    how = "placed where the answer marked" if by == "marks" else \
          "the only data set the answer uses" if len(options) == 1 else \
          f"picked from {len(options)} data sets by {'the model' if by == 'model' else 'how much the answer uses each'}"
    if form_by == "model":
        how += ", the form by the model"
    return {"charts": charts, "summary": f"Drew {titles}: {how}", "reply": reply}
