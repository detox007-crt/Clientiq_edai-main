import re
from datetime import date, datetime
from typing import Optional


_MONTH_NAME = r"[A-Za-z]{3,9}"
_DATE_PATTERNS = (
    re.compile(r"\b(?P<date>20\d{2}-\d{1,2}-\d{1,2})\b"),
    re.compile(r"\b(?P<date>\d{1,2}/\d{1,2}/20\d{2})\b"),
    re.compile(
        rf"\b(?P<date>\d{{1,2}}(?:st|nd|rd|th)?\s+{_MONTH_NAME}\.?,?\s+20\d{{2}})\b",
        re.IGNORECASE,
    ),
    re.compile(
        rf"\b(?P<date>{_MONTH_NAME}\.?\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+20\d{{2}})\b",
        re.IGNORECASE,
    ),
)
_ORDINAL_SUFFIX = re.compile(r"(?<=\d)(?:st|nd|rd|th)\b", re.IGNORECASE)


def _find_date_match(text: str):
    for pattern in _DATE_PATTERNS:
        match = pattern.search(text or "")
        if match:
            return match
    return None


def extract_query_date(query: str) -> Optional[date]:
    match = _find_date_match(query)
    if not match:
        return None

    value = _ORDINAL_SUFFIX.sub("", match.group("date")).replace(",", "").replace(".", "")
    formats = (
        ("%Y-%m-%d",),
        ("%d/%m/%Y", "%m/%d/%Y"),
        ("%d %b %Y", "%d %B %Y", "%b %d %Y", "%B %d %Y"),
    )
    for date_formats in formats:
        for date_format in date_formats:
            try:
                return datetime.strptime(value, date_format).date()
            except ValueError:
                continue
    return None


def strip_query_date(query: str) -> str:
    match = _find_date_match(query)
    if not match:
        return query

    prefix = query[:match.start()]
    suffix = query[match.end():]
    prefix = re.sub(r"\s+(?:on|of|dated|date|for)\s*$", "", prefix, flags=re.IGNORECASE)
    return f"{prefix} {suffix}".strip()
