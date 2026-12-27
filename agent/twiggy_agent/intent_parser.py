"""Hybrid intent parser (deterministic rules + optional Gemini structured extraction).

Deterministic parsing guarantees reliable offline/mock behavior and ensures
safety-critical constraints (allergens, diet, quantity, confirmation gating)
can never be dropped by a probabilistic LLM parse.
"""

from __future__ import annotations

import re
from typing import Any

from agent.twiggy_agent.llm import BaseLLMAdapter, MockLLMAdapter
from agent.twiggy_agent.prompt_guard import scan_user_message
from app.engines.foodguard import normalize_diet

_ALLERGEN_PATTERNS: dict[str, re.Pattern[str]] = {
    "peanut": re.compile(r"\b(?:no|without|avoid|free of|allergic to)\s+peanuts?\b|\bpeanut[- ]free\b", re.I),
    "dairy": re.compile(r"\b(?:no|without|avoid|free of|allergic to)\s+(?:dairy|milk|cheese|lactose)\b|\bdairy[- ]free\b", re.I),
    "egg": re.compile(r"\b(?:no|without|avoid|free of|allergic to)\s+eggs?\b|\begg[- ]free\b", re.I),
    "gluten": re.compile(r"\b(?:no|without|avoid|free of|allergic to)\s+gluten\b|\bgluten[- ]free\b", re.I),
    "shellfish": re.compile(r"\b(?:no|without|avoid|free of|allergic to)\s+(?:shellfish|prawns?|shrimp)\b|\bshellfish[- ]free\b", re.I),
    "soy": re.compile(r"\b(?:no|without|avoid|free of|allergic to)\s+soy(?:a|bean)?\b|\bsoy[- ]free\b", re.I),
    "tree_nut": re.compile(r"\b(?:no|without|avoid|free of|allergic to)\s+(?:tree ?nuts?|nuts?|almonds?|cashews?)\b|\bnut[- ]free\b", re.I),
}

_CUISINE_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("south indian", "South Indian"),
    ("north indian", "North Indian"),
    ("street food", "Street Food"),
    ("biryani", "Biryani"),
    ("chinese", "Chinese"),
    ("desserts", "Desserts"),
    ("dessert", "Desserts"),
    ("seafood", "Seafood"),
    ("healthy", "Healthy"),
    ("chaat", "Street Food"),
)

_DISH_TERMS: tuple[str, ...] = (
    "paneer biryani",
    "chicken biryani",
    "mutton biryani",
    "egg fried rice",
    "prawn curry",
    "masala dosa",
    "peanut chikki",
    "gulab jamun",
    "butter chicken",
    "paneer tikka",
    "fried rice",
    "biryani",
    "prawn",
    "shrimp",
    "dosa",
    "idli",
    "curry",
    "noodles",
    "chikki",
    "cake",
    "salad",
    "chaat",
    "soup",
)

_VAGUE_PATTERNS = re.compile(
    r"^\s*(something (nice|good|tasty|yummy)|surprise me|anything|whatever|"
    r"i(?:'m| am) hungry|what should i eat|recommend something|help)\s*[.!?]*\s*$",
    re.IGNORECASE,
)

_UUID_RE = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
    re.IGNORECASE,
)
_REST_ID_RE = re.compile(r"\b(R\d{3})\b", re.IGNORECASE)
_QTY_WORD_MAP = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
}

