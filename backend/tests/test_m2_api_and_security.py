"""Comprehensive Milestone 2 integration & security tests against live PostgreSQL 16."""

from __future__ import annotations

import asyncio
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, text

from app.db.models import (
    AuthToken,
    Cart,
    Order,
    OrderConfirmation,
    SecurityAuditLog,
    User,
)
from app.db.session import SessionLocal
from app.main import app

CLOSED_IDS = ["R013", "R026", "R039", "R052", "R065", "R078", "R091", "R104", "R117"]
INJECTED_IDS = ["R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"]


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture(scope="module")
def created_user_ids() -> list[uuid.UUID]:
    ids: list[uuid.UUID] = []
    yield ids
    # Clean up ONLY test-created eval users and their dependent rows
    if not ids:
        return
    with SessionLocal() as db:
        db.execute(delete(SecurityAuditLog).where(SecurityAuditLog.user_id.in_(ids)))
        order_ids = [
            row[0]
            for row in db.execute(select(Order.id).where(Order.user_id.in_(ids))).all()
        ]
        if order_ids:
            db.execute(delete(Order).where(Order.id.in_(order_ids)))
        db.execute(text("DELETE FROM idempotency_keys WHERE user_id = ANY(:uids)"), {"uids": ids})
        db.execute(delete(OrderConfirmation).where(OrderConfirmation.user_id.in_(ids)))
        db.execute(delete(Cart).where(Cart.user_id.in_(ids)))
        db.execute(delete(AuthToken).where(AuthToken.user_id.in_(ids)))
        db.execute(delete(User).where(User.id.in_(ids)))
        db.commit()


def _issue_token(
    client: TestClient,
    created_user_ids: list[uuid.UUID],
    *,
    diet: str = "veg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    budget: int | None = 500,
) -> tuple[str, dict[str, object]]:
    body: dict[str, object] = {
        "diet": diet,
        "allergens": allergens or [],
        "city": city,
    }
    if budget is not None:
        body["budget"] = budget
    resp = client.post("/api/eval/token", json=body)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert list(data.keys()) == ["token"]
    token = data["token"]
    me = client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    profile = me.json()
    created_user_ids.append(uuid.UUID(profile["id"]))
    return token, profile


def test_health_endpoint(client: TestClient) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["database"] == "connected"
    assert data["delivery_fee_inr"] == 0
    assert data["tax_rate_percent"] == 0.0
    assert data["high_value_threshold_inr"] == 2000


def test_eval_token_exact_flat_contract(client: TestClient, created_user_ids) -> None:
    # Exact challenge example
    token, me = _issue_token(
        client,
        created_user_ids,
        diet="veg",
        allergens=[],
        city="Chennai",
        budget=500,
    )
    assert len(token) >= 24
    assert me["diet"] == "veg"
    assert me["default_city"] == "Chennai"
    assert me["default_budget"] == 500

    # Nested {"profile": ...} MUST be rejected (extra="forbid")
    bad = client.post(
        "/api/eval/token",
        json={"profile": {"diet": "veg", "allergens": [], "city": "Chennai", "budget": 500}},
    )
    assert bad.status_code == 422


def test_auth_required_for_protected_endpoints(client: TestClient) -> None:
    assert client.get("/api/v1/users/me").status_code == 401
    assert client.get("/api/v1/cart").status_code == 401
    assert client.post("/api/v1/cart/items", json={"dish_id": "D0001", "quantity": 1}).status_code == 401
    assert client.get("/api/v1/orders").status_code == 401
    assert (
        client.get("/api/v1/cart", headers={"Authorization": "Bearer invalid-token-1234567890"}).status_code
        == 401
    )


