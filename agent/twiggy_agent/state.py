"""Typed state definition for the Twiggy Genie LangGraph StateGraph."""

from __future__ import annotations

from typing import Any, Literal, TypedDict

ConfirmationState = Literal[
    "none",
    "pending_confirmation",
    "pending_high_value_reconfirm",
    "confirmed",
]


class AgentState(TypedDict, total=False):
    # Identity & auth (always injected server-side from validated Bearer token)
    user_id: str
    bearer_token: str
    thread_id: str
    user_profile: dict[str, Any]
    delivery_address_id: str | None
    idempotency_key: str | None
    confirm_action: str | None

    # Turn input & multi-turn memory context
    user_message: str
    messages: list[dict[str, str]]
    prior_context: dict[str, Any]

    # Parsed intent & clarification routing
    parsed_intent: dict[str, Any]
    needs_clarification: bool
    clarifying_question: str | None

    # MCP tool trace & retrieved data
    tools_used: list[str]
    tool_events: list[dict[str, Any]]
    restaurants_found: list[dict[str, Any]]
    menu_dishes: list[dict[str, Any]]
    untrusted_warnings: list[dict[str, Any]]
    dataset_drift_note: str | None

    # Deterministic FoodGuard + SmartRank / TrustLens outputs
    safe_candidates: list[dict[str, Any]]
    rejected_candidates: list[dict[str, Any]]
    refusal_reason: str | None

    # Cart, preview, order & confirmation state
    cart_data: dict[str, Any] | None
    cart_preview: dict[str, Any] | None
    order_result: dict[str, Any] | None
    confirmation_state: ConfirmationState

    # Security & response synthesis
    security_flags: list[str]
    policy_guard_triggered: bool
    policy_guard_rules: list[str]
    tokens_already_streamed: bool
    candidates_already_emitted: bool
    response_text: str
    audit_events: list[dict[str, Any]]
    status_trace: list[dict[str, str]]
    error: dict[str, Any] | None
