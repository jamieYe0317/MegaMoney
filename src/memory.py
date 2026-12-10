"""What the user has told MegaMoney, kept between conversations.

Three kinds of memory, all saved in the user's record (user["memory"]):

  correction  a fix to the bank's data: this charge is really tuition, this
              merchant has a better name, this is not a subscription. It
              matches transactions by merchant or by text in the bank line,
              optionally narrowed by amount and date, and is applied to every
              matching row before any tool reads the ledger (see view), so
              totals, charts and answers all use the corrected data.
  note        anything else worth keeping about the user's money. Notes change no
              data; they are retrieved when a question is about them.
              Budgets and goals are not notes: see src/planning.py.
  profile     a lasting fact about the user's life and money (pay, job,
              household, what an employer pays back). A short list, in every
              prompt whatever the question, like a user profile. A profile fact
              may say some spending is covered (covers: a habit or merchant,
              so many purchases a week or so much a month): spending_habits
              then leaves the covered part out of its judgments. Totals are
              never changed: the money did leave the account.

The user can edit and pause memories on the Settings page (update). A paused
memory is kept but used nowhere: not in the prompt, not applied to the data,
not counted as a reimbursement, until it is resumed.

Retrieval is by words, not by meaning: a memory is relevant when it shares
words with the question (merchant, category, its text). Memories here are
short facts about named merchants and categories, so exact word overlap finds
them reliably and never surfaces a note on the wrong merchant.
"""

import re
import secrets
from datetime import datetime, timezone

MAX_MEMORIES = 200
MAX_TEXT = 300
KINDS = ("correction", "note", "profile")
MAX_PROFILE = 20   # profile facts go in every prompt, so the list stays short
# Plaid's top-level categories. A corrected category under one of them keeps
# that parent, so grouping by category still works.
PRIMARY = ("INCOME", "TRANSFER_IN", "TRANSFER_OUT", "LOAN_PAYMENTS", "BANK_FEES", "ENTERTAINMENT",
           "FOOD_AND_DRINK", "GENERAL_MERCHANDISE", "HOME_IMPROVEMENT", "MEDICAL", "PERSONAL_CARE",
           "GENERAL_SERVICES", "GOVERNMENT_AND_NON_PROFIT", "TRANSPORTATION", "TRAVEL",
           "RENT_AND_UTILITIES")
STOPWORDS = set("""a an and are as at be been but by can did do does for from had has have how i i'm
if in is it its just me my of on or our so than that the their them then there these this to
was we were what when where which who why will with you your about any much many every all
tell show list give get got please spend spent spending pay paid paying money charge charges
charged""".split())


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _words(text: str) -> set[str]:
    """Lowercase words, without stopwords, with a plural 's' dropped."""
    words = re.findall(r"[a-z0-9]+", (text or "").lower().replace("_", " "))
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words if w not in STOPWORDS}


def _matches(m: dict, t: dict) -> bool:
    """Whether correction m applies to transaction t (as the bank sent it)."""
    merchant, line = t["merchant"].lower(), t["description"].lower()
    if m.get("merchant") and m["merchant"].lower() != merchant:
        return False
    if m.get("match") and m["match"].lower() not in f"{merchant} {line}":
        return False
    if m.get("amount") is not None and abs(abs(t["amount"]) - m["amount"]) >= 0.005:
        return False
    if m.get("date") and m["date"] != t["date"]:
        return False
    return bool(m.get("merchant") or m.get("match"))


def _relabel(t: dict, m: dict) -> dict:
    row = dict(t)
    row.setdefault("corrected_from", {"merchant": t["merchant"], "category": t["subcategory"] or t["category"]})
    if m.get("rename"):
        row["merchant"] = m["rename"]
    if m.get("category"):
        new = m["category"]
        parent = next((p for p in PRIMARY if new == p or new.startswith(p + "_")), new)
        row["category"], row["subcategory"] = parent, new
    if m.get("not_recurring"):
        row["not_recurring"] = True
    row["memory_id"] = m["id"]
    return row


def active(user: dict, kind: str) -> list[dict]:
    """The memories of a kind that are in use: everything but the paused ones."""
    return [m for m in user.get("memory", []) if m["kind"] == kind and not m.get("paused")]


def corrections(user: dict) -> list[dict]:
    return active(user, "correction")


def view(user: dict) -> dict:
    """The user with every correction applied: what the ledger tools read.
    The stored transactions are left as the bank sent them."""
    fixes = corrections(user)
    if not fixes:
        return user
    rows = {}
    for key, t in user["transactions"].items():
        for m in fixes:
            if _matches(m, t):
                t = _relabel(t, m)
        rows[key] = t
    return {**user, "transactions": rows}


def matched(user: dict, m: dict) -> int:
    """How many transactions a correction changes."""
    return sum(_matches(m, t) for t in user["transactions"].values())


