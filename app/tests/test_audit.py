"""Unit tests verifying audit logs store SHA-256 hashes and never raw text."""

import json

from src.security.audit import AuditLogger, sha256_text


def test_audit_log_hashes_sensitive_fields() -> None:
    logger = AuditLogger("private_rag.audit.test")
    secret_question = "What is Jane Doe's OHIP 1234-567-890-AB?"
    secret_answer = "Restricted answer text"
    actor = "alice@company.internal"

    record = logger.log_event(
        action="chat_query",
        outcome="success",
        actor=actor,
        groups=["rag-users"],
        request_id="req-123",
        content_hash=sha256_text(secret_question),
        answer_hash=sha256_text(secret_answer),
        details={"chunk_count": 2},
    )

    serialized = json.dumps(record)
    assert secret_question not in serialized
    assert secret_answer not in serialized
    assert actor not in serialized
    assert record["actor_hash"] == sha256_text(actor)
    assert record["content_sha256"] == sha256_text(secret_question)
    assert record["answer_sha256"] == sha256_text(secret_answer)
    assert record["event_type"] == "audit"
