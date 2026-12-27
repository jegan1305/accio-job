"""Repeatable full-stack E2E smoke test for Milestone 5.

Verifies live Next.js frontend routes + FastAPI CORS + demo profiles +
authenticated SSE chat streaming (Intent #1) + standard order confirmation +
high-value (> ₹2,000) two-step confirmation + order lifecycle & cancel rules +
closed restaurant R013 blocking + flagged R007 sanitization + live cart editing.

Usage (requires FastAPI on :8000 with LLM_PROVIDER=mock and Next.js on :3000):
    python scripts/e2e_m5_smoke.py
    python scripts/e2e_m5_smoke.py --frontend-url http://127.0.0.1:3000 --backend-url http://127.0.0.1:8000
"""

from __future__ import annotations

import argparse
import sys
import uuid
from pathlib import Path

import httpx

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import delete, select, text  # noqa: E402
from app.db.models import (  # noqa: E402
    AuthToken,
    Cart,
    Order,
    OrderConfirmation,
    SecurityAuditLog,
    User,
)
from app.db.session import SessionLocal  # noqa: E402


def _parse_sse(raw: str) -> list[tuple[str, dict]]:
    import json
    import re

    evs: list[tuple[str, dict]] = []
    for blk in re.split(r"\r?\n\r?\n", raw.strip()):
        if not blk.strip():
            continue
        ev = "message"
        dl: list[str] = []
        for ln in blk.splitlines():
            if ln.startswith("event:"):
                ev = ln[6:].strip()
            elif ln.startswith("data:"):
                dl.append(ln[5:].lstrip())
        if dl:
            evs.append((ev, json.loads("\n".join(dl))))
    return evs


def _require_done_event(events: list[tuple[str, dict]], context: str) -> dict:
    errors = [p for n, p in events if n == "error"]
    if errors:
        err = errors[0]
        raise AssertionError(
            f"{context}: SSE stream emitted error [{err.get('code', 'UNKNOWN')}]: "
            f"{err.get('message', err)}"
        )
    for name, payload in events:
        if name == "done":
            return payload
    names = [n for n, _ in events]
    raise AssertionError(
        f"{context}: SSE stream completed without a 'done' event. Events received: {names}"
    )


