"""Upcoming bills as an .ics file, which Apple, Google and Outlook calendars open.

Every bill is an all-day event and says it is expected: the dates and amounts are
projected from past charges (planning.upcoming_bills). The file is a copy made
once. It has no account names or numbers in it, since it leaves the app.
"""

import hashlib
import re
from collections import Counter
from datetime import date, datetime, timedelta, timezone


def _text(value: str) -> str:
    """A value safe inside a line of the file: a merchant name comes from the bank,
    and a line break in it would otherwise start a field of its own."""
    value = re.sub(r"[\x00-\x1f\x7f  ]+", " ", str(value)).strip()
    return value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")


def _fold(line: str) -> str:
    """Lines are at most 75 bytes; the rest goes on lines that start with a space."""
    parts, size = [""], 0
    for char in line:
        width = len(char.encode())
        if size + width > 75:
            parts.append(" ")
            size = 1
        parts[-1] += char
        size += width
    return "\r\n".join(parts)


def _period(day: date, cadence: str) -> str:
    """Which charge of its series this is. An expected date can move by a day or two
    from one download to the next; the week or month it falls in rarely does."""
    if cadence == "yearly":
        return str(day.year)
    if cadence == "monthly":
        return day.strftime("%Y-%m")
    return "{}-W{:02d}".format(*day.isocalendar()[:2])


def bills(rows: list[dict], made: datetime | None = None) -> str:
    stamp = (made or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//MegaMoney//Upcoming bills//EN", "CALSCALE:GREGORIAN",
             "METHOD:PUBLISH", "X-WR-CALNAME:MegaMoney bills"]
    seen = Counter()
    for b in rows:
        day = date.fromisoformat(b["date"])
        series = f"{b['merchant']}|{b['cadence']}|{_period(day, b['cadence'])}"
        seen[series] += 1   # two subscriptions from one merchant are two events
        # The same bill keeps its id, so adding a newer file replaces it where the calendar allows.
        uid = hashlib.sha256(f"{series}|{seen[series]}".encode()).hexdigest()[:32]
        title = f"{b['merchant']}, about ${b['amount']:,.2f} (expected)"
        about = f"Charged {b['cadence']}. Expected from past charges, so the date and amount can change."
        lines += ["BEGIN:VEVENT", f"UID:{uid}@megamoney", f"DTSTAMP:{stamp}",
                  f"DTSTART;VALUE=DATE:{day:%Y%m%d}", f"DTEND;VALUE=DATE:{day + timedelta(days=1):%Y%m%d}",
                  f"SUMMARY:{_text(title)}", f"DESCRIPTION:{_text(about)}",
                  "TRANSP:TRANSPARENT", "END:VEVENT"]   # transparent: it does not mark the day as busy
    return "\r\n".join(_fold(line) for line in [*lines, "END:VCALENDAR"]) + "\r\n"
