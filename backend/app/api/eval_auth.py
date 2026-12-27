"""Eval token endpoint: POST /api/eval/token (exact flat request contract)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import User, UserAddress
from app.db.session import get_db
from app.engines.eta import CITY_DEFAULT_COORDS
from app.engines.foodguard import normalize_diet
from app.schemas.commerce import EvalTokenRequest, EvalTokenResponse
from app.security.auth_tokens import issue_auth_token

router = APIRouter(prefix="/api/eval", tags=["eval"])


@router.post("/token", response_model=EvalTokenResponse)
def create_eval_token(
    payload: EvalTokenRequest,
    db: Session = Depends(get_db),
) -> EvalTokenResponse:
    """Issue a user-scoped Bearer token for the exact flat challenge profile.

    Request:  {"diet": "veg", "allergens": [], "city": "Chennai", "budget": 500}
    Response: {"token": "..."}
    """
    settings = get_settings()
    if not settings.eval_token_endpoint_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "EVAL_DISABLED", "message": "Eval token endpoint is disabled."},
        )

    canonical_diet = normalize_diet(payload.diet)
    user = User(
        email=None,
        display_name=f"Eval User ({payload.city})",
        diet=canonical_diet,
        allergens=list(dict.fromkeys(payload.allergens)),
        default_city=payload.city,
        default_budget=payload.budget,
        is_demo_profile=False,
    )
    db.add(user)
    db.flush()

    lat, lng = CITY_DEFAULT_COORDS.get(payload.city, (12.9756, 77.6066))
    db.add(
        UserAddress(
            user_id=user.id,
            label="Default",
            address_line=f"{payload.city} City Center (Eval Default)",
            city=payload.city,
            lat=lat,
            lng=lng,
            is_default=True,
        )
    )
    raw_token, _ = issue_auth_token(
        db,
        user_id=user.id,
        scope="eval",
        ttl_seconds=settings.eval_token_ttl_seconds,
    )
    db.commit()
    return EvalTokenResponse(token=raw_token)