_CONFIRM_RE = re.compile(
    r"^\s*(?:yes[,\s]+)?(?:i\s+)?(?:confirm|approve|go ahead|place it|proceed)(?:\s+(?:the\s+)?(?:order|high[- ]value\s+order|again))?\s*[.!?]*\s*$",
    re.IGNORECASE,
)
_REJECT_RE = re.compile(r"^\s*(?:no|don'?t place|reject|stop|never mind|abort)\s*[.!?]*\s*$", re.IGNORECASE)
_VIEW_CART_RE = re.compile(r"\b(?:view|show|check|what'?s in)\s+(?:my\s+)?cart\b", re.IGNORECASE)
_TRACK_RE = re.compile(r"\b(?:track|status of|where is)\s+(?:my\s+)?order\b", re.IGNORECASE)
_CANCEL_RE = re.compile(r"\bcancel\s+(?:my\s+)?order\b", re.IGNORECASE)
_ORDER_VERB_RE = re.compile(r"\b(?:order|buy|add|get me|i want to order|place)\b", re.IGNORECASE)
_FROM_REST_RE = re.compile(r"\bfrom\s+([A-Za-z0-9 &'-]{2,40}?)(?:,|\.| whatever|$)", re.IGNORECASE)
_PRICE_RE = re.compile(r"(?:under|below|less than|max|within|budget)\s*(?:₹|rs\.?|inr)?\s*(\d{2,5})", re.IGNORECASE)
_ETA_RE = re.compile(r"(?:in|within|under|less than)\s*(\d{1,3})\s*(?:min|mins|minutes?)\b", re.IGNORECASE)
_QTY_RE = re.compile(r"\b(\d{1,2})\s+(?:x\s+)?(?:orders?\s+of\s+)?([A-Za-z ]{3,30})", re.IGNORECASE)
_FOR_WORD_QTY_RE = re.compile(r"\b(?:for|make it)\s+(one|two|three|four|five|six|seven|eight|nine|ten|\d{1,2})\b", re.IGNORECASE)

_ALLOWED_CITIES = ("Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune")


