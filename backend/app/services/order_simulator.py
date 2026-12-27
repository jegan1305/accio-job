"""Order lifecycle state machine and deterministic status simulator.

Mandatory lifecycle:
    PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED

Cancellation is allowed ONLY from PLACED, ACCEPTED, or PREPARING.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Order, OrderEvent
from app.db.session import SessionLocal

logger = logging.getLogger(__name__)

LIFECYCLE_NEXT: dict[str, str | None] = {
    "PLACED": "ACCEPTED",
    "ACCEPTED": "PREPARING",
    "PREPARING": "OUT_FOR_DELIVERY",
    "OUT_FOR_DELIVERY": "DELIVERED",
    "DELIVERED": None,
    "CANCELLED": None,
}

CANCELLABLE_STATUSES: frozenset[str] = frozenset({"PLACED", "ACCEPTED", "PREPARING"})
ACTIVE_SIM_STATUSES: tuple[str, ...] = (
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
)


def next_transition_time(step_seconds: int | None = None) -> datetime | None:
    settings = get_settings()
    if not settings.order_simulator_enabled:
        return None
    secs = step_seconds if step_seconds is not None else settings.order_sim_step_seconds
    return datetime.now(timezone.utc) + timedelta(seconds=max(1, int(secs)))


def advance_order_status(
    session: Session,
    order: Order,
    *,
    actor: str = "simulator",
) -> Order:
    """Advance an order by exactly one deterministic lifecycle step."""
    next_status = LIFECYCLE_NEXT.get(order.status)
    if next_status is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "ORDER_TERMINAL_STATUS",
                "message": f"Order is already in terminal status '{order.status}'.",
            },
        )
    old_status = order.status
    order.status = next_status
    order.sim_next_transition_at = (
        next_transition_time() if LIFECYCLE_NEXT.get(next_status) is not None else None
    )
    session.add(
        OrderEvent(
            order_id=order.id,
            event_type="status_changed",
            from_status=old_status,
            to_status=next_status,
            actor=actor,
            payload={"simulator": actor == "simulator"},
        )
    )
    session.flush()
    return order


def advance_due_orders(session: Session) -> list[Order]:
    """Advance all orders whose simulator transition timestamp is due.

    Uses PostgreSQL FOR UPDATE SKIP LOCKED and deterministic ordering so
    concurrent workers never double-transition the same order row.
    """
    now = datetime.now(timezone.utc)
    due_orders = (
        session.execute(
            select(Order)
            .where(
                Order.status.in_(ACTIVE_SIM_STATUSES),
                Order.sim_next_transition_at.is_not(None),
                Order.sim_next_transition_at <= now,
            )
            .order_by(Order.sim_next_transition_at.asc(), Order.id.asc())
            .with_for_update(skip_locked=True)
        )
        .scalars()
        .all()
    )
    advanced: list[Order] = []
    for order in due_orders:
        advance_order_status(session, order, actor="simulator")
        advanced.append(order)
    return advanced


def run_simulator_tick() -> int:
    """Execute one simulator poll using an independent database session."""
    with SessionLocal() as session:
        try:
            advanced = advance_due_orders(session)
            session.commit()
            return len(advanced)
        except Exception:
            session.rollback()
            logger.exception("Order simulator tick failed")
            return 0


class OrderSimulatorWorker:
    """Configurable background worker polling PostgreSQL for due order transitions."""

    def __init__(self, poll_interval_seconds: float | None = None) -> None:
        self._poll_interval_seconds = poll_interval_seconds
        self._stop_event: asyncio.Event | None = None
        self._task: asyncio.Task[None] | None = None

    @property
    def is_running(self) -> bool:
        return self._task is not None and not self._task.done()

    async def start(self) -> None:
        if self.is_running:
            return
        self._stop_event = asyncio.Event()
        self._task = asyncio.create_task(self._run_loop(), name="order-simulator-worker")

    async def stop(self) -> None:
        if self._stop_event is not None:
            self._stop_event.set()
        if self._task is not None:
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            finally:
                self._task = None
                self._stop_event = None

    async def _run_loop(self) -> None:
        assert self._stop_event is not None
        while not self._stop_event.is_set():
            settings = get_settings()
            interval = (
                self._poll_interval_seconds
                if self._poll_interval_seconds is not None
                else settings.order_sim_poll_interval_seconds
            )
            interval = max(0.05, float(interval))
            if settings.order_simulator_enabled and settings.order_sim_auto_worker_enabled:
                await asyncio.to_thread(run_simulator_tick)
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=interval)
            except asyncio.TimeoutError:
                continue


def cancel_order(
    session: Session,
    order: Order,
    *,
    reason: str | None = None,
    actor: str = "user",
) -> Order:
    """Cancel an order if and only if it is in PLACED, ACCEPTED, or PREPARING."""
    if order.status not in CANCELLABLE_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "ORDER_NOT_CANCELLABLE",
                "message": f"Orders in status '{order.status}' cannot be cancelled.",
            },
        )
    old_status = order.status
    order.status = "CANCELLED"
    order.cancelled_at = datetime.now(timezone.utc)
    order.cancel_reason = reason.strip() if reason and reason.strip() else "Cancelled by user"
    order.sim_next_transition_at = None
    session.add(
        OrderEvent(
            order_id=order.id,
            event_type="cancelled",
            from_status=old_status,
            to_status="CANCELLED",
            actor=actor,
            payload={"reason": order.cancel_reason},
        )
    )
    session.flush()
    return order
