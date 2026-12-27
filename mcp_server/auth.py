"""Bearer token authentication middleware and tenant context for /mcp.

Validates Authorization: Bearer <token> against PostgreSQL `auth_tokens` on
every HTTP request, binds the authenticated user ID and token into strict
request-scoped ContextVars, prevents cross-user Mcp-Session-Id hijacking,
and never logs or echoes raw authentication tokens.
"""

from __future__ import annotations

import json
import logging
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from starlette.types import ASGIApp, Receive, Scope, Send

from app.db.session import SessionLocal
from app.security.auth_tokens import resolve_user_from_bearer

logger = logging.getLogger(__name__)

MCP_SESSION_HEADER = b"mcp-session-id"


@dataclass(frozen=True)
class AuthenticatedMCPContext:
    user_id: UUID
    bearer_token: str


_current_mcp_auth: ContextVar[AuthenticatedMCPContext | None] = ContextVar(
    "current_mcp_auth", default=None
)


def get_mcp_auth_context() -> AuthenticatedMCPContext:
    """Return the authenticated MCP caller context for the active request."""
    ctx = _current_mcp_auth.get()
    if ctx is None:
        raise RuntimeError("Missing authenticated MCP request context.")
    return ctx


def _extract_bearer_token(headers: list[tuple[bytes, bytes]]) -> tuple[str | None, str | None]:
    """Extract and syntax-check Authorization: Bearer <token>.

    Returns (token, error_code). Never includes token text in error values.
    """
    auth_values = [v for k, v in headers if k.lower() == b"authorization"]
    if not auth_values:
        return None, "AUTH_REQUIRED"
    if len(auth_values) > 1:
        return None, "INVALID_TOKEN"

    try:
        raw_header = auth_values[0].decode("ascii").strip()
    except UnicodeDecodeError:
        return None, "INVALID_TOKEN"

    parts = raw_header.split(" ")
    if len(parts) != 2 or parts[0] != "Bearer" or not parts[1] or len(parts[1]) < 16:
        return None, "INVALID_TOKEN"
    return parts[1], None


def _get_header_value(headers: list[tuple[bytes, bytes]], name: bytes) -> str | None:
    for k, v in headers:
        if k.lower() == name:
            try:
                return v.decode("ascii").strip()
            except UnicodeDecodeError:
                return None
    return None


async def _send_json_error(
    send: Send,
    *,
    status_code: int,
    code: str,
    message: str,
    www_authenticate: bool = False,
) -> None:
    body = json.dumps({"detail": {"code": code, "message": message}}).encode("utf-8")
    headers: list[tuple[bytes, bytes]] = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode("ascii")),
    ]
    if www_authenticate:
        headers.append((b"www-authenticate", b"Bearer"))
    await send({"type": "http.response.start", "status": status_code, "headers": headers})
    await send({"type": "http.response.body", "body": body})


class MCPBearerAuthMiddleware:
    """ASGI middleware enforcing Bearer auth & session ownership on every /mcp call."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._session_owners: dict[str, UUID] = {}

    def clear_sessions(self) -> None:
        self._session_owners.clear()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers: list[tuple[bytes, bytes]] = list(scope.get("headers") or [])
        raw_token, err_code = _extract_bearer_token(headers)
        if raw_token is None:
            await _send_json_error(
                send,
                status_code=401,
                code=err_code or "AUTH_REQUIRED",
                message=(
                    "Missing Bearer token."
                    if err_code == "AUTH_REQUIRED"
                    else "Malformed Authorization Bearer header."
                ),
                www_authenticate=True,
            )
            return

        with SessionLocal() as db:
            user = resolve_user_from_bearer(db, raw_token)

        if user is None:
            logger.warning("Rejected invalid, expired, or revoked MCP Bearer token.")
            await _send_json_error(
                send,
                status_code=401,
                code="INVALID_TOKEN",
                message="Invalid, revoked, or expired Bearer token.",
                www_authenticate=True,
            )
            return

        session_id = _get_header_value(headers, MCP_SESSION_HEADER)
        if session_id is not None:
            owner = self._session_owners.get(session_id)
            if owner is not None and owner != user.id:
                logger.warning(
                    "Blocked cross-user MCP session access (authenticated user mismatch)."
                )
                await _send_json_error(
                    send,
                    status_code=403,
                    code="SESSION_USER_MISMATCH",
                    message="MCP session belongs to a different authenticated user.",
                )
                return

        async def _send_with_session_binding(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.start":
                resp_headers = list(message.get("headers") or [])
                issued_sid = _get_header_value(resp_headers, MCP_SESSION_HEADER)
                if issued_sid:
                    if scope.get("method") == "DELETE":
                        self._session_owners.pop(issued_sid, None)
                    else:
                        self._session_owners.setdefault(issued_sid, user.id)
                elif session_id and scope.get("method") == "DELETE":
                    self._session_owners.pop(session_id, None)
            await send(message)

        token_handle = _current_mcp_auth.set(
            AuthenticatedMCPContext(user_id=user.id, bearer_token=raw_token)
        )
        try:
            await self.app(scope, receive, _send_with_session_binding)
        finally:
            _current_mcp_auth.reset(token_handle)
