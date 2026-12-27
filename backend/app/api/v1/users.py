"""User profile & demo profile endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_current_user
from app.db.models import User
from app.db.session import get_db
from app.schemas.commerce import AddressOut, UserOut

router = APIRouter(prefix="/api/v1/users", tags=["users"])


def _serialize_user(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        display_name=user.display_name,
        diet=user.diet,
        allergens=list(user.allergens),
        default_city=user.default_city,
        default_budget=user.default_budget,
        is_demo_profile=user.is_demo_profile,
        addresses=[
            AddressOut(
                id=a.id,
                label=a.label,
                address_line=a.address_line,
                city=a.city,
                lat=a.lat,
                lng=a.lng,
                is_default=a.is_default,
            )
            for a in user.addresses
        ],
    )


@router.get("/me", response_model=UserOut)
def get_me(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserOut:
    user = db.execute(
        select(User)
        .options(selectinload(User.addresses))
        .where(User.id == current_user.id)
    ).scalar_one()
    return _serialize_user(user)


@router.get("/demo", response_model=list[UserOut])
def list_demo_users(db: Session = Depends(get_db)) -> list[UserOut]:
    users = (
        db.execute(
            select(User)
            .options(selectinload(User.addresses))
            .where(User.is_demo_profile.is_(True))
            .order_by(User.default_city)
        )
        .scalars()
        .all()
    )
    return [_serialize_user(u) for u in users]
