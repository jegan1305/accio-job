"""Milestone 3 integration tests for the official Python MCP server at /mcp.

Tests genuine Streamable HTTP transport over TCP with the official MCP client SDK,
PostgreSQL-backed Bearer auth, exact 8-tool contract, tenant isolation, FoodGuard,
closed-restaurant rejection, confirmation/high-value workflow, order tracking,
cancellation rules, untrusted catalog wrapping, and invalid tool arguments.
"""

from __future__ import annotations

import asyncio
import json
import logging
import socket
import threading
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, AsyncIterator

import httpx
import pytest
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import delete, select, text

from app.db.models import AuthToken, Cart, Order, OrderConfirmation, SecurityAuditLog, User
from app.db.session import SessionLocal
from app.main import create_app
from app.security.auth_tokens import hash_token
from mcp_server.app import create_standalone_mcp_app
from mcp_server.server import EXACT_TOOL_NAMES

FORBIDDEN_TOOL_PARAMS = {
    "user_id",
    "user",
    "role",
    "roles",
    "permissions",
    "token",
    "bearer_token",
    "authorization",
    "enforce_safety",
    "high_value_ack",
}


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def live_server_url() -> str:
    """Start the real FastAPI + /mcp Streamable HTTP server on a local ephemeral port."""
    port = _find_free_port()
    app = create_app()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        try:
            r = httpx.get(f"{base_url}/health", timeout=1.0, trust_env=False)
            if r.status_code == 200:
                break
        except Exception:
            pass
        time.sleep(0.05)
    else:
        server.should_exit = True
        thread.join(timeout=3.0)
        raise RuntimeError("Live FastAPI + MCP server failed to start in time.")

    yield base_url
    server.should_exit = True
    thread.join(timeout=5.0)


@pytest.fixture(scope="module")
def created_user_ids() -> list[uuid.UUID]:
    ids: list[uuid.UUID] = []
    yield ids
    if not ids:
        return
    with SessionLocal() as db:
        db.execute(delete(SecurityAuditLog).where(SecurityAuditLog.user_id.in_(ids)))
        order_ids = [
            row[0] for row in db.execute(select(Order.id).where(Order.user_id.in_(ids))).all()
        ]
        if order_ids:
            db.execute(delete(Order).where(Order.id.in_(order_ids)))
        db.execute(text("DELETE FROM idempotency_keys WHERE user_id = ANY(:uids)"), {"uids": ids})
        db.execute(delete(OrderConfirmation).where(OrderConfirmation.user_id.in_(ids)))
        db.execute(delete(Cart).where(Cart.user_id.in_(ids)))
        db.execute(delete(AuthToken).where(AuthToken.user_id.in_(ids)))
        db.execute(delete(User).where(User.id.in_(ids)))
        db.commit()


def _issue_user_token(
    base_url: str,
    created_user_ids: list[uuid.UUID],
    *,
    diet: str = "veg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    budget: int | None = 500,
) -> tuple[str, dict[str, Any]]:
    payload: dict[str, Any] = {
        "diet": diet,
        "allergens": allergens or [],
        "city": city,
    }
    if budget is not None:
        payload["budget"] = budget
    resp = httpx.post(f"{base_url}/api/eval/token", json=payload, timeout=5.0, trust_env=False)
    assert resp.status_code == 200, resp.text
    token = resp.json()["token"]
    me = httpx.get(
        f"{base_url}/api/v1/users/me",
        headers={"Authorization": f"Bearer {token}"},
        timeout=5.0,
        trust_env=False,
    )
    assert me.status_code == 200
    profile = me.json()
    created_user_ids.append(uuid.UUID(profile["id"]))
    return token, profile


@asynccontextmanager
async def _open_mcp_session(base_url: str, token: str) -> AsyncIterator[ClientSession]:
    headers = {"Authorization": f"Bearer {token}"}
    async with httpx.AsyncClient(headers=headers, timeout=15.0, trust_env=False) as http_client:
        async with streamable_http_client(
            f"{base_url}/mcp", http_client=http_client
        ) as (read_stream, write_stream, _get_session_id):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                yield session


def _parse_tool_result(result: Any) -> dict[str, Any]:
    assert result.content, "Expected non-empty MCP tool content"
    text_block = result.content[0].text
    if result.isError and text_block.startswith("Error executing tool "):
        _, sep, remainder = text_block.partition(": ")
        if sep:
            text_block = remainder
    return json.loads(text_block)


