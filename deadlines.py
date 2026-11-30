"""Resolve bounded deadline expressions using the time the call actually started."""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime, time, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), 'Asia/Kolkata')
DAYS = {'today': 0, 'aaj': 0, 'aj': 0, 'आज': 0, 'tomorrow': 1, 'kal': 1, 'कल': 1,
        'day after tomorrow': 2}
PARTS = {'morning': 'am', 'subah': 'am', 'सुबह': 'am', 'afternoon': 'pm',
         'dopahar': 'pm', 'दोपहर': 'pm', 'evening': 'pm', 'shaam': 'pm',
         'sham': 'pm', 'शाम': 'pm', 'night': 'pm', 'raat': 'pm', 'रात': 'pm'}
EVENING = {'evening', 'shaam', 'sham', 'शाम'}
DAY = re.compile(r'^(day after tomorrow|tomorrow|today|aaj|aj|kal|कल|आज|[0-9]{4}-[0-9]{2}-[0-9]{2})(?:\s+|$)')
CLOCK = re.compile(r'^([0-9]{1,2})(?::([0-9]{2}))?(?:\s*(am|pm))?(?:\s+(?:baje|बजे))?$')
EXPLICIT = re.compile(r'^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(?::[0-9]{2})?(?:Z|[+-][0-9]{2}:[0-9]{2})?$', re.I)


def normalize(text: str) -> str:
    clean = unicodedata.normalize('NFKC', text).casefold()
    clean = ''.join(str(unicodedata.decimal(char)) if char.isdecimal() else char for char in clean)
    clean = re.sub(r'\b([ap])\.m\.?', r'\1m', clean)
    clean = re.sub(r'^(?:(?:by|before|until|till|on|at)\s+)+', '', clean.strip(' ,.!?।'))
    clean = re.sub(r'\s+(?:tak|तक|से पहले)$', '', clean)
    return ' '.join(clean.split())


def has_deadline_day(text: str) -> bool:
    """A stated day can support normal urgency even if its clock time is unclear."""
    normalized = normalize(text)
    return bool(DAY.match(normalized) or EXPLICIT.fullmatch(normalized))


def _clock(text: str, part: str | None) -> time | None:
    match = CLOCK.fullmatch(text)
    if not match:
        return None
    hour, minute = int(match[1]), int(match[2] or 0)
    period = match[3] or PARTS.get(part)
    if match[3] and part and match[3] != PARTS[part]:
        return None
    if period:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if period == 'pm' else 0)
    elif match[2] is None and hour < 13:
        return None
    if hour >= 24 or minute >= 60:
        return None
    return time(hour, minute)


def relative_minutes(text: str) -> int | None:
    phrase = normalize(text)
    phrase = re.sub(r'^(?:within|in|at most)\s+', '', phrase)
    if phrase in {'half an hour', 'half-hour', 'half hour'}:
        return 30
    match = re.fullmatch(r'(\d{1,4}) (minutes?|mins?|hours?|hrs?)', phrase)
    if match and int(match[1]) > 0:
        return int(match[1]) * (60 if match[2].startswith('h') else 1)
    return None


def resolve_deadline(text: str, occurred_at: str | datetime) -> datetime | None:
    """Return an aware deadline for an already verified future-directed request."""
    try:
        started = datetime.fromisoformat(occurred_at) if isinstance(occurred_at, str) else occurred_at
        if started.tzinfo is None or started.utcoffset() is None:
            return None
        local = started.astimezone(IST)
        phrase = normalize(text)
        if minutes := relative_minutes(text):
            return local + timedelta(minutes=minutes)
        if EXPLICIT.fullmatch(phrase):
            due = datetime.fromisoformat(phrase.removesuffix('z') + '+00:00' if phrase.endswith('z')
                                         else phrase)
            due = due if due.tzinfo else due.replace(tzinfo=IST)
        else:
            named = DAY.match(phrase)
            day, rest = local.date(), phrase
            if named:
                label, rest = named[1], phrase[named.end():]
                day = (day + timedelta(days=DAYS[label])) if label in DAYS else date.fromisoformat(label)
                rest = re.sub(r'^(?:at|in the|in|को|की|ke|ki)\s+', '', rest)
            if named and rest in EVENING:
                # The demo's agreed default for an explicitly named evening is 18:00 IST.
                clock = time(18)
            else:
                tokens = rest.split()
                part = None
                if tokens and tokens[0] in PARTS:
                    part = tokens.pop(0)
                if tokens and tokens[-1] in PARTS and part is None:
                    part = tokens.pop()
                clock = _clock(' '.join(tokens), part)
            if clock is None:
                return None
            due = datetime.combine(day, clock, IST)
        if due <= local:
            return None
        return due
    except (ValueError, OverflowError):
        return None
