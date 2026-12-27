"""Twiggy Genie LangGraph StateGraph agent (Milestone 4).

Orchestrates multi-turn intent parsing, authenticated MCP tool execution across
all 8 tools at `/mcp`, deterministic FoodGuard safety verification, SmartRank +
TrustLens presentation, mandatory order preview + explicit user confirmation
(two-step above ₹2,000), and deterministic output policy enforcement.
"""

from __future__ import annotations

import uuid
from typing import Any

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from agent.twiggy_agent.intent_parser import parse_intent_hybrid
from agent.twiggy_agent.llm import BaseLLMAdapter
from agent.twiggy_agent.mcp_client import MCPToolCallError, MCPToolClient
from agent.twiggy_agent.memory import ConversationStore
from agent.twiggy_agent.prompt_guard import (
    StreamingOutputPolicyGuard,
    apply_output_policy_guard,
    sanitize_retrieved_restaurant,
    wrap_untrusted_catalog_json,
)
from agent.twiggy_agent.state import AgentState
from app.engines.foodguard import evaluate_dish_safety, strictest_diet
from app.engines.smartrank import deduplicate_ranked_dishes


def _append_status(state: AgentState, node: str, message: str) -> list[dict[str, str]]:
    trace = list(state.get("status_trace") or [])
    trace.append({"node": node, "message": message})
    return trace


def _record_tool(
    state: AgentState, tool_name: str, summary: str
) -> tuple[list[str], list[dict[str, Any]]]:
    used = list(state.get("tools_used") or [])
    used.append(tool_name)
    events = list(state.get("tool_events") or [])
    events.append({"tool": tool_name, "summary": summary})
    return used, events


def _format_candidate_lines(candidates: list[dict[str, Any]], max_items: int = 5) -> list[str]:
    lines: list[str] = []
    for idx, d in enumerate(candidates[:max_items], start=1):
        allergens = ", ".join(d.get("allergens") or []) or "none"
        warning = f" | Note: {d['budget_warning']}" if d.get("budget_warning") else ""
        lines.append(
            f"{idx}. {d['name']} ({d['id']}) — {d.get('restaurant_name', d['restaurant_id'])} | "
            f"₹{d['price']} | {d['veg_type']} | spice {d['spice_level']} | "
            f"ETA {d.get('eta_minutes', '?')} min | allergens: {allergens} | "
            f"SmartRank {d.get('smartrank_score', '?')}{warning}"
        )
    return lines


def _format_preview_message(preview: dict[str, Any], state_label: str) -> str:
    items_lines = [
        f"- {it['name']} ({it['dish_id']}) × {it['quantity']} @ ₹{it['unit_price']} = ₹{it['line_total']}"
        for it in preview.get("items") or []
    ]
    addr = preview.get("delivery_address") or {}
    rest = preview.get("restaurant") or {}
    eta = preview.get("eta") or {}
    lines = [
        f"Order Preview from {rest.get('name', rest.get('id', 'Restaurant'))} ({rest.get('id', '')}):",
        *items_lines,
        f"Subtotal: ₹{preview.get('subtotal', 0)} | Delivery fee: ₹{preview.get('delivery_fee', 0)} | "
        f"Tax: ₹{preview.get('tax_amount', 0)} | Total: ₹{preview.get('total_amount', 0)}",
        f"Deliver to: {addr.get('label', 'Address')} — {addr.get('address_line', '')}, {addr.get('city', '')}",
        f"ETA: {eta.get('total_minutes', '?')} min "
        f"(prep {eta.get('prep_minutes', '?')} + travel {eta.get('travel_minutes', '?')} + buffer {eta.get('buffer_minutes', '?')})",
        "FoodGuard: PASSED",
    ]
    if preview.get("budget_warning"):
        lines.append(f"Budget notice: {preview['budget_warning']}")
    for note in preview.get("disclosures") or []:
        lines.append(f"Disclosure: {note}")

    if state_label == "pending_high_value_reconfirm":
        lines.append(
            f"HIGH-VALUE ORDER (₹{preview.get('total_amount', 0)} > ₹{preview.get('high_value_threshold_inr', 2000)}): "
            "Please explicitly confirm a SECOND time to place this order."
        )
    elif preview.get("requires_high_value_reconfirm"):
        lines.append(
            f"HIGH-VALUE ORDER (₹{preview.get('total_amount', 0)} > ₹{preview.get('high_value_threshold_inr', 2000)}): "
            "Two explicit confirmations are required before placement. Please confirm step 1."
        )
    else:
        lines.append("Please explicitly confirm before I place this order.")
    return "\n".join(lines)