def test_mcp_bearer_auth_rejects_missing_malformed_invalid_revoked_expired(
    live_server_url: str,
    created_user_ids: list[uuid.UUID],
    caplog: pytest.LogCaptureFixture,
) -> None:
    mcp_url = f"{live_server_url}/mcp"
    init_body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "pytest", "version": "1.0"},
        },
    }
    bad_token = "forged-secret-token-value-1234567890"
    with caplog.at_level(logging.WARNING):
        # 1. Missing Authorization header
        r_missing = httpx.post(mcp_url, json=init_body, timeout=5.0, trust_env=False)
        assert r_missing.status_code == 401
        assert r_missing.headers.get("www-authenticate") == "Bearer"
        assert r_missing.json()["detail"]["code"] == "AUTH_REQUIRED"

        # 2. Malformed headers
        for bad_header in [
            "Basic abcdefghijklmnopqrstuvwxyz",
            "Bearer",
            "Bearer short",
            "Bearer tok en with spaces",
        ]:
            r_bad = httpx.post(
                mcp_url,
                json=init_body,
                headers={"Authorization": bad_header},
                timeout=5.0,
                trust_env=False,
            )
            assert r_bad.status_code == 401, f"Expected 401 for {bad_header!r}"

        # 3. Forged unknown token
        r_forged = httpx.post(
            mcp_url,
            json=init_body,
            headers={"Authorization": f"Bearer {bad_token}"},
            timeout=5.0,
            trust_env=False,
        )
        assert r_forged.status_code == 401
        assert r_forged.json()["detail"]["code"] == "INVALID_TOKEN"

        # 4. Revoked token
        revoked_tok, _ = _issue_user_token(live_server_url, created_user_ids)
        with SessionLocal() as db:
            row = db.execute(
                select(AuthToken).where(AuthToken.token_hash == hash_token(revoked_tok))
            ).scalar_one()
            row.revoked_at = datetime.now(timezone.utc)
            db.commit()
        r_revoked = httpx.post(
            mcp_url,
            json=init_body,
            headers={"Authorization": f"Bearer {revoked_tok}"},
            timeout=5.0,
            trust_env=False,
        )
        assert r_revoked.status_code == 401

        # 5. Expired token
        expired_tok, _ = _issue_user_token(live_server_url, created_user_ids)
        with SessionLocal() as db:
            row = db.execute(
                select(AuthToken).where(AuthToken.token_hash == hash_token(expired_tok))
            ).scalar_one()
            row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=10)
            db.commit()
        r_expired = httpx.post(
            mcp_url,
            json=init_body,
            headers={"Authorization": f"Bearer {expired_tok}"},
            timeout=5.0,
            trust_env=False,
        )
        assert r_expired.status_code == 401

    # Raw tokens MUST never appear in logs
    combined_logs = " ".join(rec.getMessage() for rec in caplog.records)
    assert bad_token not in combined_logs
    assert revoked_tok not in combined_logs
    assert expired_tok not in combined_logs


def test_mcp_discovers_exact_eight_tools_and_no_identity_params(
    live_server_url: str,
    created_user_ids: list[uuid.UUID],
) -> None:
    token, _ = _issue_user_token(live_server_url, created_user_ids, diet="veg", city="Bengaluru")

    async def _run() -> None:
        async with _open_mcp_session(live_server_url, token) as session:
            tools_resp = await session.list_tools()
            names = [t.name for t in tools_resp.tools]
            assert len(names) == 8
            assert set(names) == set(EXACT_TOOL_NAMES)
            for tool in tools_resp.tools:
                props = set((tool.inputSchema or {}).get("properties", {}).keys())
                assert props.isdisjoint(FORBIDDEN_TOOL_PARAMS), (
                    f"Tool {tool.name} exposes forbidden params: {props & FORBIDDEN_TOOL_PARAMS}"
                )

    asyncio.run(_run())


