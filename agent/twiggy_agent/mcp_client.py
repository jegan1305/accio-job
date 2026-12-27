"""Authenticated Streamable HTTP MCP client for the LangGraph agent.

Connects to the existing M3 `/mcp` endpoint using the official Python MCP SDK
(`mcp.client.streamable_http.streamable_http_client`) forwarding the caller's
validated Bearer token. Never duplicates commerce or FoodGuard business logic.
"""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator
from urllib.parse import urlparse

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


class MCPToolCallError(RuntimeError):
    """Structured error returned when an MCP tool returns isError=True."""

    def __init__(self, tool_name: str, payload: dict[str, Any]) -> None:
        self.tool_name = tool_name
        self.payload = payload
        super().__init__(str(payload.get("message") or f"MCP tool '{tool_name}' failed."))


def _parse_mcp_payload(result: Any) -> dict[str, Any]:
    if not getattr(result, "content", None):
        return {}
    text_block = str(result.content[0].text)
    if getattr(result, "isError", False) and text_block.startswith("Error executing tool "):
        _, sep, remainder = text_block.partition(": ")
        if sep:
            text_block = remainder
    try:
        parsed = json.loads(text_block)
        return parsed if isinstance(parsed, dict) else {"data": parsed}
    except json.JSONDecodeError:
        return {"code": "MCP_TOOL_ERROR", "message": text_block}


def _is_loopback_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host in {"127.0.0.1", "localhost", "::1"}


class MCPToolClient:
    """Thin async client wrapping the 8 authenticated MCP tools at /mcp."""

    def __init__(self, *, mcp_url: str, bearer_token: str, timeout_seconds: float = 20.0) -> None:
        self._mcp_url = mcp_url
        self._bearer_token = bearer_token
        self._timeout_seconds = timeout_seconds

    @asynccontextmanager
    async def session(self) -> AsyncIterator[ClientSession]:
        headers = {"Authorization": f"Bearer {self._bearer_token}"}
        trust_env = not _is_loopback_url(self._mcp_url)
        async with httpx.AsyncClient(
            headers=headers,
            timeout=self._timeout_seconds,
            trust_env=trust_env,
        ) as http_client:
            async with streamable_http_client(
                self._mcp_url,
                http_client=http_client,
            ) as (read_stream, write_stream, _get_session_id):
                async with ClientSession(read_stream, write_stream) as mcp_session:
                    await mcp_session.initialize()
                    yield mcp_session

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
        *,
        session: ClientSession | None = None,
    ) -> dict[str, Any]:
        args = {k: v for k, v in (arguments or {}).items() if v is not None}
        if session is not None:
            res = await session.call_tool(name, args)
        else:
            async with self.session() as active_session:
                res = await active_session.call_tool(name, args)
        payload = _parse_mcp_payload(res)
        if getattr(res, "isError", False):
            raise MCPToolCallError(name, payload)
        return payload

    async def call_commerce_confirm(
        self,
        *,
        api_base_url: str,
        confirmation_token: str,
        high_value_ack: bool = False,
        idempotency_key: str | None = None,
    ) -> tuple[int, dict[str, Any]]:
        """Invoke the explicit Commerce API user-confirmation step.

        Called strictly when the authenticated user explicitly confirms in a
        subsequent turn or via structured `confirm_action`.
        """
        url = f"{api_base_url.rstrip('/')}/api/v1/orders/confirm"
        headers = {"Authorization": f"Bearer {self._bearer_token}"}
        body: dict[str, Any] = {
            "confirmation_token": confirmation_token,
            "high_value_ack": high_value_ack,
            "place_immediately": False,
        }
        if idempotency_key:
            body["idempotency_key"] = idempotency_key
        trust_env = not _is_loopback_url(url)
        async with httpx.AsyncClient(
            headers=headers,
            timeout=self._timeout_seconds,
            trust_env=trust_env,
        ) as client:
            resp = await client.post(url, json=body)
        try:
            data = resp.json()
        except ValueError:
            data = {"code": "CONFIRM_ERROR", "message": "Unexpected confirmation response."}
        return resp.status_code, data if isinstance(data, dict) else {"data": data}