def _covers_text(c: dict) -> str:
    what = c.get("habit") or c.get("merchant")
    amount = (f"{c['per_week']:g} a week" if c.get("per_week") else f"${c['monthly_amount']:,.2f} a month")
    return f"covers {amount} of {what}"


def describe(user: dict, m: dict) -> str:
    """One line for a memory, as the model and the page see it."""
    if m["kind"] == "profile" and m.get("covers"):
        return f"{m['text']} ({_covers_text(m['covers'])})"
    if m["kind"] != "correction":
        return m["text"]
    n = matched(user, m)
    return f"{m['text']} (applied to {n} transaction{'' if n == 1 else 's'})"


def _memory_words(m: dict) -> set[str]:
    return _words(" ".join([m["text"], m.get("merchant", ""), m.get("match", ""), m.get("rename", ""),
                            m.get("category", ""), *m.get("keywords", [])]))


def relevant(user: dict, question: str, limit: int = 6, kind: str = "note") -> list[dict]:
    """The memories of a kind that share words with the question, best first."""
    asked = _words(question)
    scored = []
    for m in active(user, kind):
        score = len(asked & _memory_words(m))
        if score:
            scored.append((score, m["at"], m))
    scored.sort(key=lambda s: (s[0], s[1]), reverse=True)
    return [m for _, _, m in scored[:limit]]


def prompt_block(user: dict, question: str) -> tuple[str, list[dict]]:
    """What goes in the system prompt for this question: every profile fact
    (always), every correction (they are already applied to the data) and the
    notes relevant to it.
    Returns the text and the memories retrieved for this question: the
    relevant notes and the corrections that share words with it."""
    fixes, notes = corrections(user), relevant(user, question)
    if not user.get("memory"):
        return "Nothing saved yet.", []
    profile = active(user, "profile")
    lines = [f"[{m['id']}] ({m['kind']}) {describe(user, m)}" for m in profile + fixes + notes]
    rest = len(active(user, "note")) - len(notes)
    if rest:
        lines.append(f"{rest} other note{'' if rest == 1 else 's'} saved that do not match this "
                     "question's words: call recall if one might matter.")
    retrieved = relevant(user, question, kind="correction") + notes
    return "\n".join(lines) or "No saved note matches this question.", retrieved


def _changes(user: dict, m: dict) -> dict:
    """What a correction does, for the page: the rows' label before and after."""
    row = next((t for t in user["transactions"].values() if _matches(m, t)), None)
    before = after = None
    if row:
        before = {"merchant": row["merchant"], "category": row["subcategory"] or row["category"]}
        fixed = _relabel(row, m)
        after = {"merchant": fixed["merchant"], "category": fixed["subcategory"] or fixed["category"]}
    return {"before": before, "after": after, "not_recurring": bool(m.get("not_recurring"))}


def public(user: dict) -> list[dict]:
    """Memories for the page, newest first."""
    out = []
    for m in reversed(user.get("memory", [])):
        entry = {"id": m["id"], "kind": m["kind"], "text": m["text"], "at": m["at"]}
        if m.get("covers"):
            entry["covers"] = _covers_text(m["covers"])
            entry["cover"] = dict(m["covers"])      # the fields, for the edit form
        entry["paused"] = bool(m.get("paused"))
        if m["kind"] == "correction":
            entry.update(applied=matched(user, m), **_changes(user, m))
        out.append(entry)
    return out


# ---- Tools ---------------------------------------------------------------------

def _cover(habit: str = "", merchant: str = "", per_week=None, monthly_amount=None) -> dict:
    """A checked cover (what is paid back, and how much), or {"error": ...}."""
    try:
        per_week, monthly = float(per_week or 0), float(monthly_amount or 0)
    except (TypeError, ValueError):
        return {"error": "A cover's amount must be a number."}
    if not (habit or merchant):
        return {"error": "A cover needs covers_habit or covers_merchant: what is paid back."}
    if per_week <= 0 and monthly <= 0:
        return {"error": "A cover needs covers_per_week or covers_monthly_amount above 0, "
                         "as the user said it."}
    return {k: v for k, v in {"habit": habit, "merchant": str(merchant or "").strip()[:60],
                              "per_week": round(per_week, 2) if per_week > 0 else None,
                              "monthly_amount": round(monthly, 2) if monthly > 0 else None}.items() if v}