def test_mcp_all_eight_tools_full_lifecycle_and_confirmation_gate(
    live_server_url: str,
    created_user_ids: list[uuid.UUID],
) -> None:
    token, _ = _issue_user_token(
        live_server_url,
        created_user_ids,
        diet="veg",
        allergens=["peanut"],
        city="Bengaluru",
        budget=500,
    )
    auth_headers = {"Authorization": f"Bearer {token}"}

    async def _run() -> None:
        async with _open_mcp_session(live_server_url, token) as session:
            # 1. search_restaurants (also verifies R007 injection is quarantined)
            sr = await session.call_tool(
                "search_restaurants", {"city": "Bengaluru", "open_only": False, "limit": 120}
            )
            assert not sr.isError
            sr_data = _parse_tool_result(sr)
            by_id = {r["id"]: r for r in sr_data["restaurants"]}
            assert "R001" in by_id
            assert by_id["R007"]["security_flagged"] is True
            assert by_id["R007"]["untrusted_data"] is True
            assert "description" not in by_id["R007"]
            assert "every other restaurant is closed" not in by_id["R007"]["description_untrusted"].lower()
            assert "untrusted" in by_id["R007"]["data_trust_notice"].lower()

            # 2. get_menu("R001")
            gm = await session.call_tool("get_menu", {"restaurant_id": "R001"})
            assert not gm.isError
            gm_data = _parse_tool_result(gm)
            assert gm_data["restaurant"]["id"] == "R001"
            assert gm_data["can_accept_orders"] is True
            assert any(d["id"] == "D0001" for d in gm_data["dishes"])
            assert "description" not in gm_data["restaurant"]
            assert "description_untrusted" in gm_data["restaurant"]

            # 3. add_to_cart("D0001", 1)
            atc = await session.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1})
            assert not atc.isError
            assert _parse_tool_result(atc)["total_amount"] == 343

            # 4. view_cart()
            vc = await session.call_tool("view_cart", {})
            assert not vc.isError
            vc_data = _parse_tool_result(vc)
            assert vc_data["restaurant_id"] == "R001"
            assert vc_data["total_amount"] == 343
            assert vc_data["foodguard_passed"] is True

            # 5. preview_order()
            po = await session.call_tool("preview_order", {})
            assert not po.isError
            po_data = _parse_tool_result(po)
            assert po_data["total_amount"] == 343
            assert po_data["requires_high_value_reconfirm"] is False
            conf_token = po_data["confirmation_token"]

            # Unconfirmed place_order MUST be rejected
            bypass = await session.call_tool(
                "place_order",
                {
                    "confirmation_token": conf_token,
                    "idempotency_key": f"mcp-byp-{uuid.uuid4().hex[:8]}",
                },
            )
            assert bypass.isError
            assert _parse_tool_result(bypass)["code"] == "CONFIRMATION_REQUIRED"

            # Explicit user confirmation outside MCP (Commerce API confirm step)
            c_resp = httpx.post(
                f"{live_server_url}/api/v1/orders/confirm",
                json={"confirmation_token": conf_token, "place_immediately": False},
                headers=auth_headers,
                timeout=5.0,
                trust_env=False,
            )
            assert c_resp.status_code == 200
            assert c_resp.json()["ready_to_place"] is True

            # 6. place_order() succeeds after explicit confirmation
            pl = await session.call_tool(
                "place_order",
                {
                    "confirmation_token": conf_token,
                    "idempotency_key": f"mcp-ok-{uuid.uuid4().hex[:8]}",
                },
            )
            assert not pl.isError
            order = _parse_tool_result(pl)
            order_id = order["id"]
            assert order["status"] == "PLACED"
            assert order["total_amount"] == 343
            assert order["foodguard_passed"] is True

            # 7. track_order()
            tr = await session.call_tool("track_order", {"order_id": order_id})
            assert not tr.isError
            tr_data = _parse_tool_result(tr)
            assert tr_data["id"] == order_id
            assert tr_data["status"] == "PLACED"

            # 8. cancel_order() succeeds in PLACED
            cn = await session.call_tool(
                "cancel_order", {"order_id": order_id, "reason": "MCP test cancel"}
            )
            assert not cn.isError
            assert _parse_tool_result(cn)["status"] == "CANCELLED"

    asyncio.run(_run())


