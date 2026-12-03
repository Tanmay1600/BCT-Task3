"""Business-timezone-aware date range parsing and disambiguation."""

import calendar
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class DateRangeResult:
    """Resolved date range or ambiguity flag."""

    start_date: date | None
    end_date: date | None
    label: str
    ambiguous: bool = False
    clarification_message: str | None = None


_MONTH_MAP = {
    name.lower(): idx
    for idx, name in enumerate(calendar.month_name)
    if name
}
_MONTH_ABBR_MAP = {
    name.lower(): idx
    for idx, name in enumerate(calendar.month_abbr)
    if name
}
_ALL_MONTHS = {**_MONTH_MAP, **_MONTH_ABBR_MAP}

_NUMBER_WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "fifteen": 15,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "forty-five": 45,
    "fifty": 50,
    "sixty": 60,
    "ninety": 90,
}


def has_date_expression(phrase: str) -> bool:
    """Return True if `phrase` contains any explicit or relative date/time expression."""
    normalized = " ".join(phrase.lower().strip().split())
    if any(
        kw in normalized
        for kw in (
            "today",
            "yesterday",
            "this week",
            "last week",
            "previous week",
            "this month",
            "last month",
            "previous month",
        )
    ):
        return True
    if re.search(r"\b(last|past|previous)\s+(\d+|" + "|".join(_NUMBER_WORDS.keys()) + r")\s+(day|days|week|weeks|month|months)\b", normalized):
        return True
    if re.search(r"\b\d{4}-\d{2}-\d{2}\b", normalized):
        return True
    month_pattern = "|".join(sorted(_ALL_MONTHS.keys(), key=len, reverse=True))
    if re.search(rf"\b({month_pattern})\b", normalized):
        return True
    return False


def get_business_today(tz_name: str = "Asia/Kolkata") -> date:
    """Return today's date in the configured business timezone."""
    return datetime.now(ZoneInfo(tz_name)).date()


def resolve_date_range(
    phrase: str,
    today: date | None = None,
    tz_name: str = "Asia/Kolkata",
) -> DateRangeResult:
    """
    Resolve natural-language date expressions into exact (start_date, end_date).

    Distinguishes calendar weeks ('this week', 'last week') from rolling windows
    ('last 7 days', 'last 30 days'), and flags ambiguous month-only references.
    """
    ref_today = today or get_business_today(tz_name)
    normalized = " ".join(phrase.lower().strip().split())

    if "today" in normalized:
        return DateRangeResult(ref_today, ref_today, "Today")

    if "yesterday" in normalized:
        yest = ref_today - timedelta(days=1)
        return DateRangeResult(yest, yest, "Yesterday")

    # Match arbitrary "last/past <N or word> days/weeks"
    rel_match = re.search(
        r"\b(?:last|past)\s+(\d+|" + "|".join(_NUMBER_WORDS.keys()) + r")\s+(day|days|week|weeks)\b",
        normalized,
    )
    if rel_match:
        num_token = rel_match.group(1)
        unit = rel_match.group(2)
        n = int(num_token) if num_token.isdigit() else _NUMBER_WORDS[num_token]
        if unit.startswith("week"):
            days_count = n * 7
            label = f"Last {n} Week{'s' if n != 1 else ''}"
        else:
            days_count = n
            label = f"Last {n} Day{'s' if n != 1 else ''}"
        start = ref_today - timedelta(days=max(0, days_count - 1))
        return DateRangeResult(start, ref_today, label)

    if "this week" in normalized:
        start = ref_today - timedelta(days=ref_today.weekday())
        return DateRangeResult(start, ref_today, "This Week")

    if "last week" in normalized or "previous week" in normalized:
        this_monday = ref_today - timedelta(days=ref_today.weekday())
        last_monday = this_monday - timedelta(days=7)
        last_sunday = this_monday - timedelta(days=1)
        return DateRangeResult(last_monday, last_sunday, "Last Week")

    if "this month" in normalized:
        start = ref_today.replace(day=1)
        return DateRangeResult(start, ref_today, "This Month")

    if "last month" in normalized or "previous month" in normalized:
        first_this_month = ref_today.replace(day=1)
        last_prev_month = first_this_month - timedelta(days=1)
        first_prev_month = last_prev_month.replace(day=1)
        return DateRangeResult(first_prev_month, last_prev_month, "Last Month")

    # Match explicit ISO date range: YYYY-MM-DD to YYYY-MM-DD
    iso_matches = re.findall(r"\b(\d{4}-\d{2}-\d{2})\b", normalized)
    if len(iso_matches) >= 2:
        d1 = date.fromisoformat(iso_matches[0])
        d2 = date.fromisoformat(iso_matches[1])
        start, end = min(d1, d2), max(d1, d2)
        return DateRangeResult(start, end, f"{start.isoformat()} to {end.isoformat()}")
    if len(iso_matches) == 1:
        d1 = date.fromisoformat(iso_matches[0])
        return DateRangeResult(d1, d1, d1.isoformat())

    # Match Month + optional Year (e.g., "July 2026" vs "July")
    month_pattern = "|".join(sorted(_ALL_MONTHS.keys(), key=len, reverse=True))
    match = re.search(rf"\b({month_pattern})\b(?:\s+(\d{{4}}))?", normalized)
    if match:
        month_token = match.group(1)
        year_token = match.group(2)
        month_num = _ALL_MONTHS[month_token]
        month_label = calendar.month_name[month_num]

        if year_token:
            year_num = int(year_token)
            last_day = calendar.monthrange(year_num, month_num)[1]
            return DateRangeResult(
                date(year_num, month_num, 1),
                date(year_num, month_num, last_day),
                f"{month_label} {year_num}",
            )

        # Month without a year is ambiguous across years
        candidate_years = [ref_today.year - 1, ref_today.year]
        return DateRangeResult(
            start_date=None,
            end_date=None,
            label=month_label,
            ambiguous=True,
            clarification_message=(
                f"Which year did you mean for {month_label}? "
                f"For example, {month_label} {candidate_years[0]} or {month_label} {candidate_years[1]}."
            ),
        )

    return DateRangeResult(None, None, "All Time")