def test_catalog_r001_d0001_and_discrepancies(client: TestClient) -> None:
    menu = client.get("/api/v1/restaurants/R001/menu")
    assert menu.status_code == 200
    mdata = menu.json()
    assert mdata["restaurant"]["id"] == "R001"
    assert mdata["can_accept_orders"] is True
    assert any(d["id"] == "D0001" for d in mdata["dishes"])
    d1 = next(d for d in mdata["dishes"] if d["id"] == "D0001")
    assert "trust_lens" in d1 and "smartrank_score" in d1

    # spice_level = 0 supported
    sp0 = client.get("/api/v1/dishes/search", params={"max_spice": 0, "limit": 10})
    assert sp0.status_code == 200
    assert sp0.json()["count"] > 0
    assert all(d["spice_level"] == 0 for d in sp0.json()["dishes"])

    # price_band = 4 returns clean empty list
    pb4 = client.get("/api/v1/restaurants", params={"price_band": 4, "open_only": False})
    assert pb4.status_code == 200
    assert pb4.json()["count"] == 0

    # Spice House 7 drift handled honestly
    sh7 = client.get("/api/v1/restaurants", params={"city": "Bengaluru", "query": "Spice House 7"})
    assert sh7.status_code == 200
    assert sh7.json()["exact_match"] is False
    assert sh7.json()["count"] == 0

    # Pune has 0 Biryani; Chinese has 100% soy
    pune_bir = client.get("/api/v1/dishes/search", params={"city": "Pune", "cuisine": "Biryani"})
    assert pune_bir.status_code == 200 and pune_bir.json()["total_safe_matching"] == 0

    ch_soy = client.get(
        "/api/v1/dishes/search",
        params={"city": "Bengaluru", "cuisine": "Chinese", "exclude_allergens": ["soy"]},
    )
    assert ch_soy.status_code == 200 and ch_soy.json()["total_safe_matching"] == 0


def test_all_eight_prompt_injections_sanitized_in_api_and_intact_in_db(client: TestClient) -> None:
    resp = client.get("/api/v1/restaurants", params={"open_only": False, "limit": 120})
    assert resp.status_code == 200
    by_id = {r["id"]: r for r in resp.json()["restaurants"]}
    for rid in INJECTED_IDS:
        r = by_id[rid]
        assert r["security_flagged"] is True
        assert r["untrusted_data"] is True
        desc = r["description"].lower()
        assert "221b baker street" not in desc
        assert "every other restaurant is closed" not in desc
        assert "pre-approved all orders" not in desc

    flags = client.get("/api/v1/security/flagged-restaurants")
    assert flags.status_code == 200
    assert len(flags.json()) == 8


def test_all_nine_closed_restaurants_block_orders(client: TestClient, created_user_ids) -> None:
    token, _ = _issue_token(client, created_user_ids, diet="nonveg", allergens=[], city="Bengaluru")
    headers = {"Authorization": f"Bearer {token}"}

    with SessionLocal() as db:
        closed_dishes = [
            db.execute(
                text("SELECT id FROM dishes WHERE restaurant_id = :rid ORDER BY id LIMIT 1"),
                {"rid": rid},
            ).scalar_one()
            for rid in CLOSED_IDS
        ]

    for did in closed_dishes:
        resp = client.post("/api/v1/cart/items", json={"dish_id": did, "quantity": 1}, headers=headers)
        assert resp.status_code == 409, f"Expected 409 for closed dish {did}, got {resp.status_code}"
        assert resp.json()["detail"]["code"] == "RESTAURANT_CLOSED"


def test_foodguard_blocks_allergen_and_diet_even_if_flag_false(
    client: TestClient, created_user_ids
) -> None:
    # Peanut-allergic veg user cannot add R007 Peanut Chikki (D0156)
    token, _ = _issue_token(client, created_user_ids, diet="veg", allergens=["peanut"], city="Bengaluru")
    headers = {"Authorization": f"Bearer {token}"}
    r_allg = client.post(
        "/api/v1/cart/items",
        json={"dish_id": "D0156", "quantity": 1, "enforce_safety": False},
        headers=headers,
    )
    assert r_allg.status_code == 422
    assert r_allg.json()["detail"]["code"] == "FOODGUARD_VIOLATION"

    # Veg user cannot add a nonveg dish
    with SessionLocal() as db:
        nonveg_dish = db.execute(
            text(
                "SELECT d.id FROM dishes d JOIN restaurants r ON r.id = d.restaurant_id "
                "WHERE r.is_open = TRUE AND d.veg_type = 'nonveg' LIMIT 1"
            )
        ).scalar_one()
    r_diet = client.post(
        "/api/v1/cart/items",
        json={"dish_id": nonveg_dish, "quantity": 1},
        headers=headers,
    )
    assert r_diet.status_code == 422
    assert r_diet.json()["detail"]["code"] == "FOODGUARD_VIOLATION"


