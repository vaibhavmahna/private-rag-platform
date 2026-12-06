"""Knowledge Space definitions separating org-wide and department/team allocations."""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class SpaceDefinition:
    """Metadata and default Entra ID group allocation for a knowledge space."""

    slug: str
    name: str
    scope: str  # "org_wide" or "department"
    description: str
    default_groups: tuple[str, ...]
    starter_prompts: tuple[str, ...]


DEFAULT_SPACES: tuple[SpaceDefinition, ...] = (
    SpaceDefinition(
        slug="hr",
        name="HR & People",
        scope="org_wide",
        description="Hybrid work, PTO, sick leave, onboarding, and employee handbook policies.",
        default_groups=(),
        starter_prompts=(
            "How many days of remote work are permitted per week?",
            "How much annual vacation (PTO) and carryover do employees receive?",
            "What is the sick leave and doctor's note policy?",
        ),
    ),
    SpaceDefinition(
        slug="payroll",
        name="Payroll & Benefits",
        scope="org_wide",
        description="Pay schedules, home-office stipends, expense reimbursement, and benefits.",
        default_groups=(),
        starter_prompts=(
            "What is the home office equipment stipend and reimbursement deadline?",
            "How do I submit itemized expense receipts?",
        ),
    ),
    SpaceDefinition(
        slug="it-security",
        name="IT & Security",
        scope="org_wide",
        description=(
            "Entra ID SSO, MFA standards, device encryption, patching, and approved AI use."
        ),
        default_groups=(),
        starter_prompts=(
            "What is the password and MFA policy?",
            "What are the SLA timelines for critical and high security patches?",
            "Are staff allowed to paste internal documents into public AI tools?",
        ),
    ),
    SpaceDefinition(
        slug="general",
        name="General Policies",
        scope="org_wide",
        description="Org-wide announcements, office operations, and general staff references.",
        default_groups=(),
        starter_prompts=(
            "Summarize the key internal policies available to all staff.",
        ),
    ),
    SpaceDefinition(
        slug="sec-ops",
        name="Security Operations",
        scope="department",
        description="Restricted SOC playbooks, P1/P2 containment procedures, and token revocation.",
        default_groups=("sec-ops",),
        starter_prompts=(
            "What are the P1 incident response containment steps?",
            "What are the response SLAs for P1 and P2 security incidents?",
        ),
    ),
    SpaceDefinition(
        slug="engineering",
        name="Engineering & Platform",
        scope="department",
        description=(
            "RKE2 cluster runbooks, Terraform deployment standards, and CI/CD architecture."
        ),
        default_groups=("engineering",),
        starter_prompts=(
            "What are the RKE2 cluster and NetworkPolicy deployment standards?",
        ),
    ),
    SpaceDefinition(
        slug="finance",
        name="Finance & Procurement",
        scope="department",
        description="Budget approvals, vendor onboarding, and restricted financial controls.",
        default_groups=("finance",),
        starter_prompts=(
            "What is the procurement approval workflow for new vendors?",
        ),
    ),
)

SPACE_BY_SLUG: dict[str, SpaceDefinition] = {s.slug: s for s in DEFAULT_SPACES}

_SLUG_RE = re.compile(r"[^a-z0-9-]+")


def normalize_space_slug(raw: str | None) -> str:
    """Normalize a space identifier into a safe lowercase slug."""
    if not raw or not raw.strip():
        return "general"
    slug = _SLUG_RE.sub("-", raw.strip().lower()).strip("-")
    return slug[:48] or "general"
