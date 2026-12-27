"""Restaurant discovery & menu endpoints with sanitization, FoodGuard, SmartRank & TrustLens."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_optional_user
from app.config import get_settings
from app.db.models import Dish, Restaurant, User, UserAddress
from app.db.session import get_db
from app.engines.eta import CITY_DEFAULT_COORDS, calculate_eta
from app.engines.foodguard import evaluate_dish_safety, normalize_allergens, strictest_diet
from app.engines.smartrank import deduplicate_ranked_dishes, score_dish, score_restaurant
from app.engines.trustlens import build_trustlens_explanation
from app.security.sanitizer import sanitize_untrusted_description

router = APIRouter(prefix="/api/v1/restaurants", tags=["restaurants"])


def _resolve_coords(
    db: Session,
    *,
    city: str,
    user: User | None,
    user_lat: float | None,
    user_lng: float | None,
) -> tuple[float, float, bool]:
    if user_lat is not None and user_lng is not None:
        return user_lat, user_lng, False
    if user is not None:
        addr = (
            db.execute(
                select(UserAddress)
                .where(
                    UserAddress.user_id == user.id,
                    func.lower(UserAddress.city) == city.strip().lower(),
                )
                .order_by(UserAddress.is_default.desc())
            )
            .scalars()
            .first()
        )
        if addr is not None:
            return addr.lat, addr.lng, False
    lat, lng = CITY_DEFAULT_COORDS.get(city, (12.9756, 77.6066))
    return lat, lng, True


def _serialize_restaurant(
    restaurant: Restaurant,
    *,
    dest_lat: float,
    dest_lng: float,
    used_default_coords: bool,
) -> dict[str, object]:
    settings = get_settings()
    safe_desc, flagged_by_scan, flag_types = sanitize_untrusted_description(restaurant.description)
    db_flag_types = [f.flag_type for f in restaurant.security_flags]
    all_flags = sorted(set(flag_types) | set(db_flag_types))
    is_flagged = flagged_by_scan or bool(db_flag_types)
    eta = calculate_eta(
        restaurant_lat=restaurant.lat,
        restaurant_lng=restaurant.lng,
        dest_lat=dest_lat,
        dest_lng=dest_lng,
        prep_minutes=18,
        avg_speed_kmh=settings.eta_avg_speed_kmh,
        buffer_minutes=settings.eta_buffer_minutes,
        used_default_city_coords=used_default_coords,
    )
    rank = score_restaurant(
        rating=float(restaurant.rating),
        price_band=restaurant.price_band,
        is_open=restaurant.is_open,
        security_flagged=is_flagged,
        eta_minutes=eta.total_minutes,
    )
    return {
        "id": restaurant.id,
        "name": restaurant.name,
        "city": restaurant.city,
        "cuisine": restaurant.cuisine,
        "description": safe_desc,
        "untrusted_data": True,
        "security_flagged": is_flagged,
        "security_flag_types": all_flags,
        "lat": restaurant.lat,
        "lng": restaurant.lng,
        "rating": float(restaurant.rating),
        "open_hours": restaurant.open_hours,
        "is_open": restaurant.is_open,
        "price_band": restaurant.price_band,
        "smartrank_score": rank,
        "estimated_eta_minutes": eta.total_minutes,
        "eta_breakdown": eta.to_dict(),
    }


@router.get("")
def list_restaurants(
    city: str | None = Query(default=None),
    cuisine: str | None = Query(default=None),
    query: str | None = Query(default=None),
    open_only: bool = Query(default=True),
    price_band: int | None = Query(default=None, ge=1, le=4),
    user_lat: float | None = Query(default=None, ge=-90, le=90),
    user_lng: float | None = Query(default=None, ge=-180, le=180),
    limit: int = Query(default=20, ge=1, le=120),
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    effective_city = city or (current_user.default_city if current_user else None)
    stmt = select(Restaurant).options(selectinload(Restaurant.security_flags))
    if effective_city:
        stmt = stmt.where(func.lower(Restaurant.city) == effective_city.strip().lower())
    if cuisine:
        stmt = stmt.where(func.lower(Restaurant.cuisine) == cuisine.strip().lower())
    if query:
        q_like = f"%{query.strip().lower()}%"
        stmt = stmt.where(
            func.lower(Restaurant.name).like(q_like)
            | func.lower(Restaurant.cuisine).like(q_like)
        )
    if open_only:
        stmt = stmt.where(Restaurant.is_open.is_(True))
    if price_band is not None:
        stmt = stmt.where(Restaurant.price_band == price_band)

    restaurants = db.execute(stmt).scalars().all()
    results = []
    for r in restaurants:
        dlat, dlng, used_def = _resolve_coords(
            db, city=r.city, user=current_user, user_lat=user_lat, user_lng=user_lng
        )
        results.append(
            _serialize_restaurant(
                r, dest_lat=dlat, dest_lng=dlng, used_default_coords=used_def
            )
        )
    results.sort(key=lambda x: (-float(x["smartrank_score"]), -float(x["rating"]), str(x["id"])))
    exact_match = True
    note = None
    if query and not results:
        exact_match = False
        note = (
            f"No restaurant matched '{query}'"
            + (f" in {effective_city}." if effective_city else ".")
            + " Note: official catalog IDs and names are preserved unmodified."
        )
    return {
        "count": len(results[:limit]),
        "total_matching": len(results),
        "city": effective_city,
        "exact_match": exact_match,
        "note": note,
        "restaurants": results[:limit],
    }


@router.get("/{restaurant_id}/menu")
def get_restaurant_menu(
    restaurant_id: str,
    veg_type: str | None = Query(default=None, pattern="^(veg|egg|nonveg)$"),
    diet: str | None = Query(default=None, pattern="^(veg|egg|eggetarian|nonveg|jain)$"),
    jain_only: bool = Query(default=False),
    exclude_allergens: list[str] = Query(default_factory=list),
    max_price: int | None = Query(default=None, gt=0),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    max_spice: int | None = Query(default=None, ge=0, le=5),
    rank_preset: str = Query(default="balanced", pattern="^(balanced|fastest|cheapest|best_rated)$"),
    deduplicate: bool = Query(default=False),
    user_lat: float | None = Query(default=None, ge=-90, le=90),
    user_lng: float | None = Query(default=None, ge=-180, le=180),
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    restaurant = db.execute(
        select(Restaurant)
        .options(selectinload(Restaurant.security_flags))
        .where(Restaurant.id == restaurant_id.strip().upper())
    ).scalar_one_or_none()
    if restaurant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "RESTAURANT_NOT_FOUND", "message": f"Restaurant '{restaurant_id}' not found."},
        )

    settings = get_settings()
    dlat, dlng, used_def = _resolve_coords(
        db, city=restaurant.city, user=current_user, user_lat=user_lat, user_lng=user_lng
    )
    rest_meta = _serialize_restaurant(
        restaurant, dest_lat=dlat, dest_lng=dlng, used_default_coords=used_def
    )
    is_flagged = bool(rest_meta["security_flagged"])

    effective_diet = strictest_diet(current_user.diet if current_user else None, diet)
    user_allergens = set(current_user.allergens) if current_user else set()
    extra_excluded = normalize_allergens(exclude_allergens)
    user_budget = current_user.default_budget if current_user else None
    effective_budget_ceiling = max_price if max_price is not None else user_budget

    dishes = (
        db.execute(select(Dish).where(Dish.restaurant_id == restaurant.id).order_by(Dish.id))
        .scalars()
        .all()
    )

    items: list[dict[str, object]] = []
    filtered_out = 0
    for d in dishes:
        if veg_type and d.veg_type != veg_type:
            filtered_out += 1
            continue
        if jain_only and not d.jain_friendly:
            filtered_out += 1
            continue
        if min_spice is not None and d.spice_level < min_spice:
            filtered_out += 1
            continue
        if max_spice is not None and d.spice_level > max_spice:
            filtered_out += 1
            continue

        eta = calculate_eta(
            restaurant_lat=restaurant.lat,
            restaurant_lng=restaurant.lng,
            dest_lat=dlat,
            dest_lng=dlng,
            prep_minutes=d.prep_minutes,
            avg_speed_kmh=settings.eta_avg_speed_kmh,
            buffer_minutes=settings.eta_buffer_minutes,
            used_default_city_coords=used_def,
        )
        fg = evaluate_dish_safety(
            dish_veg_type=d.veg_type,
            dish_jain_friendly=d.jain_friendly,
            dish_allergens=d.allergens,
            dish_price=d.price,
            restaurant_is_open=restaurant.is_open,
            restaurant_name=restaurant.name,
            user_diet=effective_diet,
            user_allergens=user_allergens,
            extra_excluded_allergens=extra_excluded,
            max_total=max_price,
            eta_minutes=eta.total_minutes,
            high_value_threshold_inr=settings.high_value_threshold_inr,
        )
        # On direct menu browse, exclude items that violate explicit filters (diet/allergen/max_price)
        hard_filter_violations = [v for v in fg.violations if v.code != "RESTAURANT_CLOSED"]
        if (diet or jain_only or exclude_allergens or max_price or current_user) and hard_filter_violations:
            filtered_out += 1
            continue

        sr = score_dish(
            dish_rating=float(d.rating),
            restaurant_rating=float(restaurant.rating),
            eta_minutes=eta.total_minutes,
            price=d.price,
            spice_level=d.spice_level,
            security_flagged=is_flagged,
            preset=rank_preset,
            budget_ceiling=effective_budget_ceiling,
        )
        budget_warning = (
            f"Dish price ₹{d.price} exceeds your saved profile budget ₹{user_budget}."
            if user_budget is not None and max_price is None and d.price > user_budget
            else None
        )
        items.append(
            {
                "id": d.id,
                "restaurant_id": d.restaurant_id,
                "restaurant_name": restaurant.name,
                "name": d.name,
                "veg_type": d.veg_type,
                "jain_friendly": d.jain_friendly,
                "spice_level": d.spice_level,
                "allergens": list(d.allergens),
                "price": d.price,
                "prep_minutes": d.prep_minutes,
                "eta_minutes": eta.total_minutes,
                "rating": float(d.rating),
                "smartrank_score": sr.total_score,
                "within_user_budget": (
                    d.price <= user_budget if user_budget is not None else None
                ),
                "budget_warning": budget_warning,
                "orderable": restaurant.is_open and fg.passed,
                "trust_lens": build_trustlens_explanation(
                    foodguard=fg,
                    smartrank=sr,
                    eta=eta,
                    delivery_fee_inr=settings.delivery_fee_inr,
                    tax_rate_percent=settings.tax_rate_percent,
                    security_flagged=is_flagged,
                    budget_warning=budget_warning,
                ),
            }
        )

    items.sort(
        key=lambda x: (
            -float(x["smartrank_score"]),
            -float(x["rating"]),
            int(x["eta_minutes"]),
            int(x["price"]),
            str(x["id"]),
        )
    )
    if deduplicate:
        items = deduplicate_ranked_dishes(items)

    return {
        "restaurant": rest_meta,
        "can_accept_orders": restaurant.is_open,
        "applied_diet": effective_diet,
        "effective_budget_ceiling": effective_budget_ceiling,
        "excluded_allergens": sorted(user_allergens | extra_excluded),
        "filtered_out_count": filtered_out,
        "dishes_count": len(items),
        "dishes": items,
    }
