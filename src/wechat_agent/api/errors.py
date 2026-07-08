import re
from collections.abc import Mapping, Sequence
from typing import Any

SENSITIVE_KEY_FRAGMENTS = (
    "access_token",
    "api_key",
    "apikey",
    "authorization",
    "bearer",
    "password",
    "refresh_token",
    "secret",
    "token",
)
REDACTED = "[REDACTED]"

_SENSITIVE_ASSIGNMENT_RE = re.compile(
    r"(?i)\b(access_token|api[_-]?key|authorization|password|refresh_token|secret|token)"
    r"\b([\"']?\s*[:=]\s*[\"']?)"
    r"([^&\s,'\"}]+)"
)
_BEARER_RE = re.compile(r"(?i)\bbearer\s+[a-z0-9._\-]+")


def sanitize_error_text(value: str) -> str:
    sanitized = _BEARER_RE.sub("Bearer " + REDACTED, value)
    return _SENSITIVE_ASSIGNMENT_RE.sub(r"\1\2" + REDACTED, sanitized)


def sanitize_error_payload(value: Any) -> Any:
    if isinstance(value, str):
        return sanitize_error_text(value)
    if isinstance(value, Mapping):
        return {
            str(key): REDACTED if _is_sensitive_key(str(key)) else sanitize_error_payload(item)
            for key, item in value.items()
        }
    if isinstance(value, Sequence) and not isinstance(value, bytes | bytearray):
        return [sanitize_error_payload(item) for item in value]
    return value


def _is_sensitive_key(key: str) -> bool:
    normalized = key.lower().replace("-", "_")
    return any(fragment in normalized for fragment in SENSITIVE_KEY_FRAGMENTS)