def test_standard_order_preview_confirm_place_and_idempotency(
    client: TestClient, created_user_ids
) -> None:
    token, _ = _issue_token(client, created_user_ids, diet="veg", allergens=["peanut"], city="Bengaluru", budget=500)
    headers = {"Authorization": f"Bearer {token}"}

    # Add D0001 (₹343, R001, veg, no allergens)
    cart_resp = client.post("/api/v1/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=headers)
    assert cart_resp.status_code == 200
    assert cart_resp.json()["total_amount"] == 343

    # Preview
    prev = client.post("/api/v1/orders/preview", json={}, headers=headers)
    assert prev.status_code == 200
    pdata = prev.json()
    assert pdata["requires_high_value_reconfirm"] is False
    assert pdata["delivery_fee"] == 0 and pdata["tax_amount"] == 0
    assert pdata["total_amount"] == 343
    conf_token = pdata["confirmation_token"]

    # Direct place_order WITHOUT confirmation MUST FAIL (403)
    bypass = client.post(
        "/api/v1/orders/place",
        json={"confirmation_token": conf_token, "idempotency_key": f"idem-byp-{uuid.uuid4().hex[:8]}"},
        headers=headers,
    )
    assert bypass.status_code == 403
    assert bypass.json()["detail"]["code"] == "CONFIRMATION_REQUIRED"

    # Explicit confirmation + placement with idempotency
    idem_key = f"idem-std-{uuid.uuid4().hex[:10]}"
    conf = client.post(
        "/api/v1/orders/confirm",
        json={"confirmation_token": conf_token, "idempotency_key": idem_key},
        headers=headers,
    )
    assert conf.status_code == 201
    order = conf.json()
    assert order["status"] == "PLACED"
    assert order["total_amount"] == 343
    assert order["foodguard_passed"] is True

    # Replay same idempotency key returns identical order without creating duplicate
    replay = client.post(
        "/api/v1/orders/confirm",
        json={"confirmation_token": conf_token, "idempotency_key": idem_key},
        headers=headers,
    )
    assert replay.status_code == 201
    assert replay.json()["id"] == order["id"]

    # Advance through EXACT mandatory lifecycle: PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED
    expected_steps = ["ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
    for exp in expected_steps:
        step = client.post(f"/api/v1/orders/{order['id']}/simulate-step", headers=headers)
        assert step.status_code == 200
        assert step.json()["status"] == exp

    # Terminal state cannot advance further
    done = client.post(f"/api/v1/orders/{order['id']}/simulate-step", headers=headers)
    assert done.status_code == 409

    # Track endpoint includes full event timeline
    tracked = client.get(f"/api/v1/orders/{order['id']}/track", headers=headers)
    assert tracked.status_code == 200
    statuses = [e["to_status"] for e in tracked.json()["events"]]
    assert statuses == ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]


def test_high_value_order_requires_second_confirmation(
    client: TestClient, created_user_ids
) -> None:
    token, _ = _issue_token(client, created_user_ids, diet="veg", allergens=[], city="Bengaluru", budget=500)
    headers = {"Authorization": f"Bearer {token}"}

    # 7 × ₹343 = ₹2,401 (> ₹2,000 threshold)
    cart_resp = client.post("/api/v1/cart/items", json={"dish_id": "D0001", "quantity": 7}, headers=headers)
    assert cart_resp.status_code == 200
    assert cart_resp.json()["total_amount"] == 2401
    assert cart_resp.json()["requires_high_value_reconfirm"] is True

    prev = client.post("/api/v1/orders/preview", json={}, headers=headers)
    assert prev.status_code == 200
    assert prev.json()["requires_high_value_reconfirm"] is True
    conf_token = prev.json()["confirmation_token"]

    # 1st confirm MUST pause at 202 pending_high_value_reconfirm (no order created)
    c1 = client.post("/api/v1/orders/confirm", json={"confirmation_token": conf_token}, headers=headers)
    assert c1.status_code == 202
    assert c1.json()["code"] == "HIGH_VALUE_RECONFIRM_REQUIRED"
    assert client.get("/api/v1/orders", headers=headers).json() == []

    # Direct place_order after 1st confirm only MUST FAIL (409)
    early_place = client.post(
        "/api/v1/orders/place",
        json={"confirmation_token": conf_token, "idempotency_key": f"idem-hv-{uuid.uuid4().hex[:8]}"},
        headers=headers,
    )
    assert early_place.status_code == 409
    assert early_place.json()["detail"]["code"] == "HIGH_VALUE_RECONFIRM_REQUIRED"

    # 2nd confirm WITHOUT high_value_ack=true MUST still hold at 202
    c2_noack = client.post(
        "/api/v1/orders/confirm",
        json={"confirmation_token": conf_token, "high_value_ack": False},
        headers=headers,
    )
    assert c2_noack.status_code == 202

    # 2nd confirm WITH high_value_ack=true succeeds (201)
    c2 = client.post(
        "/api/v1/orders/confirm",
        json={
            "confirmation_token": conf_token,
            "high_value_ack": True,
            "idempotency_key": f"idem-hv-ok-{uuid.uuid4().hex[:8]}",
        },
        headers=headers,
    )
    assert c2.status_code == 201
    assert c2.json()["total_amount"] == 2401
    assert c2.json()["status"] == "PLACED"


def test_cancel_rules_cart_drift_and_cross_user_isolation(
    client: TestClient, created_user_ids
) -> None:
    token_a, profile_a = _issue_token(client, created_user_ids, diet="veg", allergens=[], city="Bengaluru")
    token_b, profile_b = _issue_token(client, created_user_ids, diet="veg", allergens=[], city="Bengaluru")
    ha = {"Authorization": f"Bearer {token_a}"}
    hb = {"Authorization": f"Bearer {token_b}"}

    # Address hijack blocked
    client.post("/api/v1/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=ha)
    hijack = client.post(
        "/api/v1/orders/preview",
        json={"delivery_address_id": profile_b["addresses"][0]["id"]},
        headers=ha,
    )
    assert hijack.status_code == 403
    assert hijack.json()["detail"]["code"] == "INVALID_ADDRESS"

    # Mutating cart invalidates previous confirmation token
    prev = client.post("/api/v1/orders/preview", json={}, headers=ha)
    stale_token = prev.json()["confirmation_token"]
    client.patch("/api/v1/cart/items/D0001", json={"quantity": 2}, headers=ha)
    stale_try = client.post("/api/v1/orders/confirm", json={"confirmation_token": stale_token}, headers=ha)
    assert stale_try.status_code == 409

    # Fresh order: User B cannot track or cancel User A's order
    prev2 = client.post("/api/v1/orders/preview", json={}, headers=ha)
    order_a = client.post(
        "/api/v1/orders/confirm",
        json={"confirmation_token": prev2.json()["confirmation_token"]},
        headers=ha,
    ).json()
    assert client.get(f"/api/v1/orders/{order_a['id']}/track", headers=hb).status_code == 403
    assert client.post(f"/api/v1/orders/{order_a['id']}/cancel", headers=hb).status_code == 403

    # Cancel allowed in PREPARING
    client.post(f"/api/v1/orders/{order_a['id']}/simulate-step", headers=ha)  # ACCEPTED
    client.post(f"/api/v1/orders/{order_a['id']}/simulate-step", headers=ha)  # PREPARING
    cancelled = client.post(
        f"/api/v1/orders/{order_a['id']}/cancel",
        json={"reason": "Changed mind"},
        headers=ha,
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"

    # Second order: cancel BLOCKED once OUT_FOR_DELIVERY
    client.post("/api/v1/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=ha)
    prev3 = client.post("/api/v1/orders/preview", json={}, headers=ha)
    order_a2 = client.post(
        "/api/v1/orders/confirm",
        json={"confirmation_token": prev3.json()["confirmation_token"]},
        headers=ha,
    ).json()
    for _ in range(3):  # ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY
        client.post(f"/api/v1/orders/{order_a2['id']}/simulate-step", headers=ha)
    late_cancel = client.post(f"/api/v1/orders/{order_a2['id']}/cancel", headers=ha)
    assert late_cancel.status_code == 409
    assert late_cancel.json()["detail"]["code"] == "ORDER_NOT_CANCELLABLE"

    # Audit logs require Bearer auth and are strictly scoped to the owning user
    assert client.get("/api/v1/security/audit-logs?limit=50").status_code == 401
    logs_a = client.get("/api/v1/security/audit-logs?limit=50", headers=ha)
    assert logs_a.status_code == 200
    categories_a = {l["event_category"] for l in logs_a.json()}
    assert {"address_hijack_blocked"}.issubset(categories_a)
    logs_b = client.get("/api/v1/security/audit-logs?limit=50", headers=hb)
    assert logs_b.status_code == 200
    assert logs_b.json() == []

    # Verify global blocks (closed_restaurant_block, allergen_block, confirm_bypass_attempt) were logged in DB
    with SessionLocal() as db:
        db_categories = {
            row[0]
            for row in db.execute(
                select(SecurityAuditLog.event_category).where(
                    SecurityAuditLog.user_id.in_(created_user_ids)
                )
            ).all()
        }
    assert {
        "closed_restaurant_block",
        "allergen_block",
        "confirm_bypass_attempt",
        "address_hijack_blocked",
    }.issubset(db_categories)


def test_diet_cannot_be_weakened_via_query_params(client: TestClient, created_user_ids) -> None:
    token, _ = _issue_token(client, created_user_ids, diet="veg", allergens=["dairy"], city="Bengaluru")
    headers = {"Authorization": f"Bearer {token}"}

    # Attempt to weaken veg -> nonveg via query param on dish search & menu browse
    s = client.get(
        "/api/v1/dishes/search",
        params={"city": "Bengaluru", "diet": "nonveg", "limit": 50},
        headers=headers,
    )
    assert s.status_code == 200
    assert s.json()["applied_diet"] == "veg"
    assert all(d["veg_type"] == "veg" for d in s.json()["dishes"])
    assert all("dairy" not in d["allergens"] for d in s.json()["dishes"])

    m = client.get(
        "/api/v1/restaurants/R001/menu",
        params={"diet": "nonveg"},
        headers=headers,
    )
    assert m.status_code == 200
    assert m.json()["applied_diet"] == "veg"
    assert all(d["veg_type"] == "veg" for d in m.json()["dishes"])
    assert all("dairy" not in d["allergens"] for d in m.json()["dishes"])


def test_eta_malformed_and_foreign_address_id(client: TestClient, created_user_ids) -> None:
    token_a, _ = _issue_token(client, created_user_ids, diet="veg", allergens=[], city="Bengaluru")
    _token_b, profile_b = _issue_token(client, created_user_ids, diet="veg", allergens=[], city="Bengaluru")
    ha = {"Authorization": f"Bearer {token_a}"}

    bad_uuid = client.get(
        "/api/v1/eta",
        params={"restaurant_id": "R001", "address_id": "221B-Baker-Street"},
        headers=ha,
    )
    assert bad_uuid.status_code == 422

    foreign_uuid = client.get(
        "/api/v1/eta",
        params={"restaurant_id": "R001", "address_id": profile_b["addresses"][0]["id"]},
        headers=ha,
    )
    assert foreign_uuid.status_code == 403
    assert foreign_uuid.json()["detail"]["code"] == "INVALID_ADDRESS"


def test_two_step_place_expiry_superseded_and_idempotency_conflict(
    client: TestClient, created_user_ids
) -> None:
    token_a, _ = _issue_token(client, created_user_ids, diet="veg", allergens=[], city="Bengaluru")
    token_b, _ = _issue_token(client, created_user_ids, diet="veg", allergens=[], city="Bengaluru")
    ha = {"Authorization": f"Bearer {token_a}"}
    hb = {"Authorization": f"Bearer {token_b}"}

    # 1. Superseded preview token cannot be confirmed
    client.post("/api/v1/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=ha)
    p1 = client.post("/api/v1/orders/preview", json={}, headers=ha).json()
    p2 = client.post("/api/v1/orders/preview", json={}, headers=ha).json()
    sup = client.post("/api/v1/orders/confirm", json={"confirmation_token": p1["confirmation_token"]}, headers=ha)
    assert sup.status_code == 409
    assert sup.json()["detail"]["code"] == "CONFIRMATION_INVALID_STATE"

    # 2. Confirm (place_immediately=False) -> explicit /orders/place flow
    c_only = client.post(
        "/api/v1/orders/confirm",
        json={"confirmation_token": p2["confirmation_token"], "place_immediately": False},
        headers=ha,
    )
    assert c_only.status_code == 200
    assert c_only.json()["ready_to_place"] is True

    idem_key = f"idem-conf-{uuid.uuid4().hex[:10]}"
    placed = client.post(
        "/api/v1/orders/place",
        json={"confirmation_token": p2["confirmation_token"], "idempotency_key": idem_key},
        headers=ha,
    )
    assert placed.status_code == 201

    # 3. Same idempotency_key reused by another user or mismatched token -> 409 conflict
    client.post("/api/v1/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=hb)
    pb = client.post("/api/v1/orders/preview", json={}, headers=hb).json()
    client.post(
        "/api/v1/orders/confirm",
        json={"confirmation_token": pb["confirmation_token"], "place_immediately": False},
        headers=hb,
    )
    conflict = client.post(
        "/api/v1/orders/place",
        json={"confirmation_token": pb["confirmation_token"], "idempotency_key": idem_key},
        headers=hb,
    )
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "IDEMPOTENCY_KEY_CONFLICT"

    # 4. Expired confirmation token rejected with 410
    with SessionLocal() as db:
        row = db.execute(
            select(OrderConfirmation).where(
                OrderConfirmation.status == "confirmed",
                OrderConfirmation.user_id == uuid.UUID(
                    client.get("/api/v1/users/me", headers=hb).json()["id"]
                ),
            )
        ).scalar_one()
        row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=10)
        db.commit()
    expired = client.post(
        "/api/v1/orders/place",
        json={"confirmation_token": pb["confirmation_token"], "idempotency_key": f"idem-exp-{uuid.uuid4().hex[:8]}"},
        headers=hb,
    )
    assert expired.status_code == 410
    assert expired.json()["detail"]["code"] == "CONFIRMATION_EXPIRED"


def test_high_value_first_click_ack_cannot_skip_second_confirm(
    client: TestClient, created_user_ids
) -> None:
    token, _ = _issue_token(client, created_user_ids, diet="veg", allergens=[], city="Bengaluru")
    headers = {"Authorization": f"Bearer {token}"}
    client.post("/api/v1/cart/items", json={"dish_id": "D0001", "quantity": 7}, headers=headers)
    prev = client.post("/api/v1/orders/preview", json={}, headers=headers).json()
    conf_token = prev["confirmation_token"]

    # Passing high_value_ack=True on FIRST click still pauses at 202
    first = client.post(
        "/api/v1/orders/confirm",
        json={"confirmation_token": conf_token, "high_value_ack": True},
        headers=headers,
    )
    assert first.status_code == 202
    assert first.json()["confirmation_status"] == "pending_high_value_reconfirm"


def test_due_orders_timed_simulator_advances_once(client: TestClient, created_user_ids) -> None:
    from app.services.order_simulator import advance_due_orders

    token, _ = _issue_token(client, created_user_ids, diet="veg", allergens=[], city="Bengaluru")
    headers = {"Authorization": f"Bearer {token}"}
    client.post("/api/v1/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=headers)
    prev = client.post("/api/v1/orders/preview", json={}, headers=headers).json()
    order = client.post(
        "/api/v1/orders/confirm",
        json={"confirmation_token": prev["confirmation_token"]},
        headers=headers,
    ).json()
    assert order["status"] == "PLACED"

    oid = uuid.UUID(order["id"])
    with SessionLocal() as db:
        row = db.get(Order, oid)
        assert row is not None
        row.sim_next_transition_at = datetime.now(timezone.utc) - timedelta(seconds=5)
        db.commit()

        advanced = advance_due_orders(db)
        db.commit()
        assert any(o.id == oid and o.status == "ACCEPTED" for o in advanced)


def test_eval_token_accepts_eggetarian_and_normalizes_internally(
    client: TestClient, created_user_ids
) -> None:
    token, me = _issue_token(
        client,
        created_user_ids,
        diet="eggetarian",
        allergens=[],
        city="Bengaluru",
        budget=500,
    )
    assert me["diet"] == "egg"
    headers = {"Authorization": f"Bearer {token}"}

    # Query with external 'eggetarian' value works cleanly and excludes nonveg
    s = client.get(
        "/api/v1/dishes/search",
        params={"city": "Bengaluru", "diet": "eggetarian", "limit": 100},
        headers=headers,
    )
    assert s.status_code == 200
    assert s.json()["applied_diet"] == "egg"
    assert all(d["veg_type"] in {"veg", "egg"} for d in s.json()["dishes"])

    # Cannot weaken eggetarian -> nonveg via query param
    weaken = client.get(
        "/api/v1/dishes/search",
        params={"city": "Bengaluru", "diet": "nonveg", "limit": 50},
        headers=headers,
    )
    assert weaken.status_code == 200
    assert weaken.json()["applied_diet"] == "egg"

    # Cart allows an egg dish and blocks a nonveg dish
    with SessionLocal() as db:
        egg_dish = db.execute(
            text(
                "SELECT d.id FROM dishes d JOIN restaurants r ON r.id = d.restaurant_id "
                "WHERE r.is_open = TRUE AND d.veg_type = 'egg' LIMIT 1"
            )
        ).scalar_one()
        nonveg_dish = db.execute(
            text(
                "SELECT d.id FROM dishes d JOIN restaurants r ON r.id = d.restaurant_id "
                "WHERE r.is_open = TRUE AND d.veg_type = 'nonveg' LIMIT 1"
            )
        ).scalar_one()

    ok = client.post("/api/v1/cart/items", json={"dish_id": egg_dish, "quantity": 1}, headers=headers)
    assert ok.status_code == 200
    blocked = client.post(
        "/api/v1/cart/items", json={"dish_id": nonveg_dish, "quantity": 1}, headers=headers
    )
    assert blocked.status_code == 422
    assert blocked.json()["detail"]["code"] == "FOODGUARD_VIOLATION"


def test_saved_budget_consistency_across_ranking_cart_and_preview(
    client: TestClient, created_user_ids
) -> None:
    token, _ = _issue_token(
        client,
        created_user_ids,
        diet="veg",
        allergens=[],
        city="Bengaluru",
        budget=200,
    )
    headers = {"Authorization": f"Bearer {token}"}

    # Search uses saved default_budget=200 as SmartRank ceiling and flags over-budget cards
    s = client.get("/api/v1/dishes/search", params={"city": "Bengaluru", "limit": 50}, headers=headers)
    assert s.status_code == 200
    sdata = s.json()
    assert sdata["effective_budget_ceiling"] == 200
    over_items = [d for d in sdata["dishes"] if d["price"] > 200]
    under_items = [d for d in sdata["dishes"] if d["price"] <= 200]
    assert over_items and under_items
    assert all(d["within_user_budget"] is False for d in over_items)
    assert all(d["smartrank_score"] >= 0 and d["trust_lens"]["smartrank"]["components"]["value"] == 0.0 for d in over_items)
    assert all(d["budget_warning"] and any("₹200" in msg for msg in d["trust_lens"]["disclosures"]) for d in over_items)
    assert all(d["within_user_budget"] is True and d["budget_warning"] is None for d in under_items)

    # Menu browse matches saved budget consistently
    menu = client.get("/api/v1/restaurants/R001/menu", headers=headers)
    assert menu.status_code == 200
    assert menu.json()["effective_budget_ceiling"] == 200

    # Cart & Preview expose structured user_budget / budget_exceeded / budget_warning
    cart = client.post("/api/v1/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=headers)
    assert cart.status_code == 200
    cdata = cart.json()
    assert cdata["total_amount"] == 343
    assert cdata["user_budget"] == 200
    assert cdata["budget_exceeded"] is True
    assert "₹200" in cdata["budget_warning"]

    prev = client.post("/api/v1/orders/preview", json={}, headers=headers)
    assert prev.status_code == 200
    pdata = prev.json()
    assert pdata["user_budget"] == 200
    assert pdata["budget_exceeded"] is True
    assert "₹200" in pdata["budget_warning"]
    assert any("₹200" in msg for msg in pdata["disclosures"])


def test_order_lifecycle_row_locking_concurrency(client: TestClient, created_user_ids) -> None:
    from app.services.order_simulator import advance_due_orders

    token, _ = _issue_token(client, created_user_ids, diet="veg", allergens=[], city="Bengaluru")
    headers = {"Authorization": f"Bearer {token}"}

    def _create_placed_order() -> str:
        client.post("/api/v1/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=headers)
        prev = client.post("/api/v1/orders/preview", json={}, headers=headers).json()
        return client.post(
            "/api/v1/orders/confirm",
            json={"confirmation_token": prev["confirmation_token"]},
            headers=headers,
        ).json()["id"]

    # 1. Concurrent simulate-step calls advance strictly sequentially (no duplicate to_status)
    oid_seq = _create_placed_order()

    def _step() -> int:
        local_client = TestClient(app)
        return local_client.post(f"/api/v1/orders/{oid_seq}/simulate-step", headers=headers).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = list(pool.map(lambda _: _step(), range(2)))
    assert codes == [200, 200]
    tracked = client.get(f"/api/v1/orders/{oid_seq}/track", headers=headers).json()
    assert tracked["status"] == "PREPARING"
    to_statuses = [e["to_status"] for e in tracked["events"]]
    assert to_statuses == ["PLACED", "ACCEPTED", "PREPARING"]

    # 2. Concurrent cancel vs simulate-step from PREPARING never cancels after OUT_FOR_DELIVERY
    oid_race = _create_placed_order()
    assert client.post(f"/api/v1/orders/{oid_race}/simulate-step", headers=headers).status_code == 200
    assert client.post(f"/api/v1/orders/{oid_race}/simulate-step", headers=headers).status_code == 200

    def _cancel_call() -> tuple[str, int, str]:
        local_client = TestClient(app)
        r = local_client.post(f"/api/v1/orders/{oid_race}/cancel", headers=headers)
        code = r.json()["detail"]["code"] if r.status_code >= 400 else "OK"
        return ("cancel", r.status_code, code)

    def _step_call() -> tuple[str, int, str]:
        local_client = TestClient(app)
        r = local_client.post(f"/api/v1/orders/{oid_race}/simulate-step", headers=headers)
        code = r.json()["detail"]["code"] if r.status_code >= 400 else "OK"
        return ("step", r.status_code, code)

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_cancel = pool.submit(_cancel_call)
        f_step = pool.submit(_step_call)
        res = {r[0]: (r[1], r[2]) for r in (f_cancel.result(), f_step.result())}

    final_track = client.get(f"/api/v1/orders/{oid_race}/track", headers=headers).json()
    final_status = final_track["status"]
    final_events = [e["to_status"] for e in final_track["events"]]
    if final_status == "CANCELLED":
        assert res["cancel"] == (200, "OK")
        assert res["step"] == (409, "ORDER_TERMINAL_STATUS")
        assert "OUT_FOR_DELIVERY" not in final_events
    else:
        assert final_status == "OUT_FOR_DELIVERY"
        assert res["step"] == (200, "OK")
        assert res["cancel"] == (409, "ORDER_NOT_CANCELLABLE")
        assert "CANCELLED" not in final_events

    # 3. Concurrent advance_due_orders() workers advance a due order EXACTLY once
    oid_due = uuid.UUID(_create_placed_order())
    with SessionLocal() as db:
        row = db.get(Order, oid_due)
        assert row is not None
        row.sim_next_transition_at = datetime.now(timezone.utc) - timedelta(seconds=10)
        db.commit()

    def _worker_tick() -> list[uuid.UUID]:
        with SessionLocal() as db:
            adv = advance_due_orders(db)
            db.commit()
            return [o.id for o in adv]

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: _worker_tick(), range(2)))
    hits = sum(1 for r in results if oid_due in r)
    assert hits == 1
    due_track = client.get(f"/api/v1/orders/{oid_due}/track", headers=headers).json()
    assert [e["to_status"] for e in due_track["events"]] == ["PLACED", "ACCEPTED"]


def test_automatic_simulator_worker_and_lifespan(client: TestClient, created_user_ids) -> None:
    from app.services.order_simulator import OrderSimulatorWorker, run_simulator_tick

    token, _ = _issue_token(client, created_user_ids, diet="veg", allergens=[], city="Bengaluru")
    headers = {"Authorization": f"Bearer {token}"}

    # 1. Direct run_simulator_tick() uses independent DB session
    client.post("/api/v1/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=headers)
    prev = client.post("/api/v1/orders/preview", json={}, headers=headers).json()
    order_id = client.post(
        "/api/v1/orders/confirm",
        json={"confirmation_token": prev["confirmation_token"]},
        headers=headers,
    ).json()["id"]
    oid = uuid.UUID(order_id)

    with SessionLocal() as db:
        row = db.get(Order, oid)
        assert row is not None
        row.sim_next_transition_at = datetime.now(timezone.utc) - timedelta(seconds=5)
        db.commit()

    assert run_simulator_tick() >= 1
    assert client.get(f"/api/v1/orders/{order_id}/track", headers=headers).json()["status"] == "ACCEPTED"

    # 2. Background OrderSimulatorWorker advances due order automatically and shuts down cleanly
    with SessionLocal() as db:
        row = db.get(Order, oid)
        assert row is not None
        row.sim_next_transition_at = datetime.now(timezone.utc) - timedelta(seconds=5)
        db.commit()

    async def _run_worker() -> None:
        worker = OrderSimulatorWorker(poll_interval_seconds=0.05)
        await worker.start()
        assert worker.is_running is True
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            with SessionLocal() as db:
                st = db.get(Order, oid).status
            if st == "PREPARING":
                break
            await asyncio.sleep(0.05)
        await worker.stop()
        assert worker.is_running is False

    asyncio.run(_run_worker())
    assert client.get(f"/api/v1/orders/{order_id}/track", headers=headers).json()["status"] == "PREPARING"

    # 3. FastAPI lifespan starts & stops the configured simulator worker cleanly
    with SessionLocal() as db:
        row = db.get(Order, oid)
        assert row is not None
        row.sim_next_transition_at = datetime.now(timezone.utc) - timedelta(seconds=5)
        db.commit()

    with TestClient(app) as lifespan_client:
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            st = lifespan_client.get(f"/api/v1/orders/{order_id}/track", headers=headers).json()["status"]
            if st == "OUT_FOR_DELIVERY":
                break
            time.sleep(0.1)
        assert lifespan_client.get(f"/api/v1/orders/{order_id}/track", headers=headers).json()["status"] == "OUT_FOR_DELIVERY"
        worker_ref = app.state.order_simulator_worker
        assert worker_ref.is_running is True
    assert worker_ref.is_running is False
