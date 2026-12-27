"""FastAPI auth & DB dependencies."""

from __future__ import annotations

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.db.models import User
from app.db.session import get_db
from app.security.auth_tokens import resolve_user_from_bearer


def get_current_user(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> User:
    """Validate Authorization: Bearer <token> and bind owner User strictly."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "AUTH_REQUIRED", "message": "Missing Bearer token."},
            headers={"WWW-Authenticate": "Bearer"},
        )
    raw_token = authorization[len("Bearer ") :].strip()
    user = resolve_user_from_bearer(db, raw_token)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_TOKEN", "message": "Invalid, revoked, or expired token."},
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def get_optional_user(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> User | None:
    if not authorization or not authorization.startswith("Bearer "):
        return None
    raw_token = authorization[len("Bearer ") :].strip()
    return resolve_user_from_bearer(db, raw_token)
