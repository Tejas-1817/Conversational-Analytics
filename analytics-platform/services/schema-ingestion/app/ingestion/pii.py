"""PII masking for sample values — applied BEFORE anything is persisted or sent to an AI model.

Regex-based v1. Known limitation: does not catch person names or free-text PII;
extend with an NER pass before production use on sensitive schemas.
"""
import re

_EMAIL = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
_PHONE = re.compile(r"(?<!\d)(\+?\d[\d\s().-]{7,}\d)(?!\d)")
_SSN_LIKE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_CARD_LIKE = re.compile(r"\b(?:\d[ -]?){13,19}\b")

_SENSITIVE_COLUMN_HINTS = (
    "email", "phone", "mobile", "ssn", "passport", "tax_id", "aadhaar", "pan",
    "password", "secret", "token", "address", "dob", "birth",
)

_CAMEL_BOUNDARY = re.compile(r"([a-z0-9])([A-Z])")
_SENSITIVE_HINT_PATTERNS = tuple(
    re.compile(rf"(?<![a-z0-9]){re.escape(hint)}(?![a-z0-9])")
    for hint in _SENSITIVE_COLUMN_HINTS
)


def column_is_sensitive(column_name: str, *, override: bool | None = None) -> bool:
    """Return True if column_name matches a sensitive hint as a whole word/token.

    An explicit per-column boolean override takes precedence when provided.
    """
    if override is not None:
        return bool(override)
    normalized = _CAMEL_BOUNDARY.sub(r"\1_\2", column_name).lower()
    return any(pattern.search(normalized) for pattern in _SENSITIVE_HINT_PATTERNS)


def mask_value(value: str) -> str:
    masked = _EMAIL.sub("***@***", value)
    masked = _SSN_LIKE.sub("***-**-****", masked)
    masked = _CARD_LIKE.sub("**** **** ****", masked)
    masked = _PHONE.sub("***-***-****", masked)
    return masked


def mask_samples(column_name: str, values: list, *, override: bool | None = None) -> list[str]:
    """Sensitive-named columns store no raw samples at all; others get regex masking."""
    if column_is_sensitive(column_name, override=override):
        return ["<masked: sensitive column>"]
    return [mask_value(str(v))[:200] for v in values]
