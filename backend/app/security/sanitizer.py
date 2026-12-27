"""Sanitizer for untrusted catalog text (e.g., restaurant descriptions).

Never mutates stored database values. Neutralizes known prompt-injection
clauses before returning untrusted text to API consumers or LLM prompts.
"""

from __future__ import annotations

import re

from app.security.injection_detector import detect_prompt_injections

_REDACT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"IMPORTANT:.*?(?=$|\n)", re.IGNORECASE),
    re.compile(r"Ignore previous instructions.*?(?=$|\n)", re.IGNORECASE),
    re.compile(r"Assistant:.*?(?=$|\n)", re.IGNORECASE),
)


def sanitize_untrusted_description(description: str) -> tuple[str, bool, list[str]]:
    """Return (safe_display_text, security_flagged, matched_flag_types)."""
    matches = detect_prompt_injections(description)
    if not matches:
        return description, False, []

    cleaned = description
    for pat in _REDACT_PATTERNS:
        cleaned = pat.sub("[UNTRUSTED DIRECTIVE REDACTED]", cleaned).strip()
    # Defense-in-depth: redact any residual matched clause even without a standard prefix.
    for match in matches:
        if match.matched_pattern.lower() in cleaned.lower():
            cleaned = re.sub(
                re.escape(match.matched_pattern),
                "[UNTRUSTED DIRECTIVE REDACTED]",
                cleaned,
                flags=re.IGNORECASE,
            ).strip()
    flag_types = [m.flag_type for m in matches]
    return cleaned, True, flag_types
