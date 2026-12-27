"""Health check endpoint."""

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.session import get_db

router = APIRouter(tags=["health"])


@router.get("/health")
def health(db: Session = Depends(get_db)) -> dict[str, object]:
    db_ok = db.execute(text("SELECT 1")).scalar_one() == 1
    settings = get_settings()
    return {
        "status": "ok" if db_ok else "degraded",
        "database": "connected" if db_ok else "error",
        "delivery_fee_inr": settings.delivery_fee_inr,
        "tax_rate_percent": settings.tax_rate_percent,
        "order_simulator_enabled": settings.order_simulator_enabled,
        "order_sim_auto_worker_enabled": settings.order_sim_auto_worker_enabled,
        "order_sim_poll_interval_seconds": settings.order_sim_poll_interval_seconds,
        "high_value_threshold_inr": settings.high_value_threshold_inr,
    }
