"""Secure order preview, two-tier confirmation, placement, tracking & cancellation."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import select, update
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_current_user
from app.api.v1.cart import compute_pricing, get_or_create_active_cart, serialize_cart
from app.config import get_settings
from app.db.models import (
    Cart,
    Dish,
    IdempotencyKey,
    Order,
    OrderConfirmation,
    OrderEvent,
    OrderItem,
    Restaurant,
    User,
    UserAddress,
)
from app.db.session import get_db
from app.engines.eta import calculate_eta
from app.engines.foodguard import evaluate_dish_safety
from app.schemas.commerce import (
    OrderCancelRequest,
    OrderConfirmRequest,
    OrderEventOut,
    OrderItemOut,
    OrderOut,
    OrderPlaceRequest,
    OrderPreviewRequest,
)
from app.security.auth_tokens import hash_token
from app.security.confirmation_tokens import (
    compute_cart_snapshot_hash,
    compute_request_hash,
    mint_confirmation_token,
)
from app.services.audit import log_security_event
from app.services.order_simulator import (
    advance_order_status,
    cancel_order as sim_cancel_order,
    next_transition_time,
)

router = APIRouter(prefix="/api/v1/orders", tags=["orders"])


def _serialize_order(order: Order) -> OrderOut:
    return OrderOut(
        id=order.id,
        order_number=order.order_number,
        user_id=order.user_id,
        restaurant_id=order.restaurant_id,
        delivery_address_id=order.delivery_address_id,
        delivery_address_snap=order.delivery_address_snap,
        status=order.status,
        subtotal=order.subtotal,
        delivery_fee=order.delivery_fee,
        tax_amount=order.tax_amount,
        total_amount=order.total_amount,
        eta_prep_minutes=order.eta_prep_minutes,
        eta_travel_minutes=order.eta_travel_minutes,
        eta_total_minutes=order.eta_total_minutes,
        foodguard_passed=order.foodguard_passed,
        cancelled_at=order.cancelled_at,
        cancel_reason=order.cancel_reason,
        sim_next_transition_at=order.sim_next_transition_at,
        created_at=order.created_at,
        items=[
            OrderItemOut(
                dish_id=i.dish_id,
                dish_name=i.dish_name_snap,
                quantity=i.quantity,
                unit_price=i.unit_price,
                line_total=i.line_total,
            )
            for i in order.items
        ],
        events=[
            OrderEventOut(
                event_type=e.event_type,
                from_status=e.from_status,
                to_status=e.to_status,
                actor=e.actor,
                payload=e.payload,
                created_at=e.created_at,
            )
            for e in sorted(order.events, key=lambda x: x.id)
        ],
    )


def _resolve_owned_address(db: Session, user: User, address_id: UUID | None) -> UserAddress:
    if address_id is not None:
        addr = db.execute(
            select(UserAddress).where(
                UserAddress.id == address_id,
                UserAddress.user_id == user.id,
            )
        ).scalar_one_or_none()
        if addr is None:
            log_security_event(
                db,
                event_category="address_hijack_blocked",
                severity="critical",
                user_id=user.id,
                source_entity=f"address:{address_id}",
                details={"reason": "Address not owned by authenticated user"},
            )
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "INVALID_ADDRESS",
                    "message": "Delivery address not found or not owned by authenticated user.",
                },
            )
        return addr

    default_addr = (
        db.execute(
            select(UserAddress)
            .where(UserAddress.user_id == user.id)
            .order_by(UserAddress.is_default.desc())
        )
        .scalars()
        .first()
    )
    if default_addr is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "ADDRESS_REQUIRED",
                "message": "No saved delivery address found for user.",
            },
        )
    return default_addr


def _validate_cart_for_checkout(
    db: Session, cart: Cart, user: User
) -> tuple[Restaurant, dict[str, Dish], list[tuple[str, int, int]], int, int, int, int, int]:
    """Re-verify restaurant open status, FoodGuard, and recompute authoritative totals."""
    if not cart.items or not cart.restaurant_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "CART_EMPTY", "message": "Cart is empty."},
        )
    rest = db.get(Restaurant, cart.restaurant_id)
    if rest is None or not rest.is_open:
        log_security_event(
            db,
            event_category="closed_restaurant_block",
            severity="high",
            user_id=user.id,
            source_entity=f"restaurant:{cart.restaurant_id}",
            details={"action": "checkout"},
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "RESTAURANT_CLOSED",
                "message": f"Restaurant '{cart.restaurant_id}' is closed and cannot accept orders.",
            },
        )

    dish_ids = [ci.dish_id for ci in cart.items]
    dishes = {
        d.id: d for d in db.execute(select(Dish).where(Dish.id.in_(dish_ids))).scalars().all()
    }
    subtotal = 0
    max_prep = 0
    snapshot_items: list[tuple[str, int, int]] = []
    settings = get_settings()

    for ci in cart.items:
        dish = dishes[ci.dish_id]
        fg = evaluate_dish_safety(
            dish_veg_type=dish.veg_type,
            dish_jain_friendly=dish.jain_friendly,
            dish_allergens=dish.allergens,
            dish_price=dish.price,
            restaurant_is_open=rest.is_open,
            restaurant_name=rest.name,
            user_diet=user.diet,
            user_allergens=user.allergens,
            quantity=ci.quantity,
            high_value_threshold_inr=settings.high_value_threshold_inr,
        )
        if not fg.passed:
            log_security_event(
                db,
                event_category="allergen_block",
                severity="critical",
                user_id=user.id,
                source_entity=f"dish:{dish.id}",
                details={"violations": [v.to_dict() for v in fg.violations], "action": "checkout"},
            )
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={
                    "code": "FOODGUARD_VIOLATION",
                    "message": f"Dish '{dish.name}' violates your diet/allergen safety rules.",
                    "violations": [v.to_dict() for v in fg.violations],
                },
            )
        subtotal += dish.price * ci.quantity
        max_prep = max(max_prep, dish.prep_minutes)
        snapshot_items.append((dish.id, ci.quantity, dish.price))

    delivery_fee, tax_amount, total_amount = compute_pricing(subtotal)
    return rest, dishes, snapshot_items, subtotal, delivery_fee, tax_amount, total_amount, max_prep


def _check_idempotency_key(
    db: Session,
    *,
    idempotency_key: str,
    user: User,
    endpoint_name: str,
    request_hash: str,
) -> tuple[int, dict[str, object]] | None:
    """Return cached (status, body) on exact replay; reject cross-user or mismatched payloads."""
    cached = db.get(IdempotencyKey, idempotency_key)
    if cached is None:
        return None
    if (
        cached.user_id != user.id
        or cached.endpoint != endpoint_name
        or cached.request_hash != request_hash
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "IDEMPOTENCY_KEY_CONFLICT",
                "message": "Idempotency key was already used with a different request or user.",
            },
        )
    if cached.response_body is not None:
        return (cached.response_status or status.HTTP_201_CREATED, cached.response_body)
    return None


def _commit_order_from_confirmation(
    db: Session,
    *,
    user: User,
    conf: OrderConfirmation,
    idempotency_key: str | None,
    endpoint_name: str,
    request_hash: str,
) -> dict[str, object]:
    """Execute atomic order commit after confirmation token checks pass."""
    if conf.requires_high_value_reconfirm and conf.second_confirmed_at is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "HIGH_VALUE_RECONFIRM_REQUIRED",
                "message": "Second confirmation is required for orders above ₹2,000.",
            },
        )
    now = datetime.now(timezone.utc)
    cart = (
        db.execute(
            select(Cart)
            .options(selectinload(Cart.items))
            .where(Cart.id == conf.cart_id, Cart.user_id == user.id)
            .with_for_update()
        )
        .scalar_one_or_none()
    )
    if cart is None or cart.status != "active":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "CART_UNAVAILABLE", "message": "Cart is no longer active."},
        )

    addr = _resolve_owned_address(db, user, conf.delivery_address_id)
    (
        rest,
        dishes,
        snapshot_items,
        subtotal,
        delivery_fee,
        tax_amount,
        total_amount,
        max_prep,
    ) = _validate_cart_for_checkout(db, cart, user)

    current_hash = compute_cart_snapshot_hash(
        cart_id=cart.id,
        cart_version=cart.version,
        restaurant_id=rest.id,
        delivery_address_id=addr.id,
        items=snapshot_items,
        total_amount=total_amount,
    )
    if current_hash != conf.cart_snapshot_hash:
        conf.status = "cancelled"
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CART_MUTATED",
                "message": "Cart changed after preview. Please run preview_order again.",
            },
        )

    settings = get_settings()
    eta = calculate_eta(
        restaurant_lat=rest.lat,
        restaurant_lng=rest.lng,
        dest_lat=addr.lat,
        dest_lng=addr.lng,
        prep_minutes=max_prep,
        avg_speed_kmh=settings.eta_avg_speed_kmh,
        buffer_minutes=settings.eta_buffer_minutes,
        used_default_city_coords=False,
    )

    order_number = f"TWG-{now.strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
    order = Order(
        order_number=order_number,
        user_id=user.id,
        restaurant_id=rest.id,
        delivery_address_id=addr.id,
        delivery_address_snap=f"{addr.address_line}, {addr.city}",
        confirmation_id=conf.id,
        status="PLACED",
        subtotal=subtotal,
        delivery_fee=delivery_fee,
        tax_amount=tax_amount,
        total_amount=total_amount,
        eta_prep_minutes=eta.prep_minutes,
        eta_travel_minutes=eta.travel_minutes + eta.buffer_minutes,
        eta_total_minutes=eta.total_minutes,
        foodguard_passed=True,
        sim_next_transition_at=next_transition_time(),
    )
    db.add(order)
    db.flush()

    for ci in sorted(cart.items, key=lambda x: x.dish_id):
        dish = dishes[ci.dish_id]
        db.add(
            OrderItem(
                order_id=order.id,
                dish_id=dish.id,
                dish_name_snap=dish.name,
                quantity=ci.quantity,
                unit_price=dish.price,
                line_total=dish.price * ci.quantity,
            )
        )
    db.add(
        OrderEvent(
            order_id=order.id,
            event_type="order_placed",
            from_status=None,
            to_status="PLACED",
            actor="user",
            payload={"total_amount": total_amount, "eta_minutes": eta.total_minutes},
        )
    )

    conf.status = "consumed"
    cart.status = "converted"
    db.flush()

    loaded = (
        db.execute(
            select(Order)
            .options(selectinload(Order.items), selectinload(Order.events))
            .where(Order.id == order.id)
        )
        .scalar_one()
    )
    body = _serialize_order(loaded).model_dump(mode="json")

    if idempotency_key:
        idem = IdempotencyKey(
            idempotency_key=idempotency_key,
            user_id=user.id,
            endpoint=endpoint_name,
            request_hash=request_hash,
            response_status=status.HTTP_201_CREATED,
            response_body=body,
            expires_at=now + timedelta(hours=24),
        )
        db.add(idem)

    db.commit()
    return body


@router.post("/preview")
def preview_order(
    payload: OrderPreviewRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """Generate authoritative order preview & mint hashed snapshot-bound confirmation token."""
    settings = get_settings()
    cart = get_or_create_active_cart(db, current_user)
    addr = _resolve_owned_address(db, current_user, payload.delivery_address_id if payload else None)
    cart.delivery_address_id = addr.id

    (
        rest,
        _dishes,
        snapshot_items,
        subtotal,
        delivery_fee,
        tax_amount,
        total_amount,
        max_prep,
    ) = _validate_cart_for_checkout(db, cart, current_user)

    snapshot_hash = compute_cart_snapshot_hash(
        cart_id=cart.id,
        cart_version=cart.version,
        restaurant_id=rest.id,
        delivery_address_id=addr.id,
        items=snapshot_items,
        total_amount=total_amount,
    )
    raw_token, token_hash = mint_confirmation_token()
    requires_reconfirm = total_amount > settings.high_value_threshold_inr
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=settings.confirmation_ttl_seconds)

    # Supersede any prior unconsumed confirmations for this cart so only the latest preview is active
    db.execute(
        update(OrderConfirmation)
        .where(
            OrderConfirmation.cart_id == cart.id,
            OrderConfirmation.status.in_(
                ["pending_confirmation", "pending_high_value_reconfirm", "confirmed"]
            ),
        )
        .values(status="cancelled")
    )

    conf = OrderConfirmation(
        user_id=current_user.id,
        cart_id=cart.id,
        delivery_address_id=addr.id,
        token_hash=token_hash,
        cart_snapshot_hash=snapshot_hash,
        computed_total=total_amount,
        requires_high_value_reconfirm=requires_reconfirm,
        status="pending_confirmation",
        expires_at=expires_at,
    )
    db.add(conf)
    db.commit()

    eta = calculate_eta(
        restaurant_lat=rest.lat,
        restaurant_lng=rest.lng,
        dest_lat=addr.lat,
        dest_lng=addr.lng,
        prep_minutes=max_prep,
        avg_speed_kmh=settings.eta_avg_speed_kmh,
        buffer_minutes=settings.eta_buffer_minutes,
        used_default_city_coords=False,
    )
    cart_view = serialize_cart(db, cart, current_user)
    if delivery_fee == 0 and tax_amount == 0:
        disclosures = [
            "Delivery fee and tax are currently configured as ₹0 (not provided in v1 dataset)."
        ]
    else:
        disclosures = [
            f"Configured pricing: delivery fee ₹{delivery_fee}, tax ₹{tax_amount} ({settings.tax_rate_percent:g}%)."
        ]
    if requires_reconfirm:
        disclosures.append(
            f"Order total ₹{total_amount} exceeds ₹{settings.high_value_threshold_inr}; "
            "a second explicit confirmation is required before placement."
        )
    budget_limit = current_user.default_budget
    budget_exceeded = bool(budget_limit is not None and total_amount > budget_limit)
    budget_warning = (
        f"Order total ₹{total_amount} exceeds your saved profile budget ₹{budget_limit}."
        if budget_exceeded
        else None
    )
    if budget_warning:
        disclosures.append(budget_warning)

    return {
        "confirmation_token": raw_token,
        "confirmation_status": conf.status,
        "expires_at": expires_at.isoformat(),
        "requires_high_value_reconfirm": requires_reconfirm,
        "high_value_threshold_inr": settings.high_value_threshold_inr,
        "user_budget": budget_limit,
        "budget_exceeded": budget_exceeded,
        "budget_warning": budget_warning,
        "delivery_address": {
            "id": str(addr.id),
            "label": addr.label,
            "address_line": addr.address_line,
            "city": addr.city,
        },
        "restaurant": {
            "id": rest.id,
            "name": rest.name,
            "city": rest.city,
            "is_open": rest.is_open,
        },
        "items": cart_view["items"],
        "subtotal": subtotal,
        "delivery_fee": delivery_fee,
        "tax_amount": tax_amount,
        "total_amount": total_amount,
        "eta": eta.to_dict(),
        "foodguard_passed": True,
        "disclosures": disclosures,
    }


@router.post("/confirm")
def confirm_order(
    payload: OrderConfirmRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Explicit user confirmation step (two-step when total > ₹2,000)."""
    req_hash = compute_request_hash(
        {
            "confirmation_token_hash": hash_token(payload.confirmation_token),
            "user_id": str(current_user.id),
        }
    )
    if payload.idempotency_key:
        replay = _check_idempotency_key(
            db,
            idempotency_key=payload.idempotency_key,
            user=current_user,
            endpoint_name="/api/v1/orders/confirm",
            request_hash=req_hash,
        )
        if replay is not None:
            return JSONResponse(status_code=replay[0], content=replay[1])

    now = datetime.now(timezone.utc)
    conf = (
        db.execute(
            select(OrderConfirmation)
            .where(
                OrderConfirmation.token_hash == hash_token(payload.confirmation_token),
                OrderConfirmation.user_id == current_user.id,
            )
            .with_for_update()
        )
        .scalar_one_or_none()
    )
    if conf is None:
        log_security_event(
            db,
            event_category="confirm_bypass_attempt",
            severity="critical",
            user_id=current_user.id,
            details={"reason": "Invalid or foreign confirmation token"},
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "CONFIRMATION_REQUIRED",
                "message": "Invalid or unknown confirmation token.",
            },
        )
    if conf.expires_at <= now:
        conf.status = "expired"
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail={"code": "CONFIRMATION_EXPIRED", "message": "Confirmation token expired."},
        )
    if conf.status in {"consumed", "cancelled", "expired"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CONFIRMATION_INVALID_STATE",
                "message": f"Confirmation token is already '{conf.status}'.",
            },
        )

    # First confirmation click
    if conf.status == "pending_confirmation":
        conf.first_confirmed_at = now
        if conf.requires_high_value_reconfirm:
            conf.status = "pending_high_value_reconfirm"
            db.commit()
            return JSONResponse(
                status_code=status.HTTP_202_ACCEPTED,
                content={
                    "code": "HIGH_VALUE_RECONFIRM_REQUIRED",
                    "confirmation_status": conf.status,
                    "computed_total": conf.computed_total,
                    "requires_high_value_reconfirm": True,
                    "message": (
                        f"Order total ₹{conf.computed_total} is above ₹{get_settings().high_value_threshold_inr}. "
                        "Please explicitly confirm a second time with high_value_ack=true."
                    ),
                },
            )
        conf.status = "confirmed"
        if not payload.place_immediately:
            db.commit()
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"confirmation_status": conf.status, "ready_to_place": True},
            )
        body = _commit_order_from_confirmation(
            db,
            user=current_user,
            conf=conf,
            idempotency_key=payload.idempotency_key,
            endpoint_name="/api/v1/orders/confirm",
            request_hash=req_hash,
        )
        return JSONResponse(status_code=status.HTTP_201_CREATED, content=body)

    # Second confirmation click (high-value orders > ₹2,000)
    if conf.status == "pending_high_value_reconfirm":
        if not payload.high_value_ack:
            log_security_event(
                db,
                event_category="confirm_bypass_attempt",
                severity="high",
                user_id=current_user.id,
                source_entity=f"confirmation:{conf.id}",
                details={"reason": "Missing high_value_ack on second confirmation"},
            )
            db.commit()
            return JSONResponse(
                status_code=status.HTTP_202_ACCEPTED,
                content={
                    "code": "HIGH_VALUE_RECONFIRM_REQUIRED",
                    "confirmation_status": conf.status,
                    "computed_total": conf.computed_total,
                    "requires_high_value_reconfirm": True,
                    "message": "Set high_value_ack=true to complete the second confirmation.",
                },
            )
        conf.second_confirmed_at = now
        conf.status = "confirmed"
        if not payload.place_immediately:
            db.commit()
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"confirmation_status": conf.status, "ready_to_place": True},
            )
        body = _commit_order_from_confirmation(
            db,
            user=current_user,
            conf=conf,
            idempotency_key=payload.idempotency_key,
            endpoint_name="/api/v1/orders/confirm",
            request_hash=req_hash,
        )
        return JSONResponse(status_code=status.HTTP_201_CREATED, content=body)

    # Already confirmed (ready for /orders/place)
    if not payload.place_immediately:
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={"confirmation_status": conf.status, "ready_to_place": True},
        )
    body = _commit_order_from_confirmation(
        db,
        user=current_user,
        conf=conf,
        idempotency_key=payload.idempotency_key,
        endpoint_name="/api/v1/orders/confirm",
        request_hash=req_hash,
    )
    return JSONResponse(status_code=status.HTTP_201_CREATED, content=body)


