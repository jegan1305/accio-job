"""Secure confirmation token minting & snapshot-hash binding."""

from __future__ import annotations

import hashlib
import json
import secrets
from typing import Sequence
from uuid import UUID

from app.security.auth_tokens import hash_token


def mint_confirmation_token() -> tuple[str, str]:
    """Return (raw_opaque_token, sha256_hex_hash)."""
    raw = f"conf_{secrets.token_urlsafe(32)}"
    return raw, hash_token(raw)


def compute_cart_snapshot_hash(
    *,
    cart_id: UUID,
    cart_version: int,
    restaurant_id: str,
    delivery_address_id: UUID,
    items: Sequence[tuple[str, int, int]],
    total_amount: int,
) -> str:
    """Compute canonical SHA-256 fingerprint of cart contents, address & total.

    Any mutation to items, quantities, prices, address, or cart version produces
    a different hash and invalidates pending confirmation tokens.
    """
    payload = {
        "cart_id": str(cart_id),
        "cart_version": int(cart_version),
        "restaurant_id": restaurant_id,
        "delivery_address_id": str(delivery_address_id),
        "items": sorted(
            [{"dish_id": d, "quantity": int(q), "unit_price": int(p)} for d, q, p in items],
            key=lambda x: x["dish_id"],
        ),
        "total_amount": int(total_amount),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def compute_request_hash(payload: dict[str, object]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