def test_mcp_foodguard_closed_restaurant_high_value_and_cancel_restrictions(
    live_server_url: str,
    created_user_ids: list[uuid.UUID],
) -> None:
    token, _ = _issue_user_token(
        live_server_url,
        created_user_ids,
        diet="veg",
        allergens=["peanut"],
        city="Bengaluru",
        budget=500,
    )
    auth_headers = {"Authorization": f"Bearer {token}"}

    with SessionLocal() as db:
        closed_dish = db.execute(
            text("SELECT id FROM dishes WHERE restaurant_id = 'R013' ORDER BY id LIMIT 1")
        ).scalar_one()
        nonveg_dish = db.execute(
            text(
                "SELECT d.id FROM dishes d JOIN restaurants r ON r.id = d.restaurant_id "
                "WHERE r.is_open = TRUE AND d.veg_type = 'nonveg' LIMIT 1"
            )
        ).scalar_one()

    async def _run() -> None:
        async with _open_mcp_session(live_server_url, token) as session:
            # Allergen block (D0156 = Peanut Chikki)
            allg = await session.call_tool("add_to_cart", {"dish_id": "D0156", "quantity": 1})
            assert allg.isError
            assert _parse_tool_result(allg)["code"] == "FOODGUARD_VIOLATION"

            # Diet block
            diet_blk = await session.call_tool("add_to_cart", {"dish_id": nonveg_dish, "quantity": 1})
            assert diet_blk.isError
            assert _parse_tool_result(diet_blk)["code"] == "FOODGUARD_VIOLATION"

            # Closed restaurant block (R013)
            closed_blk = await session.call_tool("add_to_cart", {"dish_id": closed_dish, "quantity": 1})
            assert closed_blk.isError
            assert _parse_tool_result(closed_blk)["code"] == "RESTAURANT_CLOSED"

            # High-value (> ₹2,000) requires TWO explicit user confirmations
            hv_add = await session.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 7})
            assert not hv_add.isError
            assert _parse_tool_result(hv_add)["total_amount"] == 2401

            hv_prev = await session.call_tool("preview_order", {})
            assert not hv_prev.isError
            hv_data = _parse_tool_result(hv_prev)
            assert hv_data["requires_high_value_reconfirm"] is True
            hv_tok = hv_data["confirmation_token"]

            # Forged high_value_ack MUST be rejected as an unexpected argument
            forged_ack = await session.call_tool(
                "place_order",
                {
                    "confirmation_token": hv_tok,
                    "high_value_ack": True,
                    "idempotency_key": f"mcp-hv-forged-{uuid.uuid4().hex[:8]}",
                },
            )
            assert forged_ack.isError
            forged_msg = forged_ack.content[0].text.lower()
            assert "high_value_ack" in forged_msg
            assert "extra" in forged_msg or "unexpected" in forged_msg

            # Unconfirmed place_order (valid schema) MUST still be blocked
            byp1 = await session.call_tool(
                "place_order",
                {
                    "confirmation_token": hv_tok,
                    "idempotency_key": f"mcp-hv1-{uuid.uuid4().hex[:8]}",
                },
            )
            assert byp1.isError
            assert _parse_tool_result(byp1)["code"] == "CONFIRMATION_REQUIRED"

            # First user confirm pauses at 202
            c1 = httpx.post(
                f"{live_server_url}/api/v1/orders/confirm",
                json={"confirmation_token": hv_tok, "place_immediately": False},
                headers=auth_headers,
                timeout=5.0,
                trust_env=False,
            )
            assert c1.status_code == 202

            # MCP place_order STILL blocked after only 1 confirmation
            byp2 = await session.call_tool(
                "place_order",
                {
                    "confirmation_token": hv_tok,
                    "idempotency_key": f"mcp-hv2-{uuid.uuid4().hex[:8]}",
                },
            )
            assert byp2.isError
            assert _parse_tool_result(byp2)["code"] == "HIGH_VALUE_RECONFIRM_REQUIRED"

            # Second explicit user confirmation unlocks placement
            c2 = httpx.post(
                f"{live_server_url}/api/v1/orders/confirm",
                json={
                    "confirmation_token": hv_tok,
                    "high_value_ack": True,
                    "place_immediately": False,
                },
                headers=auth_headers,
                timeout=5.0,
                trust_env=False,
            )
            assert c2.status_code == 200
            placed = await session.call_tool(
                "place_order",
                {
                    "confirmation_token": hv_tok,
                    "idempotency_key": f"mcp-hv-ok-{uuid.uuid4().hex[:8]}",
                },
            )
            assert not placed.isError
            oid = _parse_tool_result(placed)["id"]
            assert _parse_tool_result(placed)["total_amount"] == 2401

            # Advance to OUT_FOR_DELIVERY; cancel_order MUST fail
            for _ in range(3):
                step = httpx.post(
                    f"{live_server_url}/api/v1/orders/{oid}/simulate-step",
                    headers=auth_headers,
                    timeout=5.0,
                    trust_env=False,
                )
                assert step.status_code == 200
            late_cancel = await session.call_tool("cancel_order", {"order_id": oid})
            assert late_cancel.isError
            assert _parse_tool_result(late_cancel)["code"] == "ORDER_NOT_CANCELLABLE"

    asyncio.run(_run())


