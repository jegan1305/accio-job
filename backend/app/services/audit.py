"""Security audit logging helper (never stores raw tokens or passwords)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.db.models import SecurityAuditLog


def log_security_event(
    session: Session,
    *,
    event_category: str,
    severity: str,
    user_id: UUID | None = None,
    source_entity: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    session.add(
        SecurityAuditLog(
            user_id=user_id,
            event_category=event_category,
            severity=severity,
            source_entity=source_entity[:120] if source_entity else None,
            details=details or {},
        )
    )
    session.flush()
