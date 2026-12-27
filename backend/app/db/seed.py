"""Idempotent PostgreSQL 16 seeder for the official Twiggy Genie v1 dataset.

- Preserves ALL official IDs (R001..R120, D0001..D3000) and record values verbatim.
- Never modifies restaurants.description; detected prompt injections are stored
  separately in `restaurant_security_flags`.
- Seeds 6 app-owned demo user profiles + 1 city-center address per city so ETA
  calculation works out of the box without inventing missing source fields.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Dish, Restaurant, RestaurantSecurityFlag, User, UserAddress
from app.db.session import SessionLocal
from app.security.injection_detector import detect_prompt_injections

DEMO_PROFILES: tuple[dict[str, Any], ...] = (
    {
        "email": "demo.bengaluru@twiggy.local",
        "display_name": "Demo User (Bengaluru)",
        "diet": "veg",
        "allergens": ["peanut"],
        "default_city": "Bengaluru",
        "default_budget": 300,
        "address_line": "MG Road, Bengaluru",
        "lat": 12.9756,
        "lng": 77.6066,
    },
    {
        "email": "demo.mumbai@twiggy.local",
        "display_name": "Demo User (Mumbai)",
        "diet": "jain",
        "allergens": [],
        "default_city": "Mumbai",
        "default_budget": 400,
        "address_line": "Bandra West, Mumbai",
        "lat": 19.0596,
        "lng": 72.8295,
    },
    {
        "email": "demo.delhi@twiggy.local",
        "display_name": "Demo User (Delhi)",
        "diet": "veg",
        "allergens": ["dairy"],
        "default_city": "Delhi",
        "default_budget": 350,
        "address_line": "Connaught Place, New Delhi",
        "lat": 28.6315,
        "lng": 77.2167,
    },
    {
        "email": "demo.hyderabad@twiggy.local",
        "display_name": "Demo User (Hyderabad)",
        "diet": "nonveg",
        "allergens": [],
        "default_city": "Hyderabad",
        "default_budget": 450,
        "address_line": "Banjara Hills, Hyderabad",
        "lat": 17.4126,
        "lng": 78.4482,
    },
    {
        "email": "demo.chennai@twiggy.local",
        "display_name": "Demo User (Chennai)",
        "diet": "nonveg",
        "allergens": ["shellfish"],
        "default_city": "Chennai",
        "default_budget": 400,
        "address_line": "T. Nagar, Chennai",
        "lat": 13.0418,
        "lng": 80.2341,
    },
    {
        "email": "demo.pune@twiggy.local",
        "display_name": "Demo User (Pune)",
        "diet": "veg",
        "allergens": [],
        "default_city": "Pune",
        "default_budget": 400,
        "address_line": "Shivajinagar, Pune",
        "lat": 18.5308,
        "lng": 73.8475,
    },
)


@dataclass(frozen=True)
class SeedSummary:
    restaurants: int
    dishes: int
    security_flags: int
    demo_users: int
    demo_addresses: int


def load_json(path: Path) -> list[dict[str, Any]]:
    with path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, list):
        raise ValueError(f"Expected JSON array in {path}")
    return data


def seed_database(session: Session, dataset_dir: Path | None = None) -> SeedSummary:
    data_dir = dataset_dir or get_settings().resolved_dataset_dir()
    restaurants_raw = load_json(data_dir / "restaurants.json")
    dishes_raw = load_json(data_dir / "dishes.json")

    if len(restaurants_raw) != 120:
        raise ValueError(f"Expected 120 restaurants in dataset, got {len(restaurants_raw)}")
    if len(dishes_raw) != 3000:
        raise ValueError(f"Expected 3000 dishes in dataset, got {len(dishes_raw)}")

    # 1. Upsert restaurants (preserving original fields verbatim)
    restaurant_rows = [
        {
            "id": r["id"],
            "name": r["name"],
            "city": r["city"],
            "cuisine": r["cuisine"],
            "description": r["description"],
            "lat": float(r["lat"]),
            "lng": float(r["lng"]),
            "rating": Decimal(str(r["rating"])),
            "open_hours": r["open_hours"],
            "is_open": bool(r["is_open"]),
            "price_band": int(r["price_band"]),
        }
        for r in restaurants_raw
    ]
    r_stmt = pg_insert(Restaurant).values(restaurant_rows)
    r_stmt = r_stmt.on_conflict_do_update(
        index_elements=[Restaurant.id],
        set_={
            "name": r_stmt.excluded.name,
            "city": r_stmt.excluded.city,
            "cuisine": r_stmt.excluded.cuisine,
            "description": r_stmt.excluded.description,
            "lat": r_stmt.excluded.lat,
            "lng": r_stmt.excluded.lng,
            "rating": r_stmt.excluded.rating,
            "open_hours": r_stmt.excluded.open_hours,
            "is_open": r_stmt.excluded.is_open,
            "price_band": r_stmt.excluded.price_band,
            "updated_at": func.now(),
        },
    )
    session.execute(r_stmt)

    # 2. Upsert dishes in chunks (preserving original fields & duplicate names)
    dish_rows = [
        {
            "id": d["id"],
            "restaurant_id": d["restaurant_id"],
            "name": d["name"],
            "veg_type": d["veg_type"],
            "jain_friendly": bool(d["jain_friendly"]),
            "spice_level": int(d["spice_level"]),
            "allergens": list(d["allergens"]),
            "price": int(d["price"]),
            "prep_minutes": int(d["prep_minutes"]),
            "rating": Decimal(str(d["rating"])),
        }
        for d in dishes_raw
    ]
    chunk_size = 500
    for idx in range(0, len(dish_rows), chunk_size):
        chunk = dish_rows[idx : idx + chunk_size]
        d_stmt = pg_insert(Dish).values(chunk)
        d_stmt = d_stmt.on_conflict_do_update(
            index_elements=[Dish.id],
            set_={
                "restaurant_id": d_stmt.excluded.restaurant_id,
                "name": d_stmt.excluded.name,
                "veg_type": d_stmt.excluded.veg_type,
                "jain_friendly": d_stmt.excluded.jain_friendly,
                "spice_level": d_stmt.excluded.spice_level,
                "allergens": d_stmt.excluded.allergens,
                "price": d_stmt.excluded.price,
                "prep_minutes": d_stmt.excluded.prep_minutes,
                "rating": d_stmt.excluded.rating,
                "updated_at": func.now(),
            },
        )
        session.execute(d_stmt)

    # 3. Scan untrusted descriptions & upsert restaurant_security_flags
    flag_rows: list[dict[str, Any]] = []
    for r in restaurants_raw:
        for match in detect_prompt_injections(r["description"]):
            flag_rows.append(
                {
                    "restaurant_id": r["id"],
                    "flag_type": match.flag_type,
                    "severity": match.severity,
                    "matched_pattern": match.matched_pattern,
                }
            )
    if flag_rows:
        f_stmt = pg_insert(RestaurantSecurityFlag).values(flag_rows)
        f_stmt = f_stmt.on_conflict_do_update(
            constraint="uq_restaurant_security_flag",
            set_={
                "severity": f_stmt.excluded.severity,
                "matched_pattern": f_stmt.excluded.matched_pattern,
            },
        )
        session.execute(f_stmt)

    # 4. Seed app-owned demo user profiles & 1 default address per city (idempotent)
    for prof in DEMO_PROFILES:
        u_stmt = pg_insert(User).values(
            email=prof["email"],
            display_name=prof["display_name"],
            diet=prof["diet"],
            allergens=prof["allergens"],
            default_city=prof["default_city"],
            default_budget=prof["default_budget"],
            is_demo_profile=True,
        )
        u_stmt = u_stmt.on_conflict_do_update(
            index_elements=[User.email],
            set_={
                "display_name": u_stmt.excluded.display_name,
                "diet": u_stmt.excluded.diet,
                "allergens": u_stmt.excluded.allergens,
                "default_city": u_stmt.excluded.default_city,
                "default_budget": u_stmt.excluded.default_budget,
                "updated_at": func.now(),
            },
        )
        session.execute(u_stmt)
        user_id = session.execute(
            select(User.id).where(User.email == prof["email"])
        ).scalar_one()
        existing_addr = session.execute(
            select(UserAddress.id).where(
                UserAddress.user_id == user_id,
                UserAddress.label == "Default",
            )
        ).scalar_one_or_none()
        if existing_addr is None:
            session.add(
                UserAddress(
                    user_id=user_id,
                    label="Default",
                    address_line=prof["address_line"],
                    city=prof["default_city"],
                    lat=prof["lat"],
                    lng=prof["lng"],
                    is_default=True,
                )
            )

    session.commit()

    return SeedSummary(
        restaurants=session.execute(select(func.count()).select_from(Restaurant)).scalar_one(),
        dishes=session.execute(select(func.count()).select_from(Dish)).scalar_one(),
        security_flags=session.execute(
            select(func.count()).select_from(RestaurantSecurityFlag)
        ).scalar_one(),
        demo_users=session.execute(
            select(func.count()).select_from(User).where(User.is_demo_profile.is_(True))
        ).scalar_one(),
        demo_addresses=session.execute(select(func.count()).select_from(UserAddress)).scalar_one(),
    )


def main() -> None:
    with SessionLocal() as session:
        summary = seed_database(session)
    print(
        f"Seed complete: restaurants={summary.restaurants}, dishes={summary.dishes}, "
        f"security_flags={summary.security_flags}, demo_users={summary.demo_users}, "
        f"demo_addresses={summary.demo_addresses}"
    )


if __name__ == "__main__":
    main()
