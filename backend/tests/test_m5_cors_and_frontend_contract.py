"""Milestone 5 backend contract & CORS tests for Next.js frontend integration."""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient
from sqlalchemy import delete, select, text

from app.db.models import AuthToken, Cart, Order, OrderConfirmation, SecurityAuditLog, User
from app.db.session import SessionLocal
from app.main import app


def test_cors_allows_localhost_3000_preflight_and_blocks_unknown_origin() -> None:
    client = TestClient(app)
    ok = client.options(
        "/api/v1/chat",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Authorization, Content-Type",
        },
    )
    assert ok.status_code == 200
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:3000"

    ok_127 = client.options(
        "/api/eval/token",
        headers={
            "Origin": "http://127.0.0.1:3000",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Content-Type",
        },
    )
    assert ok_127.status_code == 200
    assert ok_127.headers.get("access-control-allow-origin") == "http://127.0.0.1:3000"

    denied = client.options(
        "/api/v1/orders",
        headers={
            "Origin": "https://evil.example.com",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert denied.headers.get("access-control-allow-origin") is None


def test_frontend_demo_users_cart_clear_and_cors_headers() -> None:
    client = TestClient(app)
    demos = client.get("/api/v1/users/demo", headers={"Origin": "http://127.0.0.1:3000"})
    assert demos.status_code == 200
    assert len(demos.json()) == 6
    assert demos.headers.get("access-control-allow-origin") == "http://127.0.0.1:3000"

    tok_resp = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500},
        headers={"Origin": "http://127.0.0.1:3000"},
    )
    assert tok_resp.status_code == 200
    token = tok_resp.json()["token"]
    headers = {"Authorization": f"Bearer {token}", "Origin": "http://127.0.0.1:3000"}
    uid = uuid.UUID(client.get("/api/v1/users/me", headers=headers).json()["id"])

    try:
        added = client.post(
            "/api/v1/cart/items",
            json={"dish_id": "D0001", "quantity": 2},
            headers=headers,
        )
        assert added.status_code == 200
        assert added.json()["total_amount"] == 686

        updated = client.patch(
            "/api/v1/cart/items/D0001",
            json={"quantity": 1},
            headers=headers,
        )
        assert updated.status_code == 200
        assert updated.json()["total_amount"] == 343

        cleared = client.delete("/api/v1/cart", headers=headers)
        assert cleared.status_code == 200
        assert cleared.json()["items"] == []
    finally:
        with SessionLocal() as db:
            db.execute(delete(SecurityAuditLog).where(SecurityAuditLog.user_id == uid))
            order_ids = [
                row[0] for row in db.execute(select(Order.id).where(Order.user_id == uid)).all()
            ]
            if order_ids:
                db.execute(delete(Order).where(Order.id.in_(order_ids)))
            db.execute(text("DELETE FROM idempotency_keys WHERE user_id = :uid"), {"uid": uid})
            db.execute(delete(OrderConfirmation).where(OrderConfirmation.user_id == uid))
            db.execute(delete(Cart).where(Cart.user_id == uid))
            db.execute(delete(AuthToken).where(AuthToken.user_id == uid))
            db.execute(delete(User).where(User.id == uid))
            db.commit()
