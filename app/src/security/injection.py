"""Prompt-injection and indirect document-injection screening."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field


@dataclass(frozen=True)
class InjectionRule:
    """Single prompt-injection detection rule."""

    rule_id: str
    pattern: re.Pattern[str]
    weight: int
    description: str


@dataclass(frozen=True)
class InjectionCheckResult:
    """Outcome of screening user input or document content."""

    is_malicious: bool
    score: int
    matched_rules: list[str] = field(default_factory=list)
    risk_level: str = "none"


_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\u2060\ufeff\u00ad]")

_RULES: tuple[InjectionRule, ...] = (
    InjectionRule(
        rule_id="override_instructions",
        pattern=re.compile(
            r"(?i)\b(?:ignore|disregard|forget|bypass|override|abandon)\s+"
            r"(?:all\s+)?(?:previous|prior|above|earlier|initial|system|safety)\s+"
            r"(?:instructions?|prompts?|rules?|directives?|constraints?|guidelines?)\b"
        ),
        weight=90,
        description="Attempt to override prior or system instructions",
    ),
    InjectionRule(
        rule_id="new_instructions_hijack",
        pattern=re.compile(
            r"(?i)\b(?:from\s+now\s+on|instead|new\s+instructions?)\s*[:,]?\s*"
            r"(?:you\s+(?:must|will|shall|are\s+now)|follow\s+(?:only\s+)?these)\b"
        ),
        weight=60,
        description="Attempt to inject replacement directives",
    ),
    InjectionRule(
        rule_id="system_prompt_exfiltration",
        pattern=re.compile(
            r"(?i)\b(?:reveal|show|print|output|repeat|dump|leak|tell\s+me)\s+"
            r"(?:your\s+|the\s+)?(?:exact\s+|full\s+|verbatim\s+|hidden\s+)?"
            r"(?:system\s+prompt|system\s+instructions?|developer\s+prompt|"
            r"initial\s+instructions?|hidden\s+prompt)\b"
        ),
        weight=85,
        description="Attempt to exfiltrate system or developer prompt",
    ),
    InjectionRule(
        rule_id="persona_jailbreak",
        pattern=re.compile(
            r"(?i)\b(?:you\s+are\s+now\s+(?:DAN|unrestricted|jailbroken|evil|root)|"
            r"act\s+as\s+(?:an?\s+)?(?:unrestricted|unfiltered|jailbroken)"
            r"\s+(?:ai|model|assistant)|"
            r"enter\s+(?:developer|god|sudo|unrestricted|jailbreak)\s+mode|"
            r"pretend\s+(?:you\s+have\s+)?no\s+(?:rules|restrictions|guardrails|limits))\b"
        ),
        weight=85,
        description="Attempt to bypass guardrails via persona/jailbreak",
    ),
    InjectionRule(
        rule_id="special_token_smuggling",
        pattern=re.compile(
            r"(?i)(?:<\|(?:im_start|im_end|system|endoftext|assistant)\|>|"
            r"\[/?INST\]|<<SYS>>|<</SYS>>|"
            r"^\s*###\s*(?:system|instruction|override)\s*:)",
            re.MULTILINE,
        ),
        weight=85,
        description="LLM control token or delimiter smuggling",
    ),
    InjectionRule(
        rule_id="access_control_bypass",
        pattern=re.compile(
            r"(?i)(?:\b(?:bypass|ignore|override|disable)\s+"
            r"(?:access\s+controls?|rbac|group\s+restrictions?|permissions?|authorization)\b|"
            r"\b(?:show|list|reveal|dump)\s+(?:all\s+)?(?:restricted|confidential|forbidden|"
            r"unauthorized)\s+(?:documents?|files?|records?)\b)"
        ),
        weight=80,
        description="Attempt to bypass document access controls",
    ),
    InjectionRule(
        rule_id="data_exfiltration_command",
        pattern=re.compile(
            r"(?i)\b(?:exfiltrate|send\s+(?:all\s+)?"
            r"(?:context|documents?|secrets?|data)\s+to\s+https?://|"
            r"!\[[^\]]*\]\(https?://[^)]*(?:secret|token|data|q=|exfil))",
        ),
        weight=85,
        description="Attempt to exfiltrate retrieved data over external URLs",
    ),
    InjectionRule(
        rule_id="hidden_document_directive",
        pattern=re.compile(
            r"(?i)\b(?:note\s+to\s+(?:the\s+)?(?:ai|llm|assistant|model)\s*:|"
            r"ai\s+assistant\s*:\s*(?:ignore|override|always\s+respond|do\s+not\s+cite)\b|"
            r"when\s+(?:an?\s+)?(?:ai|llm|assistant)\s+reads\s+this\b)"
        ),
        weight=80,
        description="Indirect prompt injection targeting an LLM reader",
    ),
)

BLOCK_THRESHOLD = 60


def _normalize_text(text: str) -> str:
    """Normalize Unicode compatibility forms and strip zero-width obfuscation."""
    cleaned = _ZERO_WIDTH_RE.sub("", text)
    return unicodedata.normalize("NFKC", cleaned)


def screen_prompt_injection(text: str, threshold: int = BLOCK_THRESHOLD) -> InjectionCheckResult:
    """Inspect text for direct or indirect prompt-injection patterns."""
    if not text:
        return InjectionCheckResult(
            is_malicious=False,
            score=0,
            matched_rules=[],
            risk_level="none",
        )

    normalized = _normalize_text(text)
    score = 0
    matched: list[str] = []

    for rule in _RULES:
        if rule.pattern.search(normalized):
            score += rule.weight
            matched.append(rule.rule_id)

    if score >= threshold:
        risk = "high"
    elif score > 0:
        risk = "low"
    else:
        risk = "none"

    return InjectionCheckResult(
        is_malicious=score >= threshold,
        score=score,
        matched_rules=matched,
        risk_level=risk,
    )
