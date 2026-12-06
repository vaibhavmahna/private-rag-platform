"""PII and PHI redaction for uploads, user questions, and LLM answers.

Removes:
- Health card numbers (OHIP, provincial PHN/HCN, RAMQ, AHCIP)
- Canadian Social Insurance Numbers (SIN)
- Email addresses
- Phone numbers
- Medical Record Numbers (MRN / Patient ID)
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class RedactionResult:
    """Result of running PII redaction on a text string."""

    text: str
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def total_redactions(self) -> int:
        return sum(self.counts.values())


def _is_valid_luhn(digits: str) -> bool:
    """Return True if a digit-only string passes the Luhn check (used by Canadian SINs)."""
    if not digits.isdigit():
        return False
    total = 0
    for idx, ch in enumerate(reversed(digits)):
        num = int(ch)
        if idx % 2 == 1:
            num *= 2
            if num > 9:
                num -= 9
        total += num
    return total % 10 == 0


# Order matters: more specific / labeled patterns run before generic numeric patterns
# so that e.g. OHIP or MRN numbers are tagged accurately rather than as phone numbers.

_EMAIL_RE = re.compile(
    r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b",
)

# Ontario OHIP: 4-3-3 digits + optional 2-letter version code (e.g. 1234-567-890-AB)
_OHIP_RE = re.compile(
    r"\b\d{4}[-\s]?\d{3}[-\s]?\d{3}(?:[-\s]?[A-Z]{2})\b",
)

# Labeled health card / PHN / HCN / AHCIP / RAMQ numbers
_LABELED_HEALTH_CARD_RE = re.compile(
    r"(?i)\b(?:health\s*card(?:\s*(?:no\.?|num(?:ber)?|#))?|ohip(?:\s*(?:no\.?|#))?|"
    r"phn|hcn|ahcip|ramq(?:\s*(?:no\.?|#))?)\s*[:#-]?\s*"
    r"(?:[A-Z]{4}[-\s]?\d{4}[-\s]?\d{4}|\d{4,5}[-\s]?\d{3,4}[-\s]?\d{0,4}(?:[-\s]?[A-Z]{2})?)\b",
)

# Medical Record Numbers (MRN / Chart # / Patient ID)
_MRN_RE = re.compile(
    r"(?i)\b(?:mrn|medical\s+record(?:\s*(?:no\.?|num(?:ber)?|#))?|"
    r"patient\s*(?:id|no\.?|num(?:ber)?|#)|chart\s*(?:no\.?|num(?:ber)?|#))"
    r"\s*[:#-]?\s*(?:[A-Z]{1,4}[-_]?)?\d{5,12}\b",
)

# Labeled SIN (always redact when explicitly labeled as SIN, even synthetic test numbers)
_LABELED_SIN_RE = re.compile(
    r"(?i)\b(?:sin|social\s+insurance(?:\s*(?:no\.?|num(?:ber)?|#))?)"
    r"\s*[:#-]?\s*\d{3}[-\s]?\d{3}[-\s]?\d{3}\b",
)

# Unlabeled formatted 9-digit SIN candidate (checked with Luhn to avoid false positives)
_UNLABELED_SIN_RE = re.compile(
    r"\b(\d{3})[-\s](\d{3})[-\s](\d{3})\b",
)

# North American & international phone numbers
_PHONE_RE = re.compile(
    r"(?<!\w)(?:\+?1[-.\s]?)?(?:\(\d{3}\)|\d{3})[-.\s]\d{3}[-.\s]\d{4}(?!\w)",
)


def redact_pii(text: str) -> RedactionResult:
    """Redact personal and health identifiers from text.

    Returns the redacted string along with per-category counts.
    """
    if not text:
        return RedactionResult(text=text, counts={})

    counts: dict[str, int] = {}
    out = text

    def _bump(category: str, n: int = 1) -> None:
        if n > 0:
            counts[category] = counts.get(category, 0) + n

    # 1. Emails
    out, n = _EMAIL_RE.subn("[REDACTED:EMAIL]", out)
    _bump("email", n)

    # 2. Medical Record Numbers
    out, n = _MRN_RE.subn("[REDACTED:MRN]", out)
    _bump("mrn", n)

    # 3. Labeled Health Card Numbers
    out, n = _LABELED_HEALTH_CARD_RE.subn("[REDACTED:HEALTH_CARD]", out)
    _bump("health_card", n)

    # 4. Unlabeled OHIP format (10 digits + 2-letter version code)
    out, n = _OHIP_RE.subn("[REDACTED:HEALTH_CARD]", out)
    _bump("health_card", n)

    # 5. Labeled SINs
    out, n = _LABELED_SIN_RE.subn("[REDACTED:SIN]", out)
    _bump("sin", n)

    # 6. Unlabeled SIN candidates passing Luhn validation (first digit != 0 and != 8)
    def _replace_sin_if_luhn(match: re.Match[str]) -> str:
        digits = "".join(match.groups())
        if digits[0] not in ("0", "8") and _is_valid_luhn(digits):
            _bump("sin", 1)
            return "[REDACTED:SIN]"
        return match.group(0)

    out = _UNLABELED_SIN_RE.sub(_replace_sin_if_luhn, out)

    # 7. Phone numbers
    out, n = _PHONE_RE.subn("[REDACTED:PHONE]", out)
    _bump("phone", n)

    return RedactionResult(text=out, counts=counts)
