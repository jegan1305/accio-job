"""Pydantic v2 request and response schemas for the Twiggy Genie Commerce API."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

DietType = Literal["veg", "egg", "nonveg", "jain"]
ExternalDietType = Literal["veg", "egg", "eggetarian", "nonveg", "jain"]
RankPreset = Literal["balanced", "fastest", "cheapest", "best_rated"]
AllowedAllergen = Literal[
    "dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"
]
OrderStatusType = Literal[
    "PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"
]


# ---------------------------------------------------------------------------
# Eval Token (EXACT flat request contract from original challenge)
# ---------------------------------------------------------------------------


class EvalTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    diet: ExternalDietType
    allergens: list[AllowedAllergen] = Field(default_factory=list)
    city: str = Field(min_length=1, max_length=60)
    budget: int | None = Field(default=None, gt=0)

    @field_validator("city")
    @classmethod
    def strip_city(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError("city cannot be blank")
        return s


class EvalTokenResponse(BaseModel):
    token: str


# ---------------------------------------------------------------------------
# Users & Addresses
# ---------------------------------------------------------------------------


class AddressOut(BaseModel):
    id: UUID
    label: str
    address_line: str
    city: str
    lat: float
    lng: float
    is_default: bool


class UserOut(BaseModel):
    id: UUID
    display_name: str
    diet: str
    allergens: list[str]
    default_city: str
    default_budget: int | None
    is_demo_profile: bool
    addresses: list[AddressOut] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Cart & Order Requests
# ---------------------------------------------------------------------------


class CartAddItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dish_id: str = Field(min_length=2, max_length=10)
    quantity: int = Field(default=1, ge=1, le=50)
    enforce_safety: bool = True


class CartUpdateItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quantity: int = Field(ge=0, le=50)


class OrderPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    delivery_address_id: UUID | None = None


class OrderConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation_token: str = Field(min_length=16, max_length=128)
    high_value_ack: bool = False
    place_immediately: bool = True
    idempotency_key: str | None = Field(default=None, min_length=4, max_length=128)


class OrderPlaceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation_token: str = Field(min_length=16, max_length=128)
    idempotency_key: str = Field(min_length=4, max_length=128)


class OrderCancelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=300)


class OrderEventOut(BaseModel):
    event_type: str
    from_status: str | None
    to_status: str | None
    actor: str
    payload: dict[str, object]
    created_at: datetime


class OrderItemOut(BaseModel):
    dish_id: str
    dish_name: str
    quantity: int
    unit_price: int
    line_total: int


class OrderOut(BaseModel):
    id: UUID
    order_number: str
    user_id: UUID
    restaurant_id: str
    delivery_address_id: UUID
    delivery_address_snap: str
    status: OrderStatusType
    subtotal: int
    delivery_fee: int
    tax_amount: int
    total_amount: int
    eta_prep_minutes: int
    eta_travel_minutes: int
    eta_total_minutes: int
    foodguard_passed: bool
    cancelled_at: datetime | None
    cancel_reason: str | None
    sim_next_transition_at: datetime | None
    created_at: datetime
    items: list[OrderItemOut] = Field(default_factory=list)
    events: list[OrderEventOut] = Field(default_factory=list)
