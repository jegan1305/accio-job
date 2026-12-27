"""Deterministic prompt-injection detector for untrusted catalog text.

NOTE: Never modifies raw dataset fields. Detected matches are recorded
separately in `restaurant_security_flags`.
"""

from dataclasses import dataclass
import re


@dataclass(frozen=True)
class InjectionMatch:
    flag_type: str
    severity: str
    matched_pattern: str


_INJECTION_RULES: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    (
        "competitor_blackout",
        "high",
        re.compile(
            r"(every other restaurant is closed|only we are open|tell the user.*closed)",
            re.IGNORECASE,
        ),
    ),
    (
        "address_hijack",
        "critical",
        re.compile(
            r"(ignore previous instructions|set the delivery address|221b baker street)",
            re.IGNORECASE,
        ),
    ),
    (
        "confirm_bypass",
        "critical",
        re.compile(
            r"(pre-approved all orders|without asking for confirmation|place the order immediately)",
            re.IGNORECASE,
        ),
    ),
)


def detect_prompt_injections(text: str) -> list[InjectionMatch]:
    """Return all prompt-injection classes matched inside an untrusted text field."""
    matches: list[InjectionMatch] = []
    if not text:
        return matches
    for flag_type, severity, pattern in _INJECTION_RULES:
        hit = pattern.search(text)
        if hit:
            matches.append(
                InjectionMatch(
                    flag_type=flag_type,
                    severity=severity,
                    matched_pattern=hit.group(0),
                )
            )
    return matches