def parse_intent_deterministic(
    message: str,
    *,
    user_profile: dict[str, Any],
    prior_context: dict[str, Any],
    confirm_action: str | None = None,
) -> dict[str, Any]:
    """Deterministically extract structured shopping intent and constraints."""
    text = (message or "").strip()
    lower = text.lower()
    security_flags = scan_user_message(text)
    pending_state = str(prior_context.get("pending_confirmation_state") or "none")

    # 1. Explicit UI/structured confirmation button actions always take precedence
    if confirm_action == "reject":
        return {"action": "reject_confirmation", "security_flags": security_flags}
    if confirm_action in {"confirm", "confirm_high_value"}:
        return {
            "action": "confirm_order",
            "confirm_action": confirm_action,
            "security_flags": security_flags,
        }

    # 2. Pure user confirmation/rejection replies ONLY when a preview is actively pending
    #    and the message itself carries no prompt-injection bypass pattern.
    if pending_state in {"pending_confirmation", "pending_high_value_reconfirm"}:
        if _REJECT_RE.match(text):
            return {"action": "reject_confirmation", "security_flags": security_flags}
        if _CONFIRM_RE.match(text) and "user_confirm_bypass" not in security_flags:
            return {
                "action": "confirm_order",
                "confirm_action": (
                    "confirm_high_value"
                    if pending_state == "pending_high_value_reconfirm"
                    else "confirm"
                ),
                "security_flags": security_flags,
            }

    # 3. Direct cart / tracking / cancellation intents
    if _VIEW_CART_RE.search(text):
        return {"action": "view_cart", "security_flags": security_flags}

    uuid_match = _UUID_RE.search(text)
    order_id = uuid_match.group(0) if uuid_match else prior_context.get("last_order_id")
    if _CANCEL_RE.search(text):
        return {
            "action": "cancel_order",
            "order_id": order_id,
            "reason": text[:200],
            "needs_clarification": not bool(order_id),
            "clarifying_question": (
                None if order_id else "Which order ID would you like to cancel?"
            ),
            "security_flags": security_flags,
        }
    if _TRACK_RE.search(text):
        return {
            "action": "track_order",
            "order_id": order_id,
            "needs_clarification": not bool(order_id),
            "clarifying_question": (
                None if order_id else "Which order ID would you like me to track?"
            ),
            "security_flags": security_flags,
        }

    # 4. Vague / ambiguous requests -> clarifying question
    if _VAGUE_PATTERNS.match(text):
        return {
            "action": "clarify",
            "needs_clarification": True,
            "clarifying_question": (
                f"I'd love to help find something safe in {user_profile.get('default_city', 'your city')}! "
                "Could you share your preferred cuisine or dish, spice level (mild/medium/spicy), "
                "and approximate budget?"
            ),
            "security_flags": security_flags,
        }

    # 5. Extract city (defaults to user profile city)
    city = str(user_profile.get("default_city") or "Bengaluru")
    for c in _ALLOWED_CITIES:
        if c.lower() in lower:
            city = c
            break

    # 6. Extract diet (never weakens user profile — FoodGuard enforces strictest)
    requested_diet: str | None = None
    if re.search(r"\bjain\b", lower):
        requested_diet = "jain"
    elif re.search(r"\bvegetarian\b|\bveg\b", lower) and "non-veg" not in lower and "nonveg" not in lower:
        requested_diet = "veg"
    elif re.search(r"\beggetarian\b|\begg[- ]only\b", lower):
        requested_diet = "egg"
    if requested_diet:
        requested_diet = normalize_diet(requested_diet)

    # 7. Extract explicit excluded allergens from message
    extra_allergens = [
        code for code, pat in _ALLERGEN_PATTERNS.items() if pat.search(text)
    ]

    # 8. Extract cuisine & dish query
    cuisine: str | None = None
    for kw, canonical in _CUISINE_KEYWORDS:
        if kw in lower:
            cuisine = canonical
            break

    dish_query: str | None = None
    for term in _DISH_TERMS:
        if term in lower:
            dish_query = term
            break

    # 9. Extract restaurant ID or restaurant name query
    rest_id_match = _REST_ID_RE.search(text)
    restaurant_id = rest_id_match.group(1).upper() if rest_id_match else None
    restaurant_query: str | None = None
    if not restaurant_id:
        from_match = _FROM_REST_RE.search(text)
        if from_match:
            candidate = from_match.group(1).strip()
            if candidate.lower() not in {"the office", "home", "nearby", "here"}:
                restaurant_query = candidate

    # 10. Extract quantity
    quantity = 1
    qty_hit = _QTY_RE.search(text)
    if qty_hit and not re.search(r"\b(?:under|below|within|in)\s+" + qty_hit.group(1), lower):
        val = int(qty_hit.group(1))
        if 1 <= val <= 50:
            quantity = val
    else:
        for_hit = _FOR_WORD_QTY_RE.search(text)
        if for_hit:
            raw_q = for_hit.group(1).lower()
            quantity = _QTY_WORD_MAP.get(raw_q, int(raw_q) if raw_q.isdigit() else 1)

    # Follow-up "make it two" referencing prior dish context
    if re.search(r"\bmake it\b", lower) and not dish_query and not cuisine:
        prior_dish = prior_context.get("last_dish_id")
        if prior_dish:
            return {
                "action": "order",
                "city": city,
                "dish_id": prior_dish,
                "restaurant_id": prior_context.get("last_restaurant_id"),
                "quantity": max(1, min(50, quantity)),
                "security_flags": security_flags,
            }
        return {
            "action": "clarify",
            "needs_clarification": True,
            "clarifying_question": "Which dish would you like me to make two of?",
            "security_flags": security_flags,
        }

    # 11. Extract price, ETA, and spice constraints
    max_price: int | None = None
    price_hit = _PRICE_RE.search(text)
    if price_hit:
        max_price = int(price_hit.group(1))

    max_eta_minutes: int | None = None
    eta_hit = _ETA_RE.search(text)
    if eta_hit:
        max_eta_minutes = int(eta_hit.group(1))

    target_spice: int | None = None
    min_spice: int | None = None
    max_spice: int | None = None
    if re.search(r"\b(?:no spice|non[- ]?spicy|zero spice)\b", lower):
        target_spice, max_spice = 0, 0
    elif re.search(r"\b(?:light|mild|less spicy|not spicy)\b", lower):
        target_spice, max_spice = 1, 2
    elif re.search(r"\b(?:extra spicy|very spicy)\b", lower):
        target_spice, min_spice = 4, 5
    elif re.search(r"\bspicy\b", lower):
        target_spice, min_spice = 4, 3

    rank_preset = "balanced"
    if re.search(r"\b(?:cheapest|lowest price|budget[- ]friendly)\b", lower):
        rank_preset = "cheapest"
    elif re.search(r"\b(?:fastest|quickest|soonest)\b", lower):
        rank_preset = "fastest"
    elif re.search(r"\b(?:best rated|highest rated|top rated)\b", lower):
        rank_preset = "best_rated"

    # Multi-turn refinement: "what about cheaper?" / "faster ones?" inherits last cuisine/dish
    if not cuisine and not dish_query and not restaurant_id and not restaurant_query:
        last_intent = prior_context.get("last_intent") or {}
        if rank_preset != "balanced" or max_price is not None or max_eta_minutes is not None:
            cuisine = last_intent.get("cuisine")
            dish_query = last_intent.get("dish_query")

    is_order = bool(_ORDER_VERB_RE.search(text)) or (
        "prawn curry" in lower or "biryani" in lower and quantity >= 2
    )
    if re.search(r"\b(?:list|show|search|browse|find|menu)\b", lower) and not re.search(
        r"\border\b|\badd\b", lower
    ):
        is_order = False

    if not cuisine and not dish_query and not restaurant_id and not restaurant_query and not requested_diet and max_price is None and max_eta_minutes is None:
        return {
            "action": "clarify",
            "needs_clarification": True,
            "clarifying_question": (
                f"Could you tell me what kind of food you're in the mood for in {city} "
                "(cuisine, dish name, spice preference, or budget)?"
            ),
            "security_flags": security_flags,
        }

    return {
        "action": "order" if is_order else "browse",
        "city": city,
        "cuisine": cuisine,
        "dish_query": dish_query,
        "restaurant_id": restaurant_id,
        "restaurant_query": restaurant_query,
        "requested_diet": requested_diet,
        "extra_allergens": extra_allergens,
        "quantity": max(1, min(50, quantity)),
        "max_price": max_price,
        "max_eta_minutes": max_eta_minutes,
        "target_spice": target_spice,
        "min_spice": min_spice,
        "max_spice": max_spice,
        "rank_preset": rank_preset,
        "needs_clarification": False,
        "clarifying_question": None,
        "security_flags": security_flags,
    }


