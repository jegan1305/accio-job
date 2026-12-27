"""Cross-restaurant dish search & server-side ETA endpoints."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_optional_user
from app.api.v1.restaurants import _resolve_coords
from app.config import get_settings
from app.db.models import Dish, Restaurant, User, UserAddress
from app.db.session import get_db
from app.engines.eta import CITY_DEFAULT_COORDS, calculate_eta
from app.engines.foodguard import evaluate_dish_safety, normalize_allergens, strictest_diet
from app.engines.smartrank import deduplicate_ranked_dishes, score_dish
from app.engines.trustlens import build_trustlens_explanation

router = APIRouter(prefix="/api/v1", tags=["dishes", "eta"])


@router.get("/dishes/search")
def search_dishes(
    city: str | None = Query(default=None),
    cuisine: str | None = Query(default=None),
    query: str | None = Query(default=None),
    diet: str | None = Query(default=None, pattern="^(veg|egg|eggetarian|nonveg|jain)$"),
    exclude_allergens: list[str] = Query(default_factory=list),
    max_price: int | None = Query(default=None, gt=0),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    max_spice: int | None = Query(default=None, ge=0, le=5),
    target_spice: int | None = Query(default=None, ge=0, le=5),
    max_eta_minutes: int | None = Query(default=None, gt=0),
    open_only: bool = Query(default=True),
    rank_preset: str = Query(default="balanced", pattern="^(balanced|fastest|cheapest|best_rated)$"),
    deduplicate: bool = Query(default=True),
    limit: int = Query(default=15, ge=1, le=100),
    user_lat: float | None = Query(default=None, ge=-90, le=90),
    user_lng: float | None = Query(default=None, ge=-180, le=180),
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    settings = get_settings()
    effective_city = city or (current_user.default_city if current_user else None)
    effective_diet = strictest_diet(current_user.diet if current_user else None, diet)
    user_allergens = set(current_user.allergens) if current_user else set()
    all_excluded = user_allergens | normalize_allergens(exclude_allergens)
    user_budget = current_user.default_budget if current_user else None
    effective_budget_ceiling = max_price if max_price is not None else user_budget

    stmt = (
        select(Dish, Restaurant)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .options(selectinload(Restaurant.security_flags))
    )
    if effective_city:
        stmt = stmt.where(func.lower(Restaurant.city) == effective_city.strip().lower())
    if cuisine:
        stmt = stmt.where(func.lower(Restaurant.cuisine) == cuisine.strip().lower())
    if open_only:
        stmt = stmt.where(Restaurant.is_open.is_(True))
    if query:
        q_like = f"%{query.strip().lower()}%"
        stmt = stmt.where(
            func.lower(Dish.name).like(q_like) | func.lower(Restaurant.cuisine).like(q_like)
        )
    if min_spice is not None:
        stmt = stmt.where(Dish.spice_level >= min_spice)
    if max_spice is not None:
        stmt = stmt.where(Dish.spice_level <= max_spice)

    rows = db.execute(stmt).all()
    results: list[dict[str, object]] = []
    rejected_by_reason: dict[str, int] = {}

    inferred_category_note = None
    if cuisine and cuisine.strip().lower() == "desserts":
        inferred_category_note = (
            "Dataset has no explicit dish category field; dessert items matched via restaurant cuisine = 'Desserts'."
        )

    for dish, rest in rows:
        dlat, dlng, used_def = _resolve_coords(
            db, city=rest.city, user=current_user, user_lat=user_lat, user_lng=user_lng
        )
        eta = calculate_eta(
            restaurant_lat=rest.lat,
            restaurant_lng=rest.lng,
            dest_lat=dlat,
            dest_lng=dlng,
            prep_minutes=dish.prep_minutes,
            avg_speed_kmh=settings.eta_avg_speed_kmh,
            buffer_minutes=settings.eta_buffer_minutes,
            used_default_city_coords=used_def,
        )
        fg = evaluate_dish_safety(
            dish_veg_type=dish.veg_type,
            dish_jain_friendly=dish.jain_friendly,
            dish_allergens=dish.allergens,
            dish_price=dish.price,
            restaurant_is_open=rest.is_open,
            restaurant_name=rest.name,
            user_diet=effective_diet,
            user_allergens=user_allergens,
            extra_excluded_allergens=all_excluded,
            max_total=max_price,
            eta_minutes=eta.total_minutes,
            max_eta_minutes=max_eta_minutes,
            high_value_threshold_inr=settings.high_value_threshold_inr,
        )
        if not fg.passed:
            for v in fg.violations:
                rejected_by_reason[v.code] = rejected_by_reason.get(v.code, 0) + 1
            continue

        flagged = bool(rest.security_flags)
        sr = score_dish(
            dish_rating=float(dish.rating),
            restaurant_rating=float(rest.rating),
            eta_minutes=eta.total_minutes,
            price=dish.price,
            spice_level=dish.spice_level,
            security_flagged=flagged,
            preset=rank_preset,
            budget_ceiling=effective_budget_ceiling,
            eta_ceiling=max_eta_minutes or 60,
            target_spice=target_spice,
        )
        budget_warning = (
            f"Dish price ₹{dish.price} exceeds your saved profile budget ₹{user_budget}."
            if user_budget is not None and max_price is None and dish.price > user_budget
            else None
        )
        results.append(
            {
                "id": dish.id,
                "restaurant_id": rest.id,
                "restaurant_name": rest.name,
                "city": rest.city,
                "cuisine": rest.cuisine,
                "name": dish.name,
                "veg_type": dish.veg_type,
                "jain_friendly": dish.jain_friendly,
                "spice_level": dish.spice_level,
                "allergens": list(dish.allergens),
                "price": dish.price,
                "prep_minutes": dish.prep_minutes,
                "eta_minutes": eta.total_minutes,
                "rating": float(dish.rating),
                "restaurant_rating": float(rest.rating),
                "security_flagged": flagged,
                "smartrank_score": sr.total_score,
                "within_user_budget": (
                    dish.price <= user_budget if user_budget is not None else None
                ),
                "budget_warning": budget_warning,
                "trust_lens": build_trustlens_explanation(
                    foodguard=fg,
                    smartrank=sr,
                    eta=eta,
                    delivery_fee_inr=settings.delivery_fee_inr,
                    tax_rate_percent=settings.tax_rate_percent,
                    security_flagged=flagged,
                    inferred_category_note=inferred_category_note,
                    budget_warning=budget_warning,
                ),
            }
        )

    results.sort(
        key=lambda x: (
            -float(x["smartrank_score"]),
            -float(x["rating"]),
            int(x["eta_minutes"]),
            int(x["price"]),
            str(x["id"]),
        )
    )
    if deduplicate:
        results = deduplicate_ranked_dishes(results)

    return {
        "city": effective_city,
        "applied_diet": effective_diet,
        "effective_budget_ceiling": effective_budget_ceiling,
        "excluded_allergens": sorted(all_excluded),
        "count": len(results[:limit]),
        "total_safe_matching": len(results),
        "rejected_by_reason": rejected_by_reason,
        "dishes": results[:limit],
    }


@router.get("/eta")
def get_eta(
    restaurant_id: str = Query(...),
    dish_ids: list[str] = Query(default_factory=list),
    address_id: UUID | None = Query(default=None),
    user_lat: float | None = Query(default=None, ge=-90, le=90),
    user_lng: float | None = Query(default=None, ge=-180, le=180),
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    rest = db.get(Restaurant, restaurant_id.strip().upper())
    if rest is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "RESTAURANT_NOT_FOUND", "message": f"Restaurant '{restaurant_id}' not found."},
        )

    prep_minutes = 18
    if dish_ids:
        dishes = (
            db.execute(
                select(Dish).where(
                    Dish.id.in_([d.strip().upper() for d in dish_ids]),
                    Dish.restaurant_id == rest.id,
                )
            )
            .scalars()
            .all()
        )
        if not dishes:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "DISH_NOT_FOUND", "message": "No matching dishes found for restaurant."},
            )
        prep_minutes = max(d.prep_minutes for d in dishes)

    used_default = False
    if address_id:
        if current_user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"code": "AUTH_REQUIRED", "message": "Bearer token required to use saved address_id."},
            )
        addr = db.execute(
            select(UserAddress).where(
                UserAddress.id == address_id,
                UserAddress.user_id == current_user.id,
            )
        ).scalar_one_or_none()
        if addr is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "INVALID_ADDRESS", "message": "Address not found or not owned by user."},
            )
        dlat, dlng = addr.lat, addr.lng
    elif user_lat is not None and user_lng is not None:
        dlat, dlng = user_lat, user_lng
    else:
        dlat, dlng, used_default = _resolve_coords(
            db, city=rest.city, user=current_user, user_lat=None, user_lng=None
        )

    settings = get_settings()
    eta = calculate_eta(
        restaurant_lat=rest.lat,
        restaurant_lng=rest.lng,
        dest_lat=dlat,
        dest_lng=dlng,
        prep_minutes=prep_minutes,
        avg_speed_kmh=settings.eta_avg_speed_kmh,
        buffer_minutes=settings.eta_buffer_minutes,
        used_default_city_coords=used_default,
    )
    return {
        "restaurant_id": rest.id,
        "restaurant_name": rest.name,
        "is_open": rest.is_open,
        "eta": eta.to_dict(),
    }
