"""Unit tests for PII/PHI redaction."""

from src.security.pii import redact_pii


def test_redacts_all_supported_identifiers() -> None:
    sample = (
        "Contact jane.doe@hospital.ca or call +1 (416) 555-0199. "
        "OHIP: 1234-567-890-AB, SIN: 046-454-286, MRN-9948271."
    )
    res = redact_pii(sample)

    assert "jane.doe@hospital.ca" not in res.text
    assert "555-0199" not in res.text
    assert "1234-567-890-AB" not in res.text
    assert "046-454-286" not in res.text
    assert "MRN-9948271" not in res.text

    assert "[REDACTED:EMAIL]" in res.text
    assert "[REDACTED:PHONE]" in res.text
    assert "[REDACTED:HEALTH_CARD]" in res.text
    assert "[REDACTED:SIN]" in res.text
    assert "[REDACTED:MRN]" in res.text
    assert res.total_redactions == 5


def test_redacts_unlabeled_ohip_and_luhn_valid_sin() -> None:
    # 130-692-544 is a mathematically Luhn-valid synthetic Canadian SIN
    text = "Patient card 5555-123-456-CD and identifier 130-692-544."
    res = redact_pii(text)
    assert "5555-123-456-CD" not in res.text
    assert "130-692-544" not in res.text
    assert res.counts.get("health_card") == 1
    assert res.counts.get("sin") == 1


def test_preserves_normal_policy_numbers_and_text() -> None:
    text = "Policy IT-SEC-001 requires 16-character passwords and MFA within 48 hours."
    res = redact_pii(text)
    assert res.text == text
    assert res.total_redactions == 0