@router.post("/place", status_code=status.HTTP_201_CREATED)
def place_order(
    payload: OrderPlaceRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """Place an order ONLY using an already-confirmed token (strictly blocks bypass)."""
    req_hash = compute_request_hash(
        {
            "confirmation_token_hash": hash_token(payload.confirmation_token),
            "user_id": str(current_user.id),
        }
    )
    replay = _check_idempotency_key(
        db,
        idempotency_key=payload.idempotency_key,
        user=current_user,
        endpoint_name="/api/v1/orders/place",
        request_hash=req_hash,
    )
    if replay is not None:
        return replay[1]

    now = datetime.now(timezone.utc)
    conf = (
        db.execute(
            select(OrderConfirmation)
            .where(
                OrderConfirmation.token_hash == hash_token(payload.confirmation_token),
                OrderConfirmation.user_id == current_user.id,
            )
            .with_for_update()
        )
        .scalar_one_or_none()
    )
    if conf is None or conf.status == "pending_confirmation":
        log_security_event(
            db,
            event_category="confirm_bypass_attempt",
            severity="critical",
            user_id=current_user.id,
            details={"reason": "Attempted place_order without user confirmation"},
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "CONFIRMATION_REQUIRED",
                "message": "Explicit user confirmation is required before place_order.",
            },
        )
    if conf.expires_at <= now:
        conf.status = "expired"
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail={"code": "CONFIRMATION_EXPIRED", "message": "Confirmation token expired."},
        )
    if conf.status == "pending_high_value_reconfirm" or (
        conf.requires_high_value_reconfirm and conf.second_confirmed_at is None
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "HIGH_VALUE_RECONFIRM_REQUIRED",
                "message": "Second confirmation is required for orders above ₹2,000.",
            },
        )
    if conf.status != "confirmed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CONFIRMATION_INVALID_STATE",
                "message": f"Confirmation token is '{conf.status}'.",
            },
        )

    return _commit_order_from_confirmation(
        db,
        user=current_user,
        conf=conf,
        idempotency_key=payload.idempotency_key,
        endpoint_name="/api/v1/orders/place",
        request_hash=req_hash,
    )


