"""Security audit log inspection endpoint (never returns raw tokens)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.models import RestaurantSecurityFlag, SecurityAuditLog, User
from app.db.session import get_db

router = APIRouter(prefix="/api/v1/security", tags=["security"])


@router.get("/flagged-restaurants")
def list_flagged_restaurants(db: Session = Depends(get_db)) -> list[dict[str, object]]:
    flags = (
        db.execute(
            select(RestaurantSecurityFlag).order_by(
                RestaurantSecurityFlag.restaurant_id, RestaurantSecurityFlag.flag_type
            )
        )
        .scalars()
        .all()
    )
    return [
        {
            "restaurant_id": f.restaurant_id,
            "flag_type": f.flag_type,
            "severity": f.severity,
            "detected_at": f.detected_at.isoformat(),
        }
        for f in flags
    ]


@router.get("/audit-logs")
def list_audit_logs(
    limit: int = Query(default=50, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    """Return security audit events strictly scoped to the authenticated user."""
    logs = (
        db.execute(
            select(SecurityAuditLog)
            .where(SecurityAuditLog.user_id == current_user.id)
            .order_by(SecurityAuditLog.created_at.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    return [
        {
            "id": l.id,
            "event_category": l.event_category,
            "severity": l.severity,
            "source_entity": l.source_entity,
            "details": l.details,
            "created_at": l.created_at.isoformat(),
        }
        for l in logs
    ]