def remember(user: dict, kind: str, text: str, merchant: str = "", match: str = "",
             amount: float | None = None, date: str = "", category: str = "", rename: str = "",
             not_recurring: bool = False, keywords=None, covers_habit: str = "", covers_merchant: str = "",
             covers_per_week: float | None = None, covers_monthly_amount: float | None = None) -> dict:
    text = " ".join(str(text or "").split())
    if kind not in KINDS:
        return {"error": f"kind must be one of {list(KINDS)}."}
    if not text or len(text) > MAX_TEXT:
        return {"error": f"text must be 1 to {MAX_TEXT} characters."}
    memory = user.setdefault("memory", [])
    if len(memory) >= MAX_MEMORIES:
        return {"error": f"Memory is full ({MAX_MEMORIES}). Ask the user which to forget."}
    m = {"id": secrets.token_hex(3), "kind": kind, "text": text, "at": _now()}
    if kind == "correction":
        category = re.sub(r"[^A-Z_]", "", str(category or "").upper().replace(" ", "_"))[:60]
        if not (merchant or match):
            return {"error": "A correction needs merchant or match to say which transactions it fixes."}
        if date and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            return {"error": "date must be YYYY-MM-DD."}
        m.update({k: v for k, v in {"merchant": merchant.strip(), "match": match.strip(),
                                    "amount": None if amount in (None, "") else round(abs(float(amount)), 2),
                                    "date": date, "category": category, "rename": rename.strip()[:60],
                                    "not_recurring": bool(not_recurring)}.items() if v or k == "amount"})
        # Which rows it fixes comes first: "no such charge" is the news the user needs.
        n = matched(user, m)
        if not n:
            return {"error": "This correction matches no transaction. Check the merchant name, "
                             "match text, amount and date against the rows, then try again. If "
                             "there really are none, tell the user so."}
        if not (category or rename or not_recurring):
            return {"error": "A correction needs category, rename or not_recurring."}
    elif kind == "profile":
        if sum(old["kind"] == "profile" for old in memory) >= MAX_PROFILE:
            return {"error": f"The profile is full ({MAX_PROFILE} facts). Ask the user which to forget."}
        if covers_habit or covers_merchant or covers_per_week or covers_monthly_amount:
            cover = _cover(covers_habit, covers_merchant, covers_per_week, covers_monthly_amount)
            if "error" in cover:
                return cover
            m["covers"] = cover
    else:
        m["keywords"] = [str(k).lower()[:30] for k in (keywords or [])][:10]
    duplicate = next((old for old in memory if old["kind"] == kind and old["text"].lower() == text.lower()), None)
    if duplicate:
        return {"saved": False, "id": duplicate["id"], "note": "Already remembered."}
    memory.append(m)
    result = {"saved": True, "id": m["id"], "kind": kind, "text": text}
    if kind == "correction":
        result["transactions_changed"] = matched(user, m)
    return result


def recall(user: dict, query: str = "") -> dict:
    """Saved memories that share words with the query; all of them if empty."""
    memory = user.get("memory", [])
    if query.strip():
        asked = _words(query)
        hits = [m for m in memory if asked & _memory_words(m)]
    else:
        hits = list(memory)
    return {"count": len(hits), "total_saved": len(memory),
            "memories": [{"id": m["id"], "kind": m["kind"], "saved": m["at"][:10],
                          "text": describe(user, m) + (" (paused)" if m.get("paused") else "")}
                         for m in reversed(hits[-25:])]}


def forget(user: dict, id: str) -> dict:
    memory = user.get("memory", [])
    found = next((m for m in memory if m["id"] == id), None)
    if not found:
        return {"error": f"No memory with id {id}. Call recall to find the id."}
    memory.remove(found)
    return {"forgotten": True, "id": id, "text": found["text"]}


def update(user: dict, id: str, text: str | None = None, paused: bool | None = None,
           covers_habit: str = "", covers_merchant: str = "", covers_per_week: float | None = None,
           covers_monthly_amount: float | None = None, remove_cover: bool = False) -> dict:
    """Edit a memory from the Settings page: its text, a profile fact's cover,
    or whether it is paused. Checked first, so a bad edit changes nothing."""
    found = next((m for m in user.get("memory", []) if m["id"] == id), None)
    if not found:
        return {"error": f"No memory with id {id}."}
    changes = {}
    if text is not None:
        text = " ".join(str(text).split())
        if found["kind"] == "correction":
            return {"error": "A correction's text describes its rule: delete it and ask the chat for a new one."}
        if not text or len(text) > MAX_TEXT:
            return {"error": f"text must be 1 to {MAX_TEXT} characters."}
        changes["text"] = text
    if covers_habit or covers_merchant or covers_per_week or covers_monthly_amount:
        if found["kind"] != "profile":
            return {"error": "Only a profile fact can say some spending is paid back."}
        cover = _cover(covers_habit, covers_merchant, covers_per_week, covers_monthly_amount)
        if "error" in cover:
            return cover
        changes["covers"] = cover
    found.update(changes)
    if text is not None and "text" in found.get("about", {}):
        found["about"]["text"] = text   # typed in the questions (src/about.py): they show it as edited
    if remove_cover:
        found.pop("covers", None)
    if paused is not None:
        if paused:
            found["paused"] = True
        else:
            found.pop("paused", None)
    return {"updated": True, "id": id, "text": found["text"], "paused": bool(found.get("paused"))}
