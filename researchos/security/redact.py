"""Central redaction — Plan08 fix I3.

Unified redaction for free-text and credential-bearing values.

- Replaces registered secrets (longest first) via literal replace.
- Replaces standard provider token patterns:
  - hf_[A-Za-z0-9_-]+
  - sk-[A-Za-z0-9_-]+
  - any word containing 'secret' (case-insensitive)
  - any word containing 'token' (case-insensitive) but NOT the bare word 'token'
    (bare 'token' appears in static help text, e.g. 'modal token new', and must
    not be redacted per spec; longer tokens like 'my-token-123' are redacted).

This is the single source of truth for all researchos redaction.
"""

from __future__ import annotations

import re


def _token_repl(m: re.Match[str]) -> str:
    s = m.group(0)
    if s.lower() == "token":
        return s
    return "[REDACTED]"


def redact(text: str, registered_secrets: list[str] | None = None) -> str:
    """Redact registered secrets and standard token patterns.

    Args:
        text: arbitrary text to sanitize.
        registered_secrets: exact secrets to replace literally (longest first).
    """
    if not isinstance(text, str):
        text = str(text)
    if registered_secrets:
        for secret in sorted(registered_secrets, key=len, reverse=True):
            if secret and secret in text:
                text = text.replace(secret, "[REDACTED]")
    # hf_ tokens
    text = re.sub(r"hf_[A-Za-z0-9_\-]+", "[REDACTED]", text)
    # sk- keys
    text = re.sub(r"sk-[A-Za-z0-9_\-]+", "[REDACTED]", text)
    # any word containing secret (case-insensitive)
    text = re.sub(r"[A-Za-z0-9_\-]*secret[A-Za-z0-9_\-]*", "[REDACTED]", text, flags=re.IGNORECASE)
    # any word containing token (case-insensitive) but not bare 'token'
    text = re.sub(r"[A-Za-z0-9_\-]*token[A-Za-z0-9_\-]*", _token_repl, text, flags=re.IGNORECASE)
    return text


# Backwards-compat aliases — callers historically used _redact, _redact_text, _redact_patterns
_redact = redact
_redact_text = redact
_redact_patterns = redact


def redact_env_value(key: str, value: str) -> str:
    """Redact a credential-bearing env value based on its key name.

    Matches keys containing 'token' or 'secret' case-insensitive.
    Returns '[REDACTED]' for matching keys, original value otherwise.
    This is used for environment.json persistence prior to write.
    """
    try:
        lk = str(key).lower()
    except Exception:
        return value
    if "token" in lk or "secret" in lk:
        return "[REDACTED]"
    return value


__all__ = ["redact", "_redact", "_redact_text", "_redact_patterns", "redact_env_value"]