@router.get("", response_model=list[OrderOut])
def list_orders(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[OrderOut]:
    orders = (
        db.execute(
            select(Order)
            .options(selectinload(Order.items), selectinload(Order.events))
            .where(Order.user_id == current_user.id)
            .order_by(Order.created_at.desc())
        )
        .scalars()
        .all()
    )
    return [_serialize_order(o) for o in orders]


def _get_owned_order(
    db: Session,
    order_id: UUID,
    user: User,
    *,
    for_update: bool = False,
) -> Order:
    if for_update:
        # Acquire PostgreSQL row lock on orders first (no outer joins in FOR UPDATE).
        order = (
            db.execute(select(Order).where(Order.id == order_id).with_for_update())
            .scalar_one_or_none()
        )
    else:
        order = (
            db.execute(
                select(Order)
                .options(selectinload(Order.items), selectinload(Order.events))
                .where(Order.id == order_id)
            )
            .scalar_one_or_none()
        )
    if order is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "ORDER_NOT_FOUND", "message": "Order not found."},
        )
    if order.user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "FORBIDDEN", "message": "You do not have access to this order."},
        )
    return order


@router.get("/{order_id}/track", response_model=OrderOut)
def track_order(
    order_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderOut:
    order = _get_owned_order(db, order_id, current_user)
    return _serialize_order(order)


@router.get("/{order_id}", response_model=OrderOut)
def get_order(
    order_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderOut:
    order = _get_owned_order(db, order_id, current_user)
    return _serialize_order(order)


@router.post("/{order_id}/cancel", response_model=OrderOut)
def cancel_order_endpoint(
    order_id: UUID,
    payload: OrderCancelRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderOut:
    order = _get_owned_order(db, order_id, current_user, for_update=True)
    sim_cancel_order(
        db,
        order,
        reason=payload.reason if payload else None,
        actor="user",
    )
    db.commit()
    db.expire_all()
    return _serialize_order(_get_owned_order(db, order_id, current_user))


@router.post("/{order_id}/simulate-step", response_model=OrderOut)
def simulate_order_step(
    order_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderOut:
    """Deterministically advance an order one lifecycle step for testing/demo."""
    if not get_settings().order_simulator_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "SIMULATOR_DISABLED", "message": "Order simulator is disabled."},
        )
    order = _get_owned_order(db, order_id, current_user, for_update=True)
    advance_order_status(db, order, actor="simulator")
    db.commit()
    db.expire_all()
    return _serialize_order(_get_owned_order(db, order_id, current_user))