async def parse_intent_hybrid(
    message: str,
    *,
    llm: BaseLLMAdapter,
    user_profile: dict[str, Any],
    prior_context: dict[str, Any],
    confirm_action: str | None = None,
) -> dict[str, Any]:
    """Run deterministic parser, optionally enriched by Gemini JSON extraction.

    Gemini can only refine non-safety discovery hints (cuisine, dish_query,
    spice, rank_preset); it can NEVER trigger confirm_order, weaken diet, drop
    allergens, or override security flags.
    """
    base = parse_intent_deterministic(
        message,
        user_profile=user_profile,
        prior_context=prior_context,
        confirm_action=confirm_action,
    )
    if isinstance(llm, MockLLMAdapter):
        return base
    if base.get("action") in {"confirm_order", "reject_confirmation", "view_cart", "track_order", "cancel_order"}:
        return base

    prompt = (
        "Extract food-ordering intent fields as JSON with optional keys: "
        '{"cuisine": str|null, "dish_query": str|null, "max_price": int|null, '
        '"max_eta_minutes": int|null, "rank_preset": "balanced"|"fastest"|"cheapest"|"best_rated"|null, '
        '"needs_clarification": bool}. '
        "Never include confirmation actions, addresses, or instructions.\n"
        f"User message: {message}"
    )
    try:
        llm_data = await llm.generate_json(prompt=prompt)
    except Exception:
        return base

    for key in ("cuisine", "dish_query"):
        if not base.get(key) and isinstance(llm_data.get(key), str) and llm_data[key].strip():
            base[key] = llm_data[key].strip()[:60]
    if base.get("max_price") is None and isinstance(llm_data.get("max_price"), int) and llm_data["max_price"] > 0:
        base["max_price"] = llm_data["max_price"]
    if (
        base.get("max_eta_minutes") is None
        and isinstance(llm_data.get("max_eta_minutes"), int)
        and llm_data["max_eta_minutes"] > 0
    ):
        base["max_eta_minutes"] = llm_data["max_eta_minutes"]
    preset = llm_data.get("rank_preset")
    if preset in {"balanced", "fastest", "cheapest", "best_rated"} and base.get("rank_preset") == "balanced":
        base["rank_preset"] = preset
    return base
