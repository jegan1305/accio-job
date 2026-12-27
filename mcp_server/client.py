"""Typed async client delegating all MCP tool calls to the M2 Commerce API.

Forwards the authenticated caller's validated Bearer token verbatim to FastAPI
so every business rule (FoodGuard, SmartRank, TrustLens, ETA, closed-restaurant
blocking, confirmation tokens, high-value re-confirm, row locking, and audit
logging) runs once inside the authoritative M2 Commerce API.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
from mcp.server.fastmcp.exceptions import ToolError
from starlette.types import ASGIApp

from mcp_server.auth import get_mcp_auth_context


class CommerceAPIClient:
    """HTTP/ASGI client calling the existing M2 FastAPI Commerce API."""

    def __init__(
        self,
        *,
        asgi_app: ASGIApp | None = None,
        base_url: str = "",
        timeout_seconds: float = 15.0,
    ) -> None:
        if asgi_app is None and not base_url:
            raise ValueError("Either asgi_app or base_url must be provided.")
        self._asgi_app = asgi_app
        self._base_url = base_url.rstrip("/") if base_url else "http://commerce.internal"
        self._timeout_seconds = timeout_seconds

    def _build_client(self, bearer_token: str) -> httpx.AsyncClient:
        headers = {"Authorization": f"Bearer {bearer_token}"}
        if self._asgi_app is not None:
            transport = httpx.ASGITransport(app=self._asgi_app)
            return httpx.AsyncClient(
                transport=transport,
                base_url=self._base_url,
                headers=headers,
                timeout=self._timeout_seconds,
            )
        return httpx.AsyncClient(
            base_url=self._base_url,
            headers=headers,
            timeout=self._timeout_seconds,
        )

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | list[tuple[str, Any]] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        ctx = get_mcp_auth_context()
        async with self._build_client(ctx.bearer_token) as client:
            resp = await client.request(method, path, params=params, json=json_body)

        if resp.status_code >= 400:
            error_payload = self._format_error(resp)
            raise ToolError(json.dumps(error_payload, ensure_ascii=False))

        try:
            data = resp.json()
        except ValueError as exc:
            raise ToolError(
                json.dumps(
                    {
                        "status_code": resp.status_code,
                        "code": "INVALID_UPSTREAM_RESPONSE",
                        "message": "Commerce API returned non-JSON response.",
                    }
                )
            ) from exc
        if isinstance(data, dict):
            return data
        return {"data": data}

    @staticmethod
    def _format_error(resp: httpx.Response) -> dict[str, Any]:
        try:
            body = resp.json()
        except ValueError:
            return {
                "status_code": resp.status_code,
                "code": "COMMERCE_API_ERROR",
                "message": "Request failed.",
            }
        detail = body.get("detail", body) if isinstance(body, dict) else body
        if isinstance(detail, dict):
            out: dict[str, Any] = {
                "status_code": resp.status_code,
                "code": detail.get("code", "COMMERCE_API_ERROR"),
                "message": detail.get("message", "Request failed."),
            }
            if "violations" in detail:
                out["violations"] = detail["violations"]
            return out
        return {
            "status_code": resp.status_code,
            "code": "VALIDATION_ERROR" if resp.status_code == 422 else "COMMERCE_API_ERROR",
            "message": "Invalid tool arguments or request rejected."
            if resp.status_code == 422
            else str(detail),
        }
