"""Turn a promise's due text into a date or a date range (P5.3, FR-12). Deterministic, no model.

Rules (also in data/project_alpha/expected/promises.json):
- "by Friday" / "Friday" / "on Friday"   -> next occurrence of that weekday AFTER the message date (exact)
- "next Tuesday"                          -> Tuesday of next week (exact), EXCEPT when that weekday is still
                                             ahead this week (said on a Monday): people mean either one, so it
                                             is a soft range from this week's Tuesday to next week's
- "early next week"                       -> Mon-Wed of next week (soft)
- "mid next week"                         -> Tue-Thu of next week (soft)
- "end of next week"                      -> Thu-Fri of next week (soft)
- "next week"                             -> Mon-Fri of next week (soft)
- "end of this week" / "end of the week"  -> Thu-Fri of this week (soft)
- "end of month" / "end of the month"     -> last 3 working days of that month (soft)
- "end of next month"                     -> last 3 working days of next month (soft)
- "in N weeks" / "in N days"              -> message date + 7N / N calendar days (exact)
- "in N working days" / "business days"   -> N working days later (exact)
- "March 18", "18 March", "Jan 22", "1/22", "2027-01-22" -> that date (exact); rolls to next year if already past
- "today" / "tomorrow"                    -> exact
Anything else -> None (the promise gets due=null and goes to a person; we never guess).
"""

from __future__ import annotations

import re
from datetime import date, timedelta

from foreman.calendar import add_working_days

WEEKDAYS = {"monday": 0, "mon": 0, "tuesday": 1, "tue": 1, "tues": 1, "wednesday": 2, "wed": 2,
            "thursday": 3, "thu": 3, "thur": 3, "thurs": 3, "friday": 4, "fri": 4, "saturday": 5, "sat": 5,
            "sunday": 6, "sun": 6}
MONTHS = {"jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3, "apr": 4, "april": 4, "may": 5,
          "jun": 6, "june": 6, "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
          "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12}
NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
           "nine": 9, "ten": 10}
_WD = "|".join(sorted(WEEKDAYS, key=len, reverse=True))
_MON = "|".join(sorted(MONTHS, key=len, reverse=True))
_NUM = r"(\d+|" + "|".join(NUMBERS) + r")"


def _r(a: date, b: date, soft: bool) -> dict:
    return {"earliest": a.isoformat(), "latest": b.isoformat(), "soft": soft}


def _exact(a: date) -> dict:
    return _r(a, a, False)


def _num(s: str) -> int:
    return int(s) if s.isdigit() else NUMBERS[s]


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _last_working_days(year: int, month: int, n: int = 3) -> tuple[date, date]:
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    last = nxt - timedelta(days=1)
    while last.weekday() > 4:
        last -= timedelta(days=1)
    first = date.fromisoformat(add_working_days(last.isoformat(), -(n - 1)))
    return first, last


def _month_day(month: int, day: int, msg: date) -> date | None:
    try:
        d = date(msg.year, month, day)
    except ValueError:
        return None
    if d < msg - timedelta(days=31):  # e.g. "Jan 5" written in December means next year
        d = date(msg.year + 1, month, day)
    return d


def parse_due(text: str | None, message_date: str) -> dict | None:
    if not text or not text.strip():
        return None
    t = re.sub(r"\s+", " ", text.lower().replace("’", "'")).strip()
    msg = date.fromisoformat(message_date)
    this_mon = _monday(msg)
    next_mon = this_mon + timedelta(days=7)

    if m := re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", t):
        try:
            return _exact(date(int(m[1]), int(m[2]), int(m[3])))
        except ValueError:
            return None
    if re.search(r"\bend of next week\b", t):
        return _r(next_mon + timedelta(days=3), next_mon + timedelta(days=4), True)
    if re.search(r"\bend of (this|the) week\b|\bend of week\b", t):
        a, b = this_mon + timedelta(days=3), this_mon + timedelta(days=4)
        return _r(max(a, msg), b, True) if msg <= b else None
    if re.search(r"\bearly next week\b", t):
        return _r(next_mon, next_mon + timedelta(days=2), True)
    if re.search(r"\b(mid|middle of) next week\b", t):
        return _r(next_mon + timedelta(days=1), next_mon + timedelta(days=3), True)
    if re.search(r"\bend of next month\b", t):
        y, mo = (msg.year + (msg.month == 12), msg.month % 12 + 1)
        return _r(*_last_working_days(y, mo), True)
    if re.search(r"\bend of (the |this )?month\b", t):
        a, b = _last_working_days(msg.year, msg.month)
        return _r(max(a, msg), b, True) if msg <= b else None
    if m := re.search(rf"\bin {_NUM} (working|business) days?\b", t):
        return _exact(date.fromisoformat(add_working_days(message_date, _num(m[1]))))
    if m := re.search(rf"\bin {_NUM} weeks?\b", t):
        return _exact(msg + timedelta(days=7 * _num(m[1])))
    if m := re.search(rf"\bin {_NUM} days?\b", t):
        return _exact(msg + timedelta(days=_num(m[1])))
    if re.search(r"\bnext week\b", t):
        return _r(next_mon, next_mon + timedelta(days=4), True)
    if m := re.search(rf"\bnext ({_WD})\b", t):
        wd = WEEKDAYS[m[1]]
        if wd > msg.weekday():   # "next Tuesday" on a Monday: tomorrow, or a week tomorrow? Don't pick one.
            return _r(this_mon + timedelta(days=wd), next_mon + timedelta(days=wd), True)
        return _exact(next_mon + timedelta(days=wd))
    if m := re.search(rf"\b({_MON})\.? (\d{{1,2}})(st|nd|rd|th)?\b", t):
        d = _month_day(MONTHS[m[1]], int(m[2]), msg)
        return _exact(d) if d else None
    if m := re.search(rf"\b(\d{{1,2}})(st|nd|rd|th)? ({_MON})\b", t):
        d = _month_day(MONTHS[m[3]], int(m[1]), msg)
        return _exact(d) if d else None
    if m := re.search(r"\b(\d{1,2})/(\d{1,2})\b", t):
        d = _month_day(int(m[1]), int(m[2]), msg)
        return _exact(d) if d else None
    if re.search(r"\btomorrow\b", t):
        return _exact(msg + timedelta(days=1))
    if re.search(r"\btoday\b|\bend of (the )?day\b|\beod\b", t):
        return _exact(msg)
    if m := re.search(rf"\b({_WD})\b", t):
        ahead = (WEEKDAYS[m[1]] - msg.weekday()) % 7 or 7
        return _exact(msg + timedelta(days=ahead))
    return None
