"""Standalone ASGI entrypoint for the Twiggy Genie MCP Server.

Run separately against a live M2 Commerce API via:
    COMMERCE_API_BASE_URL=http://127.0.0.1:8000 uvicorn mcp_server.app:app --port 8001
"""

from __future__ import annotations

import os
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from starlette.applications import Starlette
from starlette.routing import Route

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from mcp_server.client import CommerceAPIClient  # noqa: E402
from mcp_server.server import build_authenticated_mcp_asgi_app, create_mcp_server  # noqa: E402


def create_standalone_mcp_app() -> Starlette:
    base_url = os.environ.get("COMMERCE_API_BASE_URL", "http://127.0.0.1:8000")
    allowed_hosts_env = os.environ.get("MCP_ALLOWED_HOSTS", "")
    allowed_hosts = (
        [h.strip() for h in allowed_hosts_env.split(",") if h.strip()]
        if allowed_hosts_env
        else ["127.0.0.1:*", "localhost:*", "testserver"]
    )
    api_client = CommerceAPIClient(base_url=base_url)
    mcp = create_mcp_server(api_client, allowed_hosts=allowed_hosts, streamable_http_path="/mcp")
    protected_app, auth_middleware = build_authenticated_mcp_asgi_app(mcp)

    @asynccontextmanager
    async def lifespan(_app: Starlette) -> AsyncIterator[None]:
        async with mcp.session_manager.run():
            try:
                yield
            finally:
                auth_middleware.clear_sessions()

    return Starlette(
        routes=[Route("/mcp", endpoint=protected_app)],
        lifespan=lifespan,
    )


app = create_standalone_mcp_app()
