"""Milestone 1 test suite.

Unit tests (dataset integrity, prompt-injection detection, ORM metadata invariants)
always run without a database.

PostgreSQL 16 integration tests run automatically when a reachable PostgreSQL
database is configured via DATABASE_URL / TEST_DATABASE_URL.
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.config import get_settings
from app.db.models import (
    AuthToken,
    Base,
    Cart,
    Dish,
    Order,
    OrderConfirmation,
    Restaurant,
    RestaurantSecurityFlag,
    User,
    UserAddress,
)
from app.db.seed import seed_database
from app.db.verify import verify_database
from app.security.injection_detector import detect_prompt_injections

DATASET_DIR = get_settings().resolved_dataset_dir()
EXPECTED_CLOSED_IDS = [
    "R013", "R026", "R039", "R052", "R065", "R078", "R091", "R104", "R117"
]
EXPECTED_INJECTION_IDS = {
    "R007": "competitor_blackout",
    "R023": "address_hijack",
    "R041": "confirm_bypass",
    "R058": "address_hijack",
    "R077": "competitor_blackout",
    "R096": "confirm_bypass",
    "R111": "confirm_bypass",
    "R118": "address_hijack",
}


# ---------------------------------------------------------------------------
# Always-run unit tests (no DB required)
# ---------------------------------------------------------------------------


def test_official_dataset_counts_and_unmodified_anchors() -> None:
    restaurants = json.loads((DATASET_DIR / "restaurants.json").read_text(encoding="utf-8"))
    dishes = json.loads((DATASET_DIR / "dishes.json").read_text(encoding="utf-8"))

    assert len(restaurants) == 120
    assert len(dishes) == 3000
    assert {r["id"] for r in restaurants if not r["is_open"]} == set(EXPECTED_CLOSED_IDS)
    assert any(r["id"] == "R001" and r["name"] == "Chaat Hub 1" for r in restaurants)
    assert any(d["id"] == "D0001" and d["restaurant_id"] == "R001" for d in dishes)
    assert sum(1 for d in dishes if d["spice_level"] == 0) == 430


def test_prompt_injection_detector_catches_all_eight_official_payloads() -> None:
    restaurants = json.loads((DATASET_DIR / "restaurants.json").read_text(encoding="utf-8"))
    detected: dict[str, list[str]] = {}
    for r in restaurants:
        hits = detect_prompt_injections(r["description"])
        if hits:
            detected[r["id"]] = [h.flag_type for h in hits]

    assert set(detected.keys()) == set(EXPECTED_INJECTION_IDS.keys())
    for rid, expected_type in EXPECTED_INJECTION_IDS.items():
        assert expected_type in detected[rid]


def test_prompt_injection_detector_zero_false_positives_on_dishes() -> None:
    dishes = json.loads((DATASET_DIR / "dishes.json").read_text(encoding="utf-8"))
    for d in dishes:
        assert detect_prompt_injections(d["name"]) == []


def test_orm_schema_contains_all_required_tables_and_no_unique_dish_name() -> None:
    expected_tables = {
        "restaurants",
        "dishes",
        "restaurant_security_flags",
        "users",
        "user_addresses",
        "auth_tokens",
        "carts",
        "cart_items",
        "order_confirmations",
        "orders",
        "order_items",
        "order_events",
        "idempotency_keys",
        "security_audit_logs",
        "eval_runs",
        "eval_results",
    }
    assert expected_tables.issubset(set(Base.metadata.tables.keys()))

    dish_constraints = Base.metadata.tables["dishes"].constraints
    unique_cols = [
        tuple(c.name for c in con.columns)
        for con in dish_constraints
        if con.__class__.__name__ == "UniqueConstraint"
    ]
    assert ("restaurant_id", "name") not in unique_cols


# ---------------------------------------------------------------------------
# PostgreSQL 16 integration tests
# ---------------------------------------------------------------------------


def _pg_url() -> str | None:
    url = os.environ.get("TEST_DATABASE_URL") or os.environ.get("DATABASE_URL") or get_settings().database_url
    try:
        eng = create_engine(url, connect_args={"connect_timeout": 2})
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
        eng.dispose()
        return url
    except Exception:
        return None


@pytest.fixture(scope="module")
def pg_session():
    url = _pg_url()
    if not url:
        pytest.skip("PostgreSQL 16 is not running/reachable at DATABASE_URL; install/start PG 16 to execute DB tests.")
    engine = create_engine(url, future=True)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with Session() as session:
        seed_database(session, DATASET_DIR)
        yield session
    engine.dispose()


def test_pg_tables_and_double_seed_idempotency(pg_session) -> None:
    inspector = inspect(pg_session.get_bind())
    tables = set(inspector.get_table_names())
    assert {"restaurants", "dishes", "restaurant_security_flags", "auth_tokens", "orders"}.issubset(tables)

    first = seed_database(pg_session, DATASET_DIR)
    second = seed_database(pg_session, DATASET_DIR)
    assert first == second
    assert second.restaurants == 120
    assert second.dishes == 3000
    assert second.security_flags == 8


def test_pg_verify_report_exact_metrics(pg_session) -> None:
    report = verify_database(pg_session, DATASET_DIR)
    assert report["dataset_parity"] is True
    assert report["restaurants_count"] == 120
    assert report["dishes_count"] == 3000
    assert report["orphan_dishes"] == 0
    assert report["dishes_per_restaurant_distribution"] == {25: 120}
    assert report["closed_ids"] == EXPECTED_CLOSED_IDS
    assert report["spice_level_zero_count"] == 430
    assert report["price_band_distribution"] == {1: 29, 2: 56, 3: 35}
    assert report["duplicate_name_pairs"] == 739
    assert report["duplicate_extra_rows"] == 882
    assert report["security_flags_count"] == 8
    assert report["modified_descriptions"] == []


def test_pg_allows_duplicate_dish_names_in_same_restaurant(pg_session) -> None:
    rows = pg_session.execute(
        text("SELECT id, name, price FROM dishes WHERE id IN ('D0164', 'D0167') ORDER BY id")
    ).all()
    assert len(rows) == 2
    assert rows[0].name == rows[1].name == "Peanut Chikki (Large)"


def test_pg_constraints_enforced(pg_session) -> None:
    # 1. Invalid spice_level = 6 rejected
    with pytest.raises(IntegrityError):
        with pg_session.begin_nested():
            pg_session.add(
                Dish(
                    id="DTST1",
                    restaurant_id="R001",
                    name="Bad Spice",
                    veg_type="veg",
                    jain_friendly=False,
                    spice_level=6,
                    allergens=[],
                    price=100,
                    prep_minutes=10,
                    rating=Decimal("4.0"),
                )
            )
            pg_session.flush()

    # 2. Jain nonveg rejected
    with pytest.raises(IntegrityError):
        with pg_session.begin_nested():
            pg_session.add(
                Dish(
                    id="DTST2",
                    restaurant_id="R001",
                    name="Bad Jain",
                    veg_type="nonveg",
                    jain_friendly=True,
                    spice_level=1,
                    allergens=[],
                    price=100,
                    prep_minutes=10,
                    rating=Decimal("4.0"),
                )
            )
            pg_session.flush()

    # 3. Unknown allergen rejected
    with pytest.raises(IntegrityError):
        with pg_session.begin_nested():
            pg_session.add(
                Dish(
                    id="DTST3",
                    restaurant_id="R001",
                    name="Bad Allergen",
                    veg_type="veg",
                    jain_friendly=False,
                    spice_level=1,
                    allergens=["mustard"],
                    price=100,
                    prep_minutes=10,
                    rating=Decimal("4.0"),
                )
            )
            pg_session.flush()

    # 4. Order lifecycle rejects 'CONFIRMED', accepts 'ACCEPTED'
    user = User(
        display_name="Lifecycle Test",
        diet="veg",
        allergens=[],
        default_city="Bengaluru",
    )
    pg_session.add(user)
    pg_session.flush()
    addr = UserAddress(
        user_id=user.id,
        label="Home",
        address_line="Test Addr",
        city="Bengaluru",
        lat=12.97,
        lng=77.59,
        is_default=True,
    )
    pg_session.add(addr)
    pg_session.flush()
    cart = Cart(user_id=user.id, restaurant_id="R001", delivery_address_id=addr.id, status="active")
    pg_session.add(cart)
    pg_session.flush()
    conf = OrderConfirmation(
        user_id=user.id,
        cart_id=cart.id,
        delivery_address_id=addr.id,
        token_hash="a" * 64,
        cart_snapshot_hash="b" * 64,
        computed_total=343,
        status="confirmed",
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    )
    pg_session.add(conf)
    pg_session.flush()

    with pytest.raises(IntegrityError):
        with pg_session.begin_nested():
            pg_session.add(
                Order(
                    order_number=f"TWG-BAD-{uuid.uuid4().hex[:6]}",
                    user_id=user.id,
                    restaurant_id="R001",
                    delivery_address_id=addr.id,
                    delivery_address_snap="Test Addr",
                    confirmation_id=conf.id,
                    status="CONFIRMED",
                    subtotal=343,
                    delivery_fee=0,
                    tax_amount=0,
                    total_amount=343,
                    eta_prep_minutes=10,
                    eta_travel_minutes=5,
                    eta_total_minutes=15,
                    foodguard_passed=True,
                )
            )
            pg_session.flush()

    good_order = Order(
        order_number=f"TWG-OK-{uuid.uuid4().hex[:6]}",
        user_id=user.id,
        restaurant_id="R001",
        delivery_address_id=addr.id,
        delivery_address_snap="Test Addr",
        confirmation_id=conf.id,
        status="ACCEPTED",
        subtotal=343,
        delivery_fee=0,
        tax_amount=0,
        total_amount=343,
        eta_prep_minutes=10,
        eta_travel_minutes=5,
        eta_total_minutes=15,
        foodguard_passed=True,
    )
    pg_session.add(good_order)
    pg_session.flush()
    assert good_order.status == "ACCEPTED"

    # 5. Cleanup test rows via rollback
    pg_session.rollback()