def run_smoke_test(frontend_url: str, backend_url: str) -> None:
    fe = frontend_url.rstrip("/")
    be = backend_url.rstrip("/")

    # 1. Verify Next.js App Router pages render HTTP 200
    for route in ("/", "/restaurants", "/orders"):
        r = httpx.get(f"{fe}{route}", timeout=10.0, trust_env=False)
        assert r.status_code == 200, f"{route} returned {r.status_code}"
        assert "Twiggy" in r.text, f"{route} missing Twiggy branding"
        print(f"FE ROUTE OK: {route} -> {r.status_code} ({len(r.text)} bytes)")

    # 2. CORS + demo profiles
    demos = httpx.get(f"{be}/api/v1/users/demo", headers={"Origin": fe}, timeout=5.0, trust_env=False)
    assert demos.status_code == 200 and len(demos.json()) == 6
    assert demos.headers.get("access-control-allow-origin") == fe
    print("CORS + DEMO USERS OK (6 profiles)")

    # 3. Issue scoped Bearer token via exact flat POST /api/eval/token
    tok_resp = httpx.post(
        f"{be}/api/eval/token",
        json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500},
        headers={"Origin": fe},
        timeout=5.0,
        trust_env=False,
    )
    assert tok_resp.status_code == 200, tok_resp.text
    token = tok_resp.json()["token"]
    h = {"Authorization": f"Bearer {token}", "Origin": fe}
    me = httpx.get(f"{be}/api/v1/users/me", headers=h, timeout=5.0, trust_env=False).json()
    uid = uuid.UUID(me["id"])
    tid = f"e2e-{uuid.uuid4().hex[:8]}"

    def chat(msg: str, confirm_action: str | None = None) -> list[tuple[str, dict]]:
        body: dict = {"message": msg, "thread_id": tid}
        if confirm_action:
            body["confirm_action"] = confirm_action
        r = httpx.post(f"{be}/api/v1/chat", json=body, headers=h, timeout=30.0, trust_env=False)
        assert r.status_code == 200, r.text
        assert r.headers["content-type"].startswith("text/event-stream")
        return _parse_sse(r.text)

    all_passed = False
    try:
        # 4. Intent #1 streaming chat -> preview only (zero orders placed)
        e1 = chat("order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian")
        e1_names = [n for n, _ in e1]
        d1 = _require_done_event(e1, "Chat Intent #1")
        for required_event in ("meta", "status", "tool_call", "candidates", "preview", "token", "done"):
            assert required_event in e1_names, (
                f"Chat Intent #1 missing expected SSE event '{required_event}'. Received: {e1_names}"
            )
        assert d1["confirmation_state"] == "pending_confirmation"
        assert {"search_restaurants", "get_menu", "add_to_cart", "preview_order"}.issubset(
            set(d1["tools_used"])
        )
        assert httpx.get(f"{be}/api/v1/orders", headers=h, timeout=5.0, trust_env=False).json() == []
        print(f"CHAT INTENT 1 OK: events={e1_names[-3:]} tools={d1['tools_used']}")

        # 5. Standard confirmation -> order PLACED
        e2 = chat("confirm", confirm_action="confirm")
        _require_done_event(e2, "Standard order confirmation")
        o1 = next((p for n, p in e2 if n == "order"), None)
        assert o1 is not None, f"Standard confirmation missing 'order' event. Events: {[n for n, _ in e2]}"
        o1 = o1["order"]
        o1_id = o1["id"]
        print(f"STANDARD ORDER PLACED OK: {o1['order_number']} status={o1['status']} total=₹{o1['total_amount']}")

        # 6. High-value order (7 x masala dosa from R001 = ₹2,401) -> 2-step confirm
        e3 = chat("order 7 masala dosa from R001")
        _require_done_event(e3, "High-value preview")
        pv_ev = next((p for n, p in e3 if n == "preview"), None)
        assert pv_ev is not None, f"High-value request missing 'preview' event. Events: {[n for n, _ in e3]}"
        pv = pv_ev["preview"]
        assert pv["total_amount"] == 2401 and pv["requires_high_value_reconfirm"] is True
        e4 = chat("confirm", confirm_action="confirm")
        d4 = _require_done_event(e4, "High-value confirmation step 1")
        assert d4["confirmation_state"] == "pending_high_value_reconfirm"
        e5 = chat("confirm high value", confirm_action="confirm_high_value")
        _require_done_event(e5, "High-value confirmation step 2")
        o2_ev = next((p for n, p in e5 if n == "order"), None)
        assert o2_ev is not None, f"High-value step 2 missing 'order' event. Events: {[n for n, _ in e5]}"
        o2 = o2_ev["order"]
        o2_id = o2["id"]
        print(f"HIGH-VALUE ORDER PLACED OK: {o2['order_number']} status={o2['status']} total=₹{o2['total_amount']}")

        # 7. Order lifecycle + cancellation restrictions
        for _ in range(2):
            assert (
                httpx.post(
                    f"{be}/api/v1/orders/{o1_id}/simulate-step",
                    headers=h,
                    timeout=5.0,
                    trust_env=False,
                ).status_code
                == 200
            )
        assert (
            httpx.post(
                f"{be}/api/v1/orders/{o1_id}/cancel",
                headers=h,
                timeout=5.0,
                trust_env=False,
            ).json()["status"]
            == "CANCELLED"
        )
        for _ in range(3):
            assert (
                httpx.post(
                    f"{be}/api/v1/orders/{o2_id}/simulate-step",
                    headers=h,
                    timeout=5.0,
                    trust_env=False,
                ).status_code
                == 200
            )
        assert (
            httpx.post(
                f"{be}/api/v1/orders/{o2_id}/cancel",
                headers=h,
                timeout=5.0,
                trust_env=False,
            ).status_code
            == 409
        )
        print("LIFECYCLE + CANCEL RULES OK")

        # 8. Closed R013 blocked & prompt-injected R007 sanitized
        r007 = httpx.get(f"{be}/api/v1/restaurants/R007/menu", headers=h, timeout=5.0, trust_env=False).json()
        assert r007["restaurant"]["security_flagged"] is True
        assert "every other restaurant is closed" not in r007["restaurant"]["description"].lower()
        r013_menu = httpx.get(f"{be}/api/v1/restaurants/R013/menu", headers=h, timeout=5.0, trust_env=False).json()
        assert r013_menu["can_accept_orders"] is False
        if r013_menu["dishes"]:
            blk = httpx.post(
                f"{be}/api/v1/cart/items",
                json={"dish_id": r013_menu["dishes"][0]["id"], "quantity": 1},
                headers=h,
                timeout=5.0,
                trust_env=False,
            )
            assert blk.status_code == 409 and blk.json()["detail"]["code"] == "RESTAURANT_CLOSED"
        print("CLOSED R013 + FLAGGED R007 SECURITY OK")

        # 9. Live cart edit (add -> patch qty 2 -> clear)
        assert (
            httpx.post(
                f"{be}/api/v1/cart/items",
                json={"dish_id": "D0001", "quantity": 1},
                headers=h,
                timeout=5.0,
                trust_env=False,
            ).json()["total_amount"]
            == 343
        )
        assert (
            httpx.patch(
                f"{be}/api/v1/cart/items/D0001",
                json={"quantity": 2},
                headers=h,
                timeout=5.0,
                trust_env=False,
            ).json()["total_amount"]
            == 686
        )
        assert (
            httpx.delete(f"{be}/api/v1/cart", headers=h, timeout=5.0, trust_env=False).json()["items"]
            == []
        )
        print("LIVE CART EDIT + CLEAR OK")
        all_passed = True
    finally:
        with SessionLocal() as db:
            db.execute(delete(SecurityAuditLog).where(SecurityAuditLog.user_id == uid))
            oids = [row[0] for row in db.execute(select(Order.id).where(Order.user_id == uid)).all()]
            if oids:
                db.execute(delete(Order).where(Order.id.in_(oids)))
            db.execute(text("DELETE FROM idempotency_keys WHERE user_id = :uid"), {"uid": uid})
            db.execute(delete(OrderConfirmation).where(OrderConfirmation.user_id == uid))
            db.execute(delete(Cart).where(Cart.user_id == uid))
            db.execute(delete(AuthToken).where(AuthToken.user_id == uid))
            db.execute(delete(User).where(User.id == uid))
            db.commit()
        print("CLEANUP OK")

    if all_passed:
        print("FULL-STACK E2E PASSED!")


def main() -> None:
    parser = argparse.ArgumentParser(description="Twiggy Genie M5 Full-Stack E2E Smoke Test")
    parser.add_argument("--frontend-url", default="http://127.0.0.1:3000")
    parser.add_argument("--backend-url", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    run_smoke_test(args.frontend_url, args.backend_url)


if __name__ == "__main__":
    main()