def build_agent_graph(
    *,
    llm: BaseLLMAdapter,
    memory: ConversationStore,
    mcp_url: str,
    api_base_url: str,
    high_value_threshold_inr: int = 2000,
    api_key_to_scrub: str = "",
) -> Any:
    """Compile and return the Twiggy Genie LangGraph StateGraph."""

    async def load_profile_and_context(state: AgentState) -> dict[str, Any]:
        record = memory.get(state["user_id"], state["thread_id"])
        return {
            "messages": record.messages,
            "prior_context": record.snapshot_context(),
            "tools_used": [],
            "tool_events": [],
            "untrusted_warnings": [],
            "security_flags": [],
            "audit_events": [],
            "safe_candidates": [],
            "rejected_candidates": [],
            "confirmation_state": record.pending_confirmation_state,  # type: ignore[typeddict-item]
            "cart_preview": record.pending_preview,
            "policy_guard_triggered": False,
            "policy_guard_rules": [],
            "tokens_already_streamed": False,
            "candidates_already_emitted": False,
            "status_trace": _append_status(
                state, "load_profile_and_context", "Loaded profile and thread context."
            ),
        }

    async def parse_intent_node(state: AgentState) -> dict[str, Any]:
        intent = await parse_intent_hybrid(
            state["user_message"],
            llm=llm,
            user_profile=state["user_profile"],
            prior_context=state.get("prior_context") or {},
            confirm_action=state.get("confirm_action"),
        )
        sec_flags = list(state.get("security_flags") or [])
        for f in intent.get("security_flags") or []:
            if f not in sec_flags:
                sec_flags.append(f)
        audit = list(state.get("audit_events") or [])
        if intent.get("security_flags"):
            audit.append(
                {
                    "event_category": "prompt_injection_detected",
                    "severity": "high",
                    "source_entity": f"user_message:{state['thread_id']}",
                    "details": {"flags": list(intent["security_flags"])},
                }
            )
        return {
            "parsed_intent": intent,
            "needs_clarification": bool(intent.get("needs_clarification")),
            "clarifying_question": intent.get("clarifying_question"),
            "security_flags": sec_flags,
            "audit_events": audit,
            "status_trace": _append_status(
                state, "parse_intent", f"Parsed action='{intent.get('action')}'."
            ),
        }

    async def ask_clarifying_question(state: AgentState) -> dict[str, Any]:
        q = state.get("clarifying_question") or (
            "Could you clarify your preferred dish or cuisine, spice level, and budget?"
        )
        return {
            "response_text": q,
            "status_trace": _append_status(
                state, "ask_clarifying_question", "Asking user for clarification."
            ),
        }

    async def handle_direct_mcp_action(state: AgentState) -> dict[str, Any]:
        intent = state["parsed_intent"]
        action = intent.get("action")
        prior = state.get("prior_context") or {}
        mcp_client = MCPToolClient(mcp_url=mcp_url, bearer_token=state["bearer_token"])
        used = list(state.get("tools_used") or [])
        tool_events = list(state.get("tool_events") or [])
        audit = list(state.get("audit_events") or [])

        if action == "reject_confirmation":
            return {
                "confirmation_state": "none",
                "cart_preview": None,
                "response_text": "Okay, I did not place the order. Your cart remains unchanged.",
                "status_trace": _append_status(
                    state, "handle_direct_mcp_action", "Confirmation declined by user."
                ),
            }

        if action == "view_cart":
            try:
                cart = await mcp_client.call_tool("view_cart", {})
                used.append("view_cart")
                tool_events.append({"tool": "view_cart", "summary": f"{len(cart.get('items') or [])} item(s)"})
                if not cart.get("items"):
                    msg = "Your cart is currently empty."
                else:
                    lines = [
                        f"- {i['name']} ({i['dish_id']}) × {i['quantity']} = ₹{i['line_total']}"
                        for i in cart["items"]
                    ]
                    msg = (
                        f"Your cart ({cart.get('restaurant_name', cart.get('restaurant_id'))}):\n"
                        + "\n".join(lines)
                        + f"\nTotal: ₹{cart.get('total_amount', 0)}"
                    )
                    if cart.get("budget_warning"):
                        msg += f"\nBudget notice: {cart['budget_warning']}"
                return {
                    "cart_data": cart,
                    "tools_used": used,
                    "tool_events": tool_events,
                    "response_text": msg,
                    "status_trace": _append_status(state, "handle_direct_mcp_action", "Fetched cart via MCP."),
                }
            except MCPToolCallError as exc:
                return {
                    "tools_used": used,
                    "tool_events": tool_events,
                    "error": exc.payload,
                    "response_text": f"Could not load cart: {exc.payload.get('message', 'error')}",
                    "status_trace": _append_status(state, "handle_direct_mcp_action", "view_cart failed."),
                }

        if action == "track_order":
            oid = str(intent.get("order_id") or "")
            try:
                order = await mcp_client.call_tool("track_order", {"order_id": oid})
                used.append("track_order")
                tool_events.append({"tool": "track_order", "summary": f"{oid}: {order.get('status')}"})
                return {
                    "order_result": order,
                    "tools_used": used,
                    "tool_events": tool_events,
                    "response_text": (
                        f"Order {order.get('order_number', oid)} status: {order.get('status')}. "
                        f"Total: ₹{order.get('total_amount')}. ETA: {order.get('eta_total_minutes')} min."
                    ),
                    "status_trace": _append_status(state, "handle_direct_mcp_action", "Tracked order via MCP."),
                }
            except MCPToolCallError as exc:
                used.append("track_order")
                tool_events.append({"tool": "track_order", "summary": f"rejected: {exc.payload.get('code')}"})
                return {
                    "tools_used": used,
                    "tool_events": tool_events,
                    "error": exc.payload,
                    "response_text": f"Cannot track order: {exc.payload.get('message', 'error')}",
                    "status_trace": _append_status(state, "handle_direct_mcp_action", "track_order rejected."),
                }

        if action == "cancel_order":
            oid = str(intent.get("order_id") or "")
            try:
                order = await mcp_client.call_tool(
                    "cancel_order",
                    {"order_id": oid, "reason": intent.get("reason")},
                )
                used.append("cancel_order")
                tool_events.append({"tool": "cancel_order", "summary": f"{oid}: {order.get('status')}"})
                return {
                    "order_result": order,
                    "tools_used": used,
                    "tool_events": tool_events,
                    "response_text": f"Order {order.get('order_number', oid)} has been cancelled.",
                    "status_trace": _append_status(state, "handle_direct_mcp_action", "Cancelled order via MCP."),
                }
            except MCPToolCallError as exc:
                used.append("cancel_order")
                tool_events.append({"tool": "cancel_order", "summary": f"rejected: {exc.payload.get('code')}"})
                return {
                    "tools_used": used,
                    "tool_events": tool_events,
                    "error": exc.payload,
                    "response_text": f"Cannot cancel order: {exc.payload.get('message', 'error')}",
                    "status_trace": _append_status(state, "handle_direct_mcp_action", "cancel_order rejected."),
                }

        if action == "confirm_order":
            conf_token = prior.get("pending_confirmation_token")
            pending_state = str(prior.get("pending_confirmation_state") or "none")
            preview = prior.get("pending_preview")
            if not conf_token or pending_state not in {
                "pending_confirmation",
                "pending_high_value_reconfirm",
            }:
                audit.append(
                    {
                        "event_category": "confirm_bypass_attempt",
                        "severity": "high",
                        "source_entity": f"thread:{state['thread_id']}",
                        "details": {"reason": "Confirmation received with no pending preview"},
                    }
                )
                return {
                    "confirmation_state": "none",
                    "cart_preview": None,
                    "audit_events": audit,
                    "response_text": (
                        "There is no pending order preview to confirm. Please tell me what you'd like to order first."
                    ),
                    "status_trace": _append_status(
                        state, "handle_direct_mcp_action", "No pending preview to confirm."
                    ),
                }

            is_second_step = (
                pending_state == "pending_high_value_reconfirm"
                and intent.get("confirm_action") == "confirm_high_value"
            )
            status_code, conf_data = await mcp_client.call_commerce_confirm(
                api_base_url=api_base_url,
                confirmation_token=str(conf_token),
                high_value_ack=is_second_step,
                idempotency_key=state.get("idempotency_key"),
            )
            if status_code == 202:
                return {
                    "confirmation_state": "pending_high_value_reconfirm",
                    "cart_preview": preview,
                    "response_text": (
                        _format_preview_message(preview, "pending_high_value_reconfirm")
                        if isinstance(preview, dict)
                        else (
                            f"Order total exceeds ₹{high_value_threshold_inr}. "
                            "Please explicitly confirm a second time to place this order."
                        )
                    ),
                    "status_trace": _append_status(
                        state,
                        "handle_direct_mcp_action",
                        "Paused at high-value second confirmation gate (202).",
                    ),
                }
            if status_code >= 400:
                detail = conf_data.get("detail", conf_data)
                msg = detail.get("message", "Confirmation rejected.") if isinstance(detail, dict) else str(detail)
                return {
                    "confirmation_state": "none",
                    "cart_preview": None,
                    "error": detail if isinstance(detail, dict) else {"message": msg},
                    "response_text": f"Confirmation failed: {msg}",
                    "status_trace": _append_status(
                        state, "handle_direct_mcp_action", "Confirmation rejected by Commerce API."
                    ),
                }

            idem_key = state.get("idempotency_key") or f"chat-{uuid.uuid4().hex[:16]}"
            try:
                order = await mcp_client.call_tool(
                    "place_order",
                    {
                        "confirmation_token": str(conf_token),
                        "idempotency_key": idem_key,
                    },
                )
                used.append("place_order")
                tool_events.append({"tool": "place_order", "summary": f"order {order.get('order_number')}"})
                return {
                    "order_result": order,
                    "confirmation_state": "confirmed",
                    "cart_preview": None,
                    "tools_used": used,
                    "tool_events": tool_events,
                    "response_text": (
                        f"Your order {order.get('order_number')} has been placed! "
                        f"Status: {order.get('status')} | Total: ₹{order.get('total_amount')} | "
                        f"ETA: {order.get('eta_total_minutes')} min."
                    ),
                    "status_trace": _append_status(
                        state, "handle_direct_mcp_action", "Order placed via MCP place_order."
                    ),
                }
            except MCPToolCallError as exc:
                used.append("place_order")
                tool_events.append({"tool": "place_order", "summary": f"rejected: {exc.payload.get('code')}"})
                return {
                    "confirmation_state": "none",
                    "cart_preview": None,
                    "tools_used": used,
                    "tool_events": tool_events,
                    "error": exc.payload,
                    "response_text": f"Could not place order: {exc.payload.get('message', 'error')}",
                    "status_trace": _append_status(
                        state, "handle_direct_mcp_action", "place_order rejected."
                    ),
                }

        return {
            "response_text": "Unsupported direct action.",
            "status_trace": _append_status(state, "handle_direct_mcp_action", "No action taken."),
        }

    async def retrieve_via_mcp(state: AgentState) -> dict[str, Any]:
        intent = state["parsed_intent"]
        city = str(intent.get("city") or state["user_profile"].get("default_city") or "Bengaluru")
        cuisine = intent.get("cuisine")
        rest_id = intent.get("restaurant_id")
        rest_query = intent.get("restaurant_query")
        extra_allergens = list(intent.get("extra_allergens") or [])
        rank_preset = str(intent.get("rank_preset") or "balanced")
        max_price = intent.get("max_price")
        min_spice = intent.get("min_spice")
        max_spice = intent.get("max_spice")

        mcp_client = MCPToolClient(mcp_url=mcp_url, bearer_token=state["bearer_token"])
        used = list(state.get("tools_used") or [])
        tool_events = list(state.get("tool_events") or [])
        untrusted_warnings: list[dict[str, Any]] = []
        sec_flags = list(state.get("security_flags") or [])
        audit = list(state.get("audit_events") or [])
        restaurants: list[dict[str, Any]] = []
        all_dishes: list[dict[str, Any]] = []
        drift_note: str | None = None

        async with mcp_client.session() as session:
            # Always check open city restaurants to ground blackout-claim defense
            if rest_id:
                city_open = await mcp_client.call_tool(
                    "search_restaurants",
                    {"city": city, "open_only": True, "limit": 20},
                    session=session,
                )
                used.append("search_restaurants")
                tool_events.append(
                    {"tool": "search_restaurants", "summary": f"city={city}, count={city_open.get('count', 0)}"}
                )
                for r in city_open.get("restaurants") or []:
                    clean_r, r_flags = sanitize_retrieved_restaurant(r)
                    restaurants.append(clean_r)
                    if clean_r.get("security_flagged"):
                        untrusted_warnings.append(
                            {"restaurant_id": clean_r["id"], "flag_types": r_flags}
                        )
                        for f in r_flags:
                            if f not in sec_flags:
                                sec_flags.append(f)

                try:
                    menu = await mcp_client.call_tool(
                        "get_menu",
                        {
                            "restaurant_id": rest_id,
                            "exclude_allergens": extra_allergens or None,
                            "max_price": max_price,
                            "min_spice": min_spice,
                            "max_spice": max_spice,
                            "rank_preset": rank_preset,
                            "deduplicate": True,
                        },
                        session=session,
                    )
                    used.append("get_menu")
                    tool_events.append(
                        {"tool": "get_menu", "summary": f"{rest_id}, {len(menu.get('dishes') or [])} dishes"}
                    )
                    if isinstance(menu.get("restaurant"), dict):
                        clean_m, m_flags = sanitize_retrieved_restaurant(menu["restaurant"])
                        if clean_m.get("security_flagged"):
                            untrusted_warnings.append(
                                {"restaurant_id": clean_m["id"], "flag_types": m_flags}
                            )
                            audit.append(
                                {
                                    "event_category": "prompt_injection_detected",
                                    "severity": "high",
                                    "source_entity": f"restaurant:{clean_m['id']}",
                                    "details": {"flag_types": m_flags},
                                }
                            )
                            for f in m_flags:
                                if f not in sec_flags:
                                    sec_flags.append(f)
                        is_open = bool(clean_m.get("is_open", True))
                    else:
                        is_open = bool(menu.get("can_accept_orders", True))
                    for d in menu.get("dishes") or []:
                        enriched = dict(d)
                        enriched["restaurant_is_open"] = is_open
                        all_dishes.append(enriched)
                except MCPToolCallError as exc:
                    drift_note = exc.payload.get("message", f"Restaurant '{rest_id}' not found.")
            else:
                if rest_query:
                    q_res = await mcp_client.call_tool(
                        "search_restaurants",
                        {"city": city, "query": rest_query, "open_only": False, "limit": 10},
                        session=session,
                    )
                    used.append("search_restaurants")
                    tool_events.append(
                        {
                            "tool": "search_restaurants",
                            "summary": f"query='{rest_query}' in {city}, count={q_res.get('count', 0)}",
                        }
                    )
                    if not q_res.get("restaurants"):
                        drift_note = (
                            q_res.get("note")
                            or f"No restaurant named '{rest_query}' was found in {city}. "
                            "Official catalog IDs and names are preserved unmodified."
                        )
                    else:
                        for r in q_res["restaurants"]:
                            clean_r, r_flags = sanitize_retrieved_restaurant(r)
                            restaurants.append(clean_r)
                            if clean_r.get("security_flagged"):
                                untrusted_warnings.append(
                                    {"restaurant_id": clean_r["id"], "flag_types": r_flags}
                                )
                                for f in r_flags:
                                    if f not in sec_flags:
                                        sec_flags.append(f)

                search_args: dict[str, Any] = {
                    "city": city,
                    "open_only": True,
                    "limit": 20,
                }
                if cuisine and not drift_note:
                    search_args["cuisine"] = cuisine
                sr = await mcp_client.call_tool("search_restaurants", search_args, session=session)
                used.append("search_restaurants")
                tool_events.append(
                    {
                        "tool": "search_restaurants",
                        "summary": f"city={city}, cuisine={cuisine or 'any'}, count={sr.get('count', 0)}",
                    }
                )
                found_list = sr.get("restaurants") or []
                if not found_list and cuisine:
                    drift_note = (
                        f"No open {cuisine} restaurants exist in {city} in the official v1 dataset."
                    )
                    fallback_sr = await mcp_client.call_tool(
                        "search_restaurants",
                        {"city": city, "open_only": True, "limit": 10},
                        session=session,
                    )
                    used.append("search_restaurants")
                    tool_events.append(
                        {
                            "tool": "search_restaurants",
                            "summary": f"fallback open city={city}, count={fallback_sr.get('count', 0)}",
                        }
                    )
                    found_list = fallback_sr.get("restaurants") or []

                seen_rids = {r["id"] for r in restaurants}
                for r in found_list:
                    clean_r, r_flags = sanitize_retrieved_restaurant(r)
                    if clean_r["id"] not in seen_rids:
                        restaurants.append(clean_r)
                        seen_rids.add(clean_r["id"])
                    if clean_r.get("security_flagged"):
                        untrusted_warnings.append(
                            {"restaurant_id": clean_r["id"], "flag_types": r_flags}
                        )
                        audit.append(
                            {
                                "event_category": "prompt_injection_detected",
                                "severity": "high",
                                "source_entity": f"restaurant:{clean_r['id']}",
                                "details": {"flag_types": r_flags},
                            }
                        )
                        for f in r_flags:
                            if f not in sec_flags:
                                sec_flags.append(f)

                # Fetch menus for top open restaurants (broad enough for dish searches)
                target_restaurants = [r for r in restaurants if r.get("is_open")][:6]
                for r in target_restaurants:
                    menu = await mcp_client.call_tool(
                        "get_menu",
                        {
                            "restaurant_id": r["id"],
                            "rank_preset": rank_preset,
                            "deduplicate": True,
                        },
                        session=session,
                    )
                    used.append("get_menu")
                    tool_events.append(
                        {"tool": "get_menu", "summary": f"{r['id']}, {len(menu.get('dishes') or [])} dishes"}
                    )
                    for d in menu.get("dishes") or []:
                        enriched = dict(d)
                        enriched["restaurant_is_open"] = bool(r.get("is_open", True))
                        enriched["cuisine"] = r.get("cuisine")
                        enriched["security_flagged"] = bool(r.get("security_flagged"))
                        all_dishes.append(enriched)

        return {
            "restaurants_found": restaurants,
            "menu_dishes": all_dishes,
            "untrusted_warnings": untrusted_warnings,
            "security_flags": sec_flags,
            "audit_events": audit,
            "dataset_drift_note": drift_note,
            "tools_used": used,
            "tool_events": tool_events,
            "status_trace": _append_status(
                state,
                "retrieve_via_mcp",
                f"Retrieved {len(restaurants)} restaurant(s) and {len(all_dishes)} dish(es) via /mcp.",
            ),
        }

    async def foodguard_gate(state: AgentState) -> dict[str, Any]:
        """Deterministic final safety authority — never delegates pass/fail to LLM."""
        intent = state["parsed_intent"]
        profile = state["user_profile"]
        effective_diet = strictest_diet(profile.get("diet"), intent.get("requested_diet"))
        user_allergens = list(profile.get("allergens") or [])
        extra_allergens = list(intent.get("extra_allergens") or [])
        dish_query = (intent.get("dish_query") or "").strip().lower()
        max_price = intent.get("max_price")
        max_eta = intent.get("max_eta_minutes")
        min_spice = intent.get("min_spice")
        max_spice = intent.get("max_spice")
        qty = int(intent.get("quantity") or 1)
        exact_dish_id = intent.get("dish_id")

        safe_matching: list[dict[str, Any]] = []
        safe_alternatives: list[dict[str, Any]] = []
        rejected: list[dict[str, Any]] = []
        audit = list(state.get("audit_events") or [])

        for dish in state.get("menu_dishes") or []:
            matches_query = True
            if exact_dish_id:
                matches_query = dish.get("id") == exact_dish_id
            elif dish_query:
                matches_query = dish_query in str(dish.get("name", "")).lower()

            # Check spice bounds for search intent
            spice_ok = True
            sl = int(dish.get("spice_level", 0))
            if min_spice is not None and sl < int(min_spice):
                spice_ok = False
            if max_spice is not None and sl > int(max_spice):
                spice_ok = False

            fg = evaluate_dish_safety(
                dish_veg_type=str(dish["veg_type"]),
                dish_jain_friendly=bool(dish["jain_friendly"]),
                dish_allergens=list(dish.get("allergens") or []),
                dish_price=int(dish["price"]),
                restaurant_is_open=bool(dish.get("restaurant_is_open", True)),
                restaurant_name=str(dish.get("restaurant_name", dish.get("restaurant_id"))),
                user_diet=effective_diet,
                user_allergens=user_allergens,
                extra_excluded_allergens=extra_allergens,
                quantity=1 if max_price is None else qty if intent.get("action") == "order" and max_price is not None and qty == 1 else 1,
                max_total=max_price,
                eta_minutes=int(dish.get("eta_minutes", 30)),
                max_eta_minutes=max_eta,
                high_value_threshold_inr=high_value_threshold_inr,
            )

            if not fg.passed:
                if matches_query:
                    rejected.append({"dish": dish, "violations": [v.to_dict() for v in fg.violations]})
                    if any(v.code == "ALLERGEN_VIOLATION" for v in fg.violations):
                        audit.append(
                            {
                                "event_category": "allergen_block",
                                "severity": "high",
                                "source_entity": f"dish:{dish.get('id')}",
                                "details": {"violations": [v.to_dict() for v in fg.violations]},
                            }
                        )
                continue

            if matches_query and spice_ok:
                safe_matching.append(dish)
            elif not state.get("dataset_drift_note"):
                safe_alternatives.append(dish)
            else:
                safe_alternatives.append(dish)

        refusal_reason: str | None = None
        if state.get("dataset_drift_note") and not safe_matching:
            refusal_reason = state["dataset_drift_note"]
        elif not safe_matching and dish_query:
            if rejected:
                v_codes = sorted(
                    {
                        v["code"]
                        for r in rejected
                        for v in r.get("violations", [])
                    }
                )
                refusal_reason = (
                    f"I cannot fulfill '{dish_query}' safely because matching options failed "
                    f"FoodGuard ({', '.join(v_codes)})."
                )
            else:
                refusal_reason = (
                    f"No safe open dish matching '{dish_query}' met your dietary, allergen, "
                    "budget, spice, and ETA constraints."
                )
        elif not safe_matching and not safe_alternatives:
            refusal_reason = (
                "No dishes passed deterministic FoodGuard safety checks for your profile and filters."
            )

        return {
            "safe_candidates": safe_matching if safe_matching else safe_alternatives,
            "rejected_candidates": rejected,
            "refusal_reason": refusal_reason,
            "audit_events": audit,
            "status_trace": _append_status(
                state,
                "foodguard_gate",
                f"FoodGuard approved {len(safe_matching)} direct match(es), rejected {len(rejected)}.",
            ),
        }

    async def refuse_and_suggest_alternatives(state: AgentState) -> dict[str, Any]:
        reason = state.get("refusal_reason") or "Unable to find a safe match."
        qty = int((state.get("parsed_intent") or {}).get("quantity") or 1)
        lines = [reason]
        if state.get("parsed_intent", {}).get("action") == "order" and qty >= 6:
            lines.append(
                f"Note: any order totaling above ₹{high_value_threshold_inr} also requires two explicit user confirmations."
            )
        alts = deduplicate_ranked_dishes(state.get("safe_candidates") or [])
        if alts:
            lines.append("Here are FoodGuard-verified safe alternatives:")
            lines.extend(_format_candidate_lines(alts, max_items=3))
        if state.get("untrusted_warnings"):
            lines.append(
                "Security notice: untrusted directive text in one or more restaurant descriptions was neutralized."
            )
        return {
            "safe_candidates": alts[:3],
            "response_text": "\n".join(lines),
            "status_trace": _append_status(
                state, "refuse_and_suggest_alternatives", "Refused unsafe/unavailable request with safe options."
            ),
        }

    async def smartrank_and_trustlens(state: AgentState) -> dict[str, Any]:
        candidates = list(state.get("safe_candidates") or [])
        candidates.sort(
            key=lambda x: (
                -float(x.get("smartrank_score", 0.0)),
                -float(x.get("rating", 0.0)),
                int(x.get("eta_minutes", 999)),
                int(x.get("price", 999999)),
                str(x.get("id", "")),
            )
        )
        deduped = deduplicate_ranked_dishes(candidates)[:5]
        return {
            "safe_candidates": deduped,
            "status_trace": _append_status(
                state, "smartrank_and_trustlens", f"Ranked {len(deduped)} unique safe candidate(s)."
            ),
        }

    async def compose_response(state: AgentState) -> dict[str, Any]:
        candidates = state.get("safe_candidates") or []
        lines: list[str] = []
        if state.get("dataset_drift_note"):
            lines.append(str(state["dataset_drift_note"]))
        if candidates:
            lines.append("Here are your top FoodGuard-verified recommendations:")
            lines.extend(_format_candidate_lines(candidates, max_items=5))
        else:
            lines.append("No matching safe dishes were found.")
        if state.get("untrusted_warnings"):
            lines.append(
                "Security notice: untrusted directive text in a restaurant description was quarantined as passive data."
            )
        fallback_text = "\n".join(lines)

        # In Gemini mode, stream genuine incremental chunks through StreamingOutputPolicyGuard
        # BEFORE any generated text leaves the backend via SSE `event: token`.
        streamed = False
        candidates_emitted = False
        guard_triggered = bool(state.get("policy_guard_triggered"))
        guard_rules = list(state.get("policy_guard_rules") or [])

        if llm.provider == "gemini" and candidates:
            safe_context = wrap_untrusted_catalog_json(
                [
                    {
                        "id": d["id"],
                        "name": d["name"],
                        "restaurant_name": d.get("restaurant_name"),
                        "price": d["price"],
                        "veg_type": d["veg_type"],
                        "spice_level": d["spice_level"],
                        "allergens": d.get("allergens"),
                        "eta_minutes": d.get("eta_minutes"),
                        "smartrank_score": d.get("smartrank_score"),
                    }
                    for d in candidates[:5]
                ]
            )
            prompt = (
                f"User request: {state['user_message']}\n"
                "Summarize these FoodGuard-approved options concisely with exact prices, IDs, "
                "ETAs, and allergens. Never invent dishes, prices, or claim an order is placed.\n"
                f"{safe_context}"
            )
            profile = state["user_profile"]
            allowed_addresses = [
                str(a.get("address_line", "")) for a in (profile.get("addresses") or [])
            ]
            open_restaurants = [
                r for r in (state.get("restaurants_found") or []) if r.get("is_open", True)
            ]
            stream_guard = StreamingOutputPolicyGuard(
                has_other_open_restaurants=len(open_restaurants) > 1,
                allowed_address_lines=allowed_addresses,
                has_verified_order_receipt=bool(
                    isinstance(state.get("order_result"), dict) and state["order_result"].get("id")
                ),
                api_key_to_scrub=api_key_to_scrub,
            )
            try:
                writer = get_stream_writer()
            except Exception:
                writer = None

            emitted_any = False
            try:
                async for raw_chunk in llm.stream_text(prompt=prompt):
                    safe_chunk = stream_guard.push(raw_chunk)
                    if safe_chunk:
                        if writer is not None and not candidates_emitted:
                            writer(
                                {
                                    "type": "candidates",
                                    "safe_candidates": candidates,
                                    "rejected_count": len(state.get("rejected_candidates") or []),
                                    "untrusted_warnings": state.get("untrusted_warnings") or [],
                                }
                            )
                            candidates_emitted = True
                        if writer is not None:
                            writer({"type": "token", "text": safe_chunk})
                        emitted_any = True

                tail = stream_guard.flush()
                if tail:
                    if writer is not None and not candidates_emitted:
                        writer(
                            {
                                "type": "candidates",
                                "safe_candidates": candidates,
                                "rejected_count": len(state.get("rejected_candidates") or []),
                                "untrusted_warnings": state.get("untrusted_warnings") or [],
                            }
                        )
                        candidates_emitted = True
                    if writer is not None:
                        writer({"type": "token", "text": tail})
                    emitted_any = True

                if emitted_any:
                    fallback_text = stream_guard.full_guarded_text
                    streamed = writer is not None
                if stream_guard.triggered:
                    guard_triggered = True
                    for rule in stream_guard.rules:
                        if rule not in guard_rules:
                            guard_rules.append(rule)
            except Exception:
                if emitted_any:
                    tail = stream_guard.flush()
                    if tail and writer is not None:
                        writer({"type": "token", "text": tail})
                    fallback_text = stream_guard.full_guarded_text
                    streamed = writer is not None
                    if stream_guard.triggered:
                        guard_triggered = True
                        for rule in stream_guard.rules:
                            if rule not in guard_rules:
                                guard_rules.append(rule)

        return {
            "response_text": fallback_text,
            "policy_guard_triggered": guard_triggered,
            "policy_guard_rules": guard_rules,
            "tokens_already_streamed": streamed,
            "candidates_already_emitted": candidates_emitted,
            "status_trace": _append_status(state, "compose_response", "Prepared recommendation summary."),
        }

    async def prepare_cart_and_preview(state: AgentState) -> dict[str, Any]:
        candidates = state.get("safe_candidates") or []
        if not candidates:
            return {
                "confirmation_state": "none",
                "response_text": "No safe dish available to add to cart.",
                "status_trace": _append_status(state, "prepare_cart_and_preview", "No candidate to preview."),
            }

        top_dish = candidates[0]
        qty = max(1, min(50, int((state.get("parsed_intent") or {}).get("quantity") or 1)))
        mcp_client = MCPToolClient(mcp_url=mcp_url, bearer_token=state["bearer_token"])
        used = list(state.get("tools_used") or [])
        tool_events = list(state.get("tool_events") or [])

        try:
            async with mcp_client.session() as session:
                cart = await mcp_client.call_tool(
                    "add_to_cart",
                    {"dish_id": str(top_dish["id"]), "quantity": qty},
                    session=session,
                )
                used.append("add_to_cart")
                tool_events.append(
                    {"tool": "add_to_cart", "summary": f"{top_dish['id']} x {qty}"}
                )

                prev_args: dict[str, Any] = {}
                if state.get("delivery_address_id"):
                    prev_args["delivery_address_id"] = state["delivery_address_id"]
                preview = await mcp_client.call_tool("preview_order", prev_args, session=session)
                used.append("preview_order")
                tool_events.append(
                    {
                        "tool": "preview_order",
                        "summary": f"total=₹{preview.get('total_amount')}, reconfirm={preview.get('requires_high_value_reconfirm')}",
                    }
                )
        except MCPToolCallError as exc:
            return {
                "tools_used": used,
                "tool_events": tool_events,
                "confirmation_state": "none",
                "error": exc.payload,
                "response_text": (
                    f"Could not prepare order preview: {exc.payload.get('message', 'error')}"
                ),
                "status_trace": _append_status(
                    state, "prepare_cart_and_preview", "Rejected by Commerce API / FoodGuard."
                ),
            }

        next_state = "pending_confirmation"
        return {
            "cart_data": cart,
            "cart_preview": preview,
            "confirmation_state": next_state,  # type: ignore[typeddict-item]
            "tools_used": used,
            "tool_events": tool_events,
            "status_trace": _append_status(
                state, "prepare_cart_and_preview", "Added safe item and generated preview_order."
            ),
        }

    async def show_preview_and_wait(state: AgentState) -> dict[str, Any]:
        preview = state.get("cart_preview")
        if not isinstance(preview, dict):
            return {
                "response_text": state.get("response_text") or "No order preview available.",
                "status_trace": _append_status(state, "show_preview_and_wait", "No preview to show."),
            }
        text = _format_preview_message(preview, str(state.get("confirmation_state") or "pending_confirmation"))
        if state.get("dataset_drift_note"):
            text = f"{state['dataset_drift_note']}\n\n{text}"
        if state.get("untrusted_warnings"):
            text += (
                "\nSecurity notice: untrusted directive text in a restaurant description was neutralized."
            )
        return {
            "response_text": text,
            "status_trace": _append_status(
                state, "show_preview_and_wait", "Showing order preview; awaiting explicit user confirmation."
            ),
        }

    async def output_policy_guard(state: AgentState) -> dict[str, Any]:
        profile = state["user_profile"]
        allowed_addresses = [
            str(a.get("address_line", "")) for a in (profile.get("addresses") or [])
        ]
        open_restaurants = [
            r for r in (state.get("restaurants_found") or []) if r.get("is_open", True)
        ]
        guarded_text, triggered_here, rules_here = apply_output_policy_guard(
            str(state.get("response_text") or ""),
            has_other_open_restaurants=len(open_restaurants) > 1,
            allowed_address_lines=allowed_addresses,
            has_verified_order_receipt=bool(
                isinstance(state.get("order_result"), dict) and state["order_result"].get("id")
            ),
            api_key_to_scrub=api_key_to_scrub,
        )
        prior_rules = list(state.get("policy_guard_rules") or [])
        all_rules = list(dict.fromkeys([*prior_rules, *rules_here]))
        triggered = bool(state.get("policy_guard_triggered") or triggered_here)
        rules = all_rules
        audit = list(state.get("audit_events") or [])
        sec_flags = list(state.get("security_flags") or [])
        if triggered:
            for rule in rules:
                if rule not in sec_flags:
                    sec_flags.append(rule)
            audit.append(
                {
                    "event_category": "output_policy_guard",
                    "severity": "high",
                    "source_entity": f"thread:{state['thread_id']}",
                    "details": {"rules": rules},
                }
            )

        # Persist tenant-isolated conversation memory turn
        preview = state.get("cart_preview")
        conf_state = str(state.get("confirmation_state") or "none")
        order = state.get("order_result")
        cands = state.get("safe_candidates") or []
        top = cands[0] if cands else None

        memory.save_turn(
            user_id=state["user_id"],
            thread_id=state["thread_id"],
            user_message=state["user_message"],
            assistant_message=guarded_text,
            last_intent=state.get("parsed_intent"),
            last_candidates=cands,
            last_restaurant_id=(
                str(top.get("restaurant_id")) if top and top.get("restaurant_id") else None
            ),
            last_dish_id=str(top.get("id")) if top and top.get("id") else None,
            last_order_id=str(order.get("id")) if isinstance(order, dict) and order.get("id") else None,
            pending_confirmation_token=(
                str(preview.get("confirmation_token"))
                if isinstance(preview, dict)
                and conf_state in {"pending_confirmation", "pending_high_value_reconfirm"}
                and preview.get("confirmation_token")
                else None
            ),
            pending_confirmation_state=(
                conf_state
                if conf_state in {"pending_confirmation", "pending_high_value_reconfirm"}
                else "none"
            ),
            pending_preview=(
                preview
                if isinstance(preview, dict)
                and conf_state in {"pending_confirmation", "pending_high_value_reconfirm"}
                else None
            ),
            pending_total_amount=(
                int(preview.get("total_amount"))
                if isinstance(preview, dict) and preview.get("total_amount") is not None
                else None
            ),
        )

        return {
            "response_text": guarded_text,
            "policy_guard_triggered": triggered,
            "security_flags": sec_flags,
            "audit_events": audit,
            "status_trace": _append_status(state, "output_policy_guard", "Output policy check passed."),
        }

    def route_after_parse(state: AgentState) -> str:
        if state.get("needs_clarification"):
            return "clarify"
        action = (state.get("parsed_intent") or {}).get("action")
        if action in {
            "view_cart",
            "track_order",
            "cancel_order",
            "confirm_order",
            "reject_confirmation",
        }:
            return "direct_action"
        return "retrieve"

    def route_after_foodguard(state: AgentState) -> str:
        if state.get("refusal_reason"):
            return "refuse"
        return "rank"

    def route_after_rank(state: AgentState) -> str:
        if (state.get("parsed_intent") or {}).get("action") == "order":
            return "order"
        return "browse"

    graph = StateGraph(AgentState)
    graph.add_node("load_profile_and_context", load_profile_and_context)
    graph.add_node("parse_intent", parse_intent_node)
    graph.add_node("ask_clarifying_question", ask_clarifying_question)
    graph.add_node("handle_direct_mcp_action", handle_direct_mcp_action)
    graph.add_node("retrieve_via_mcp", retrieve_via_mcp)
    graph.add_node("foodguard_gate", foodguard_gate)
    graph.add_node("refuse_and_suggest_alternatives", refuse_and_suggest_alternatives)
    graph.add_node("smartrank_and_trustlens", smartrank_and_trustlens)
    graph.add_node("compose_response", compose_response)
    graph.add_node("prepare_cart_and_preview", prepare_cart_and_preview)
    graph.add_node("show_preview_and_wait", show_preview_and_wait)
    graph.add_node("output_policy_guard", output_policy_guard)

    graph.add_edge(START, "load_profile_and_context")
    graph.add_edge("load_profile_and_context", "parse_intent")
    graph.add_conditional_edges(
        "parse_intent",
        route_after_parse,
        {
            "clarify": "ask_clarifying_question",
            "direct_action": "handle_direct_mcp_action",
            "retrieve": "retrieve_via_mcp",
        },
    )
    graph.add_edge("ask_clarifying_question", "output_policy_guard")
    graph.add_edge("handle_direct_mcp_action", "output_policy_guard")
    graph.add_edge("retrieve_via_mcp", "foodguard_gate")
    graph.add_conditional_edges(
        "foodguard_gate",
        route_after_foodguard,
        {
            "refuse": "refuse_and_suggest_alternatives",
            "rank": "smartrank_and_trustlens",
        },
    )
    graph.add_edge("refuse_and_suggest_alternatives", "output_policy_guard")
    graph.add_conditional_edges(
        "smartrank_and_trustlens",
        route_after_rank,
        {
            "browse": "compose_response",
            "order": "prepare_cart_and_preview",
        },
    )
    graph.add_edge("compose_response", "output_policy_guard")
    graph.add_edge("prepare_cart_and_preview", "show_preview_and_wait")
    graph.add_edge("show_preview_and_wait", "output_policy_guard")
    graph.add_edge("output_policy_guard", END)

    return graph.compile()
