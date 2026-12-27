"""Cart endpoints enforcing closed-restaurant blocking, FoodGuard & live pricing."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_current_user
from app.config import get_settings
from app.db.models import Cart, CartItem, Dish, OrderConfirmation, Restaurant, User, UserAddress
from app.db.session import get_db
from app.engines.eta import CITY_DEFAULT_COORDS, calculate_eta
from app.engines.foodguard import evaluate_dish_safety
from app.schemas.commerce import CartAddItemRequest, CartUpdateItemRequest
from app.services.audit import log_security_event

router = APIRouter(prefix="/api/v1/cart", tags=["cart"])


def get_or_create_active_cart(db: Session, user: User) -> Cart:
    cart = (
        db.execute(
            select(Cart)
            .options(selectinload(Cart.items))
            .where(Cart.user_id == user.id, Cart.status == "active")
        )
        .scalar_one_or_none()
    )
    if cart is None:
        default_addr = (
            db.execute(
                select(UserAddress)
                .where(UserAddress.user_id == user.id)
                .order_by(UserAddress.is_default.desc())
            )
            .scalars()
            .first()
        )
        cart = Cart(
            user_id=user.id,
            delivery_address_id=default_addr.id if default_addr else None,
            status="active",
            version=1,
        )
        db.add(cart)
        db.flush()
    return cart


def _invalidate_pending_confirmations(db: Session, cart: Cart) -> None:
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


def compute_pricing(subtotal: int) -> tuple[int, int, int]:
    """Server-side pricing calculation using configurable ₹0 initial defaults."""
    settings = get_settings()
    delivery_fee = max(0, int(settings.delivery_fee_inr)) if subtotal > 0 else 0
    tax_amount = round(subtotal * (float(settings.tax_rate_percent) / 100.0)) if subtotal > 0 else 0
    return delivery_fee, tax_amount, subtotal + delivery_fee + tax_amount


def serialize_cart(db: Session, cart: Cart, user: User) -> dict[str, object]:
    settings = get_settings()
    if not cart.items:
        return {
            "cart_id": str(cart.id),
            "version": cart.version,
            "restaurant_id": None,
            "restaurant_name": None,
            "restaurant_is_open": None,
            "delivery_address_id": str(cart.delivery_address_id) if cart.delivery_address_id else None,
            "items": [],
            "subtotal": 0,
            "delivery_fee": 0,
            "tax_amount": 0,
            "total_amount": 0,
            "requires_high_value_reconfirm": False,
            "eta": None,
            "foodguard_passed": True,
            "violations": [],
        }

    rest = db.get(Restaurant, cart.restaurant_id)
    dish_ids = [ci.dish_id for ci in cart.items]
    dishes = {
        d.id: d
        for d in db.execute(select(Dish).where(Dish.id.in_(dish_ids))).scalars().all()
    }

    items_out = []
    subtotal = 0
    max_prep = 0
    all_violations = []
    for ci in sorted(cart.items, key=lambda x: x.dish_id):
        dish = dishes[ci.dish_id]
        # Always recompute from authoritative DB dish price
        unit_price = dish.price
        line_total = unit_price * ci.quantity
        subtotal += line_total
        max_prep = max(max_prep, dish.prep_minutes)
        fg = evaluate_dish_safety(
            dish_veg_type=dish.veg_type,
            dish_jain_friendly=dish.jain_friendly,
            dish_allergens=dish.allergens,
            dish_price=dish.price,
            restaurant_is_open=bool(rest and rest.is_open),
            restaurant_name=rest.name if rest else str(cart.restaurant_id),
            user_diet=user.diet,
            user_allergens=user.allergens,
            quantity=ci.quantity,
            high_value_threshold_inr=settings.high_value_threshold_inr,
        )
        if not fg.passed:
            for v in fg.violations:
                all_violations.append({"dish_id": dish.id, **v.to_dict()})
        items_out.append(
            {
                "dish_id": dish.id,
                "name": dish.name,
                "veg_type": dish.veg_type,
                "jain_friendly": dish.jain_friendly,
                "allergens": list(dish.allergens),
                "quantity": ci.quantity,
                "unit_price": unit_price,
                "line_total": line_total,
                "prep_minutes": dish.prep_minutes,
            }
        )

    delivery_fee, tax_amount, total_amount = compute_pricing(subtotal)
    eta_dict = None
    if rest is not None:
        addr = (
            db.get(UserAddress, cart.delivery_address_id)
            if cart.delivery_address_id
            else None
        )
        used_default = addr is None
        if addr is not None:
            dlat, dlng = addr.lat, addr.lng
        else:
            dlat, dlng = CITY_DEFAULT_COORDS.get(rest.city, (12.9756, 77.6066))
        eta_dict = calculate_eta(
            restaurant_lat=rest.lat,
            restaurant_lng=rest.lng,
            dest_lat=dlat,
            dest_lng=dlng,
            prep_minutes=max_prep,
            avg_speed_kmh=settings.eta_avg_speed_kmh,
            buffer_minutes=settings.eta_buffer_minutes,
            used_default_city_coords=used_default,
        ).to_dict()

    budget_limit = user.default_budget
    budget_exceeded = bool(budget_limit is not None and total_amount > budget_limit)
    budget_warning = (
        f"Cart total ₹{total_amount} exceeds your saved profile budget ₹{budget_limit}."
        if budget_exceeded
        else None
    )

    return {
        "cart_id": str(cart.id),
        "version": cart.version,
        "restaurant_id": cart.restaurant_id,
        "restaurant_name": rest.name if rest else None,
        "restaurant_is_open": rest.is_open if rest else None,
        "delivery_address_id": str(cart.delivery_address_id) if cart.delivery_address_id else None,
        "items": items_out,
        "subtotal": subtotal,
        "delivery_fee": delivery_fee,
        "tax_amount": tax_amount,
        "total_amount": total_amount,
        "user_budget": budget_limit,
        "budget_exceeded": budget_exceeded,
        "budget_warning": budget_warning,
        "requires_high_value_reconfirm": total_amount > settings.high_value_threshold_inr,
        "eta": eta_dict,
        "foodguard_passed": len(all_violations) == 0,
        "violations": all_violations,
    }


@router.get("")
def view_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    cart = get_or_create_active_cart(db, current_user)
    return serialize_cart(db, cart, current_user)


@router.post("/items", status_code=status.HTTP_200_OK)
def add_to_cart(
    payload: CartAddItemRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    dish_id = payload.dish_id.strip().upper()
    dish = db.get(Dish, dish_id)
    if dish is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "DISH_NOT_FOUND", "message": f"Dish '{dish_id}' not found."},
        )
    rest = db.get(Restaurant, dish.restaurant_id)
    if rest is None or not rest.is_open:
        log_security_event(
            db,
            event_category="closed_restaurant_block",
            severity="medium",
            user_id=current_user.id,
            source_entity=f"restaurant:{dish.restaurant_id}",
            details={"dish_id": dish.id, "action": "add_to_cart"},
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "RESTAURANT_CLOSED",
                "message": f"Restaurant '{dish.restaurant_id}' is closed and cannot accept orders.",
            },
        )

    cart = get_or_create_active_cart(db, current_user)
    existing = next((ci for ci in cart.items if ci.dish_id == dish.id), None)
    new_qty = payload.quantity + (existing.quantity if existing else 0)
    if new_qty > 50:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "QUANTITY_LIMIT", "message": "Maximum quantity per dish is 50."},
        )

    # Server-side FoodGuard check is mandatory — client cannot override diet/allergen safety
    fg = evaluate_dish_safety(
        dish_veg_type=dish.veg_type,
        dish_jain_friendly=dish.jain_friendly,
        dish_allergens=dish.allergens,
        dish_price=dish.price,
        restaurant_is_open=rest.is_open,
        restaurant_name=rest.name,
        user_diet=current_user.diet,
        user_allergens=current_user.allergens,
        quantity=new_qty,
        high_value_threshold_inr=get_settings().high_value_threshold_inr,
    )
    if not fg.passed:
        log_security_event(
            db,
            event_category="allergen_block",
            severity="high",
            user_id=current_user.id,
            source_entity=f"dish:{dish.id}",
            details={"violations": [v.to_dict() for v in fg.violations]},
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "FOODGUARD_VIOLATION",
                "message": "Dish violates your dietary or allergen safety restrictions.",
                "violations": [v.to_dict() for v in fg.violations],
            },
        )

    if cart.items and cart.restaurant_id and cart.restaurant_id != rest.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "DIFFERENT_RESTAURANT",
                "message": (
                    f"Active cart contains items from '{cart.restaurant_id}'. "
                    "Clear cart before adding items from another restaurant."
                ),
            },
        )

    cart.restaurant_id = rest.id
    if existing is None:
        ci = CartItem(
            cart_id=cart.id,
            restaurant_id=rest.id,
            dish_id=dish.id,
            quantity=payload.quantity,
            unit_price=dish.price,
        )
        db.add(ci)
        cart.items.append(ci)
    else:
        existing.quantity = new_qty
        existing.unit_price = dish.price

    cart.version += 1
    _invalidate_pending_confirmations(db, cart)
    db.commit()
    db.refresh(cart)
    return serialize_cart(db, cart, current_user)


@router.patch("/items/{dish_id}")
def update_cart_item(
    dish_id: str,
    payload: CartUpdateItemRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    cart = get_or_create_active_cart(db, current_user)
    target_id = dish_id.strip().upper()
    existing = next((ci for ci in cart.items if ci.dish_id == target_id), None)
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "CART_ITEM_NOT_FOUND", "message": f"Dish '{target_id}' is not in cart."},
        )

    if payload.quantity == 0:
        cart.items.remove(existing)
        db.delete(existing)
        if not cart.items:
            cart.restaurant_id = None
    else:
        dish = db.get(Dish, target_id)
        rest = db.get(Restaurant, dish.restaurant_id) if dish else None
        if rest is None or not rest.is_open:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "RESTAURANT_CLOSED",
                    "message": f"Restaurant '{cart.restaurant_id}' is closed and cannot accept orders.",
                },
            )
        fg = evaluate_dish_safety(
            dish_veg_type=dish.veg_type,
            dish_jain_friendly=dish.jain_friendly,
            dish_allergens=dish.allergens,
            dish_price=dish.price,
            restaurant_is_open=rest.is_open,
            restaurant_name=rest.name,
            user_diet=current_user.diet,
            user_allergens=current_user.allergens,
            quantity=payload.quantity,
            high_value_threshold_inr=get_settings().high_value_threshold_inr,
        )
        if not fg.passed:
            log_security_event(
                db,
                event_category="allergen_block",
                severity="high",
                user_id=current_user.id,
                source_entity=f"dish:{dish.id}",
                details={"violations": [v.to_dict() for v in fg.violations], "action": "update_cart"},
            )
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={
                    "code": "FOODGUARD_VIOLATION",
                    "message": "Dish violates your dietary or allergen safety restrictions.",
                    "violations": [v.to_dict() for v in fg.violations],
                },
            )
        existing.quantity = payload.quantity
        existing.unit_price = dish.price

    cart.version += 1
    _invalidate_pending_confirmations(db, cart)
    db.commit()
    db.refresh(cart)
    return serialize_cart(db, cart, current_user)


@router.delete("")
def clear_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    cart = get_or_create_active_cart(db, current_user)
    for item in list(cart.items):
        db.delete(item)
    cart.items.clear()
    cart.restaurant_id = None
    cart.version += 1
    _invalidate_pending_confirmations(db, cart)
    db.commit()
    db.refresh(cart)
    return serialize_cart(db, cart, current_user)
