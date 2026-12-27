"""Cryptographically secure Bearer token issuance & hashing (auth_tokens)."""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AuthToken, User


def hash_token(raw_token: str) -> str:
    """Return lowercase hex SHA-256 hash of an opaque Bearer token."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def issue_auth_token(
    session: Session,
    *,
    user_id: UUID,
    scope: str = "eval",
    ttl_seconds: int = 3600,
) -> tuple[str, AuthToken]:
    """Mint a cryptographically random opaque token, store only its SHA-256 hash."""
    raw_token = secrets.token_urlsafe(32)
    token_row = AuthToken(
        user_id=user_id,
        token_hash=hash_token(raw_token),
        token_scope=scope,
        expires_at=datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds),
    )
    session.add(token_row)
    session.flush()
    return raw_token, token_row


def resolve_user_from_bearer(session: Session, raw_token: str) -> User | None:
    """Validate an opaque Bearer token and return its owner User if active."""
    if not raw_token or len(raw_token) < 16:
        return None
    token_hash = hash_token(raw_token)
    now = datetime.now(timezone.utc)
    stmt = (
        select(User)
        .join(AuthToken, AuthToken.user_id == User.id)
        .where(
            AuthToken.token_hash == token_hash,
            AuthToken.revoked_at.is_(None),
            AuthToken.expires_at > now,
        )
    )
    return session.execute(stmt).scalar_one_or_none()
