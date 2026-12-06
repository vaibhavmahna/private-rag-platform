"""Structured JSON audit logging storing cryptographic hashes instead of raw text."""

from __future__ import annotations

import hashlib
import json
import logging
import sys
from collections import deque
from datetime import UTC, datetime
from typing import Any


def sha256_text(value: str | bytes | None) -> str | None:
    """Compute a SHA-256 hex digest for audit correlation without storing raw content."""
    if value is None:
        return None
    raw = value.encode("utf-8") if isinstance(value, str) else value
    return hashlib.sha256(raw).hexdigest()


class AuditLogger:
    """Emits single-line JSON audit records to stdout for Kubernetes/SIEM collection."""

    def __init__(self, logger_name: str = "private_rag.audit", max_history: int = 100) -> None:
        self._logger = logging.getLogger(logger_name)
        self._logger.setLevel(logging.INFO)
        self._logger.propagate = False
        self._recent: deque[dict[str, Any]] = deque(maxlen=max_history)
        if not self._logger.handlers:
            handler = logging.StreamHandler(sys.stdout)
            handler.setFormatter(logging.Formatter("%(message)s"))
            self._logger.addHandler(handler)

    def recent_events(self, limit: int = 50) -> list[dict[str, Any]]:
        """Return most recent hashed audit records (newest first) for governance views."""
        capped = max(1, min(limit, len(self._recent) or 1))
        return list(reversed(list(self._recent)))[:capped]

    def summary_counts(self) -> dict[str, int]:
        """Aggregate action/outcome counts from recent hashed audit events."""
        blocked = sum(
            1 for evt in self._recent if str(evt.get("outcome", "")).startswith("blocked_")
        )
        queries = sum(1 for evt in self._recent if evt.get("action") == "chat_query")
        uploads = sum(1 for evt in self._recent if evt.get("action") == "document_upload")
        return {
            "recent_queries": queries,
            "recent_uploads": uploads,
            "recent_security_blocks": blocked,
        }

    def log_event(
        self,
        *,
        action: str,
        outcome: str,
        actor: str,
        groups: list[str],
        request_id: str | None = None,
        resource_id: str | None = None,
        content_hash: str | None = None,
        answer_hash: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Serialize and emit an audit event. Never accepts or logs raw prompt/doc text."""
        record: dict[str, Any] = {
            "event_type": "audit",
            "timestamp": datetime.now(UTC).isoformat(),
            "action": action,
            "outcome": outcome,
            "actor_hash": sha256_text(actor),
            "group_count": len(groups),
            "groups_hash": sha256_text(",".join(sorted(groups))),
            "request_id": request_id,
            "resource_id": resource_id,
            "content_sha256": content_hash,
            "answer_sha256": answer_hash,
            "details": details or {},
        }
        self._recent.append(record)
        self._logger.info(json.dumps(record, sort_keys=True, separators=(",", ":")))
        return record


audit_logger = AuditLogger()