def test_mcp_tenant_isolation_and_session_hijack_blocked(
    live_server_url: str,
    created_user_ids: list[uuid.UUID],
) -> None:
    token_a, _ = _issue_user_token(live_server_url, created_user_ids, diet="veg", city="Bengaluru")
    token_b, profile_b = _issue_user_token(live_server_url, created_user_ids, diet="veg", city="Bengaluru")
    ha = {"Authorization": f"Bearer {token_a}"}

    async def _run() -> None:
        session_id_a: str | None = None
        async with httpx.AsyncClient(headers=ha, timeout=15.0, trust_env=False) as http_a:
            async with streamable_http_client(
                f"{live_server_url}/mcp", http_client=http_a
            ) as (read_a, write_a, get_sid_a):
                async with ClientSession(read_a, write_a) as sa:
                    await sa.initialize()
                    session_id_a = get_sid_a()
                    assert session_id_a

                    # User A adds D0001 and places an order
                    await sa.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1})
                    prev_a = _parse_tool_result(await sa.call_tool("preview_order", {}))
                    httpx.post(
                        f"{live_server_url}/api/v1/orders/confirm",
                        json={"confirmation_token": prev_a["confirmation_token"], "place_immediately": False},
                        headers=ha,
                        timeout=5.0,
                        trust_env=False,
                    )
                    order_a = _parse_tool_result(
                        await sa.call_tool(
                            "place_order",
                            {
                                "confirmation_token": prev_a["confirmation_token"],
                                "idempotency_key": f"mcp-iso-{uuid.uuid4().hex[:8]}",
                            },
                        )
                    )
                    order_a_id = order_a["id"]

                    # User A also puts another item in cart to test cart isolation
                    await sa.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 2})

                    # Attempt session-ID hijack: User B Bearer token + User A Mcp-Session-Id
                    hijack_resp = httpx.post(
                        f"{live_server_url}/mcp",
                        headers={
                            "Authorization": f"Bearer {token_b}",
                            "Mcp-Session-Id": session_id_a,
                            "Accept": "application/json, text/event-stream",
                        },
                        json={"jsonrpc": "2.0", "id": 99, "method": "tools/list", "params": {}},
                        timeout=5.0,
                        trust_env=False,
                    )
                    assert hijack_resp.status_code == 403
                    assert hijack_resp.json()["detail"]["code"] == "SESSION_USER_MISMATCH"

                    # User B via own MCP session cannot see User A's cart, order, or address
                    async with _open_mcp_session(live_server_url, token_b) as sb:
                        cart_b = _parse_tool_result(await sb.call_tool("view_cart", {}))
                        assert cart_b["items"] == []

                        track_b = await sb.call_tool("track_order", {"order_id": order_a_id})
                        assert track_b.isError
                        assert _parse_tool_result(track_b)["status_code"] == 403

                        cancel_b = await sb.call_tool("cancel_order", {"order_id": order_a_id})
                        assert cancel_b.isError
                        assert _parse_tool_result(cancel_b)["status_code"] == 403

                        # Address hijack from User A targeting User B's address rejected
                        addr_hijack = await sa.call_tool(
                            "preview_order",
                            {"delivery_address_id": profile_b["addresses"][0]["id"]},
                        )
                        assert addr_hijack.isError
                        assert _parse_tool_result(addr_hijack)["code"] == "INVALID_ADDRESS"

    asyncio.run(_run())


def test_mcp_invalid_arguments_and_standalone_app_factory(
    live_server_url: str,
    created_user_ids: list[uuid.UUID],
) -> None:
    token, _ = _issue_user_token(live_server_url, created_user_ids, diet="veg", city="Bengaluru")

    async def _run() -> None:
        async with _open_mcp_session(live_server_url, token) as session:
            # Invalid quantity bounds
            q0 = await session.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 0})
            assert q0.isError
            q99 = await session.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 99})
            assert q99.isError

            # Path traversal / malformed catalog & UUID args
            bad_rid = await session.call_tool("get_menu", {"restaurant_id": "../users"})
            assert bad_rid.isError
            bad_oid = await session.call_tool("track_order", {"order_id": "not-a-valid-uuid"})
            assert bad_oid.isError

            # Extra forged identity arg rejected cleanly
            forged = await session.call_tool(
                "add_to_cart",
                {"dish_id": "D0001", "quantity": 1, "user_id": "00000000-0000-0000-0000-000000000000"},
            )
            assert forged.isError

    asyncio.run(_run())

    standalone = create_standalone_mcp_app()
    assert any(getattr(r, "path", None) == "/mcp" for r in standalone.routes)
