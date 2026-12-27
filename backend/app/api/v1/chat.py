"""SSE streaming chat endpoint: POST /api/v1/chat (Milestone 4)."""

from __future__ import annotations

import json
import logging
import sys
from collections.abc import AsyncIterator
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_current_user
from app.config import PROJECT_ROOT, get_settings
from app.db.models import User
from app.db.session import SessionLocal, get_db
from app.services.audit import log_security_event

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from agent.twiggy_agent.graph import build_agent_graph  # noqa: E402
from agent.twiggy_agent.llm import LLMConfigurationError, build_llm_adapter  # noqa: E402
from agent.twiggy_agent.memory import ConversationStore  # noqa: E402

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["chat"])

_conversation_store = ConversationStore()


def get_conversation_store() -> ConversationStore:
    return _conversation_store


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=2000)
    thread_id: str | None = Field(default=None, max_length=80)
    delivery_address_id: UUID | None = None
    confirm_action: Literal["confirm", "confirm_high_value", "reject"] | None = None
    idempotency_key: str | None = Field(default=None, min_length=4, max_length=128)


def _sse_event(event_name: str, payload: dict[str, Any]) -> str:
    return f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False, default=str)}\n\n"


def _chunk_text(text: str, chunk_size: int = 80) -> list[str]:
    if not text:
        return []
    return [text[i : i + chunk_size] for i in range(0, len(text), chunk_size)]


def _extract_raw_bearer(authorization: str | None) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "AUTH_REQUIRED", "message": "Missing Bearer token."},
            headers={"WWW-Authenticate": "Bearer"},
        )
    return authorization[len("Bearer ") :].strip()


def _serialize_profile(user: User) -> dict[str, Any]:
    return {
        "id": str(user.id),
        "display_name": user.display_name,
        "diet": user.diet,
        "allergens": list(user.allergens),
        "default_city": user.default_city,
        "default_budget": user.default_budget,
        "addresses": [
            {
                "id": str(a.id),
                "label": a.label,
                "address_line": a.address_line,
                "city": a.city,
                "lat": a.lat,
                "lng": a.lng,
                "is_default": a.is_default,
            }
            for a in user.addresses
        ],
    }


