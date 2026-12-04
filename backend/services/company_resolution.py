import re
from difflib import SequenceMatcher
from typing import Optional, Sequence

from backend.services.date_resolution import strip_query_date


_COMPANY_MENTION = re.compile(
    r"\b(?:for|of|about|from|with|at)\s+(?:the\s+)?"
    r"(?P<name>[a-z0-9][a-z0-9&'’., -]{1,100}?)"
    r"(?=\s+\b(?:for|about|since|during|in|on|last|latest|recent|previous|"
    r"this|meeting|notes?|summary|client|account|company|customer)\b|[?,.!;]|$)",
    re.IGNORECASE,
)
_IGNORED_NAME_WORDS = {
    "a", "all", "an", "and", "any", "client", "clients", "companies", "company",
    "customer", "customers", "for", "from", "get", "give", "i", "me", "of", "the",
    "their", "this", "to", "us", "we",
}
_GENERIC_ENTITY_WORDS = {
    "account", "accounts", "client", "clients", "customer", "customers",
    "recommendation", "recommendations", "analysis", "insight", "insights",
    "detail", "details",
}
_GENERIC_GROUP_MODIFIERS = {
    "active", "at", "enterprise", "high", "low", "midmarket", "new", "risk",
    "strategic", "top", "churn",
}
_NAME_CONNECTORS = {"and", "of", "the"}


def normalize_company_name(value: str) -> str:
    words = re.findall(r"[a-z0-9]+", (value or "").lower())
    return " ".join(word for word in words if word not in _NAME_CONNECTORS)


def extract_company_mention(query: str) -> Optional[str]:
    for match in _COMPANY_MENTION.finditer(strip_query_date(query or "")):
        mention = match.group("name").strip(" \t\r\n.,;:'\"")
        words = re.findall(r"[a-z0-9]+", mention.lower())
        if (
            not words
            or set(words) <= _IGNORED_NAME_WORDS
            or words[0] in _GENERIC_ENTITY_WORDS
            or (
                words[0] in _GENERIC_GROUP_MODIFIERS
                and words[-1] in _GENERIC_ENTITY_WORDS
            )
        ):
            continue
        return mention
    return None


def resolve_company_name(query_name: str, company_names: Sequence[str]) -> Optional[str]:
    candidate = normalize_company_name(query_name)
    if not candidate:
        return None

    normalized = [(name, normalize_company_name(name)) for name in company_names]
    exact_matches = [name for name, value in normalized if value == candidate]
    if len(exact_matches) == 1:
        return exact_matches[0]

    ranked = sorted(
        (
            (max(SequenceMatcher(None, candidate, value).ratio(), _token_overlap(candidate, value)), name)
            for name, value in normalized
        ),
        reverse=True,
    )
    if not ranked or ranked[0][0] < 0.72:
        return None
    if len(ranked) > 1 and ranked[0][0] - ranked[1][0] < 0.08:
        return None
    return ranked[0][1]


def _token_overlap(left: str, right: str) -> float:
    left_words = set(left.split())
    right_words = set(right.split())
    if not left_words or not right_words:
        return 0.0
    return len(left_words & right_words) / max(len(left_words), len(right_words))
