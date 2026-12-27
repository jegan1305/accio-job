"""Twiggy Genie FastAPI Commerce API + Official MCP Server entrypoint (Milestone 3)."""

from __future__ import annotations

import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.routing import Route

from app.api.eval_auth import router as eval_auth_router
from app.api.v1.cart import router as cart_router
from app.api.v1.chat import router as chat_router
from app.api.v1.dishes import router as dishes_router
from app.api.v1.health import router as health_router
from app.api.v1.orders import router as orders_router
from app.api.v1.restaurants import router as restaurants_router
from app.api.v1.security import router as security_router
from app.api.v1.users import router as users_router
from app.config import PROJECT_ROOT, get_settings
from app.services.order_simulator import OrderSimulatorWorker

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from mcp_server.client import CommerceAPIClient  # noqa: E402
from mcp_server.server import (  # noqa: E402
    build_authenticated_mcp_asgi_app,
    create_mcp_server,
    ensure_fresh_session_manager,
)


def create_app() -> FastAPI:
    settings = get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        """Manage background order-status simulator & MCP Streamable HTTP session lifecycle."""
        worker = OrderSimulatorWorker()
        app.state.order_simulator_worker = worker
        if settings.order_simulator_enabled and settings.order_sim_auto_worker_enabled:
            await worker.start()

        mcp = getattr(app.state, "mcp_server", None)
        mcp_auth = getattr(app.state, "mcp_auth_middleware", None)
        if settings.mcp_enabled and mcp is not None and mcp_auth is not None:
            ensure_fresh_session_manager(mcp, mcp_auth)
            async with mcp.session_manager.run():
                try:
                    yield
                finally:
                    mcp_auth.clear_sessions()
                    await worker.stop()
        else:
            try:
                yield
            finally:
                await worker.stop()

    app = FastAPI(
        title="Twiggy Genie Commerce API",
        version="0.4.0",
        description=(
            "Authoritative Twiggy Commerce API with deterministic FoodGuard safety, "
            "SmartRank transparent ranking, TrustLens explanations, server-side ETA, "
            "hashed snapshot-bound confirmation tokens, deterministic order lifecycle, "
            "authenticated Streamable HTTP MCP server at /mcp, and LangGraph AI agent "
            "SSE chat endpoint at /api/v1/chat."
        ),
        lifespan=lifespan,
    )

    allowed_origins = [
        o.strip() for o in settings.cors_allowed_origins.split(",") if o.strip()
    ]
    if allowed_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=allowed_origins,
            allow_credentials=False,
            allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", "Mcp-Session-Id", "Accept"],
            expose_headers=["Mcp-Session-Id"],
        )

    app.include_router(health_router)
    app.include_router(eval_auth_router)
    app.include_router(users_router)
    app.include_router(restaurants_router)
    app.include_router(dishes_router)
    app.include_router(cart_router)
    app.include_router(orders_router)
    app.include_router(security_router)
    app.include_router(chat_router)

    if settings.mcp_enabled:
        allowed_hosts = [h.strip() for h in settings.mcp_allowed_hosts.split(",") if h.strip()]
        api_client = CommerceAPIClient(asgi_app=app)
        mcp = create_mcp_server(
            api_client,
            allowed_hosts=allowed_hosts,
            streamable_http_path=settings.mcp_path,
        )
        protected_mcp_app, mcp_auth = build_authenticated_mcp_asgi_app(mcp)
        app.state.mcp_server = mcp
        app.state.mcp_auth_middleware = mcp_auth
        # Register exact /mcp route (handles POST/GET/DELETE with no 307 redirect).
        app.router.routes.append(Route(settings.mcp_path, endpoint=protected_mcp_app))

    return app


app = create_app()