@router.post("/chat")
async def chat_stream(
    payload: ChatRequest,
    request: Request,
    authorization: str | None = Header(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """Run the LangGraph AI agent with authenticated MCP tools and stream SSE events."""
    settings = get_settings()
    raw_token = _extract_raw_bearer(authorization)
    loaded_user = db.execute(
        select(User)
        .options(selectinload(User.addresses))
        .where(User.id == current_user.id)
    ).scalar_one()
    user_profile = _serialize_profile(loaded_user)
    thread_id = _conversation_store.ensure_thread_id(payload.thread_id)

    base_url = (settings.agent_api_base_url or str(request.base_url)).rstrip("/")
    mcp_url = settings.agent_mcp_url or f"{base_url}{settings.mcp_path}"

    async def event_generator() -> AsyncIterator[str]:
        try:
            llm = build_llm_adapter(settings)
        except LLMConfigurationError as exc:
            yield _sse_event(
                "error",
                {"code": "LLM_NOT_CONFIGURED", "message": str(exc)},
            )
            return

        yield _sse_event(
            "meta",
            {
                "thread_id": thread_id,
                "llm_provider": llm.provider,
                "model": llm.model,
                "user_diet": user_profile["diet"],
                "user_city": user_profile["default_city"],
            },
        )

        graph = build_agent_graph(
            llm=llm,
            memory=_conversation_store,
            mcp_url=mcp_url,
            api_base_url=base_url,
            high_value_threshold_inr=settings.high_value_threshold_inr,
            api_key_to_scrub=settings.gemini_api_key,
        )

        initial_state: dict[str, Any] = {
            "user_id": str(loaded_user.id),
            "bearer_token": raw_token,
            "thread_id": thread_id,
            "user_profile": user_profile,
            "delivery_address_id": (
                str(payload.delivery_address_id) if payload.delivery_address_id else None
            ),
            "idempotency_key": payload.idempotency_key,
            "confirm_action": payload.confirm_action,
            "user_message": payload.message,
        }

        emitted_status_count = 0
        emitted_tool_count = 0
        emitted_candidates_live = False
        emitted_tokens_live = False
        final_state: dict[str, Any] = {}

        try:
            async for stream_mode, chunk in graph.astream(
                initial_state, stream_mode=["values", "custom"]
            ):
                if stream_mode == "custom" and isinstance(chunk, dict):
                    ctype = chunk.get("type")
                    if ctype == "candidates":
                        emitted_candidates_live = True
                        yield _sse_event(
                            "candidates",
                            {
                                "safe_candidates": chunk.get("safe_candidates") or [],
                                "rejected_count": int(chunk.get("rejected_count") or 0),
                                "untrusted_warnings": chunk.get("untrusted_warnings") or [],
                            },
                        )
                    elif ctype == "token" and chunk.get("text"):
                        emitted_tokens_live = True
                        yield _sse_event("token", {"text": str(chunk["text"])})
                    continue

                if stream_mode == "values" and isinstance(chunk, dict):
                    final_state = chunk
                    statuses = chunk.get("status_trace") or []
                    while emitted_status_count < len(statuses):
                        yield _sse_event("status", statuses[emitted_status_count])
                        emitted_status_count += 1
                    tool_events = chunk.get("tool_events") or []
                    while emitted_tool_count < len(tool_events):
                        yield _sse_event("tool_call", tool_events[emitted_tool_count])
                        emitted_tool_count += 1
        except Exception:
            logger.exception("LangGraph agent execution failed for thread %s", thread_id)
            yield _sse_event(
                "error",
                {
                    "code": "AGENT_EXECUTION_ERROR",
                    "message": "Agent could not complete your request safely.",
                },
            )
            return

        # Persist security audit events emitted by prompt guard / output policy guard
        audit_events = final_state.get("audit_events") or []
        if audit_events:
            with SessionLocal() as audit_db:
                for ev in audit_events:
                    log_security_event(
                        audit_db,
                        event_category=str(ev.get("event_category", "agent_security_event")),
                        severity=str(ev.get("severity", "medium")),
                        user_id=loaded_user.id,
                        source_entity=ev.get("source_entity"),
                        details=dict(ev.get("details") or {}),
                    )
                audit_db.commit()

        candidates = final_state.get("safe_candidates") or []
        if not emitted_candidates_live and (candidates or final_state.get("untrusted_warnings")):
            yield _sse_event(
                "candidates",
                {
                    "safe_candidates": candidates,
                    "rejected_count": len(final_state.get("rejected_candidates") or []),
                    "untrusted_warnings": final_state.get("untrusted_warnings") or [],
                },
            )

        preview = final_state.get("cart_preview")
        conf_state = str(final_state.get("confirmation_state") or "none")
        if isinstance(preview, dict) and conf_state in {
            "pending_confirmation",
            "pending_high_value_reconfirm",
        }:
            yield _sse_event(
                "preview",
                {
                    "preview": preview,
                    "confirmation_state": conf_state,
                    "requires_high_value_reconfirm": bool(
                        preview.get("requires_high_value_reconfirm")
                    ),
                },
            )

        order_res = final_state.get("order_result")
        if isinstance(order_res, dict) and order_res.get("id"):
            yield _sse_event("order", {"order": order_res})

        response_text = str(final_state.get("response_text") or "")
        # Deterministic / mock paths have no upstream LLM stream; emit guarded text as token events.
        # Genuine Gemini streaming paths emit token events live via StreamingOutputPolicyGuard above.
        if not emitted_tokens_live and not final_state.get("tokens_already_streamed"):
            for part in _chunk_text(response_text):
                yield _sse_event("token", {"text": part})

        yield _sse_event(
            "done",
            {
                "thread_id": thread_id,
                "confirmation_state": conf_state,
                "tools_used": list(final_state.get("tools_used") or []),
                "needs_clarification": bool(final_state.get("needs_clarification")),
                "security_flags": list(final_state.get("security_flags") or []),
                "policy_guard_triggered": bool(final_state.get("policy_guard_triggered")),
                "response_text": response_text,
            },
        )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
