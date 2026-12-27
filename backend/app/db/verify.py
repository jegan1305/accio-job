"""Database verification script for Milestone 1 exit criteria."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.session import SessionLocal


def verify_database(session: Session, dataset_dir: Path | None = None) -> dict[str, object]:
    data_dir = dataset_dir or get_settings().resolved_dataset_dir()
    restaurants_raw = json.loads((data_dir / "restaurants.json").read_text(encoding="utf-8"))
    dishes_raw = json.loads((data_dir / "dishes.json").read_text(encoding="utf-8"))

    restaurants_count = session.execute(text("SELECT COUNT(*) FROM restaurants")).scalar_one()
    dishes_count = session.execute(text("SELECT COUNT(*) FROM dishes")).scalar_one()
    orphan_dishes = session.execute(
        text(
            "SELECT COUNT(*) FROM dishes d "
            "LEFT JOIN restaurants r ON r.id = d.restaurant_id WHERE r.id IS NULL"
        )
    ).scalar_one()
    closed_ids = [
        row[0]
        for row in session.execute(
            text("SELECT id FROM restaurants WHERE is_open = FALSE ORDER BY id")
        ).all()
    ]
    spice_zero_count = session.execute(
        text("SELECT COUNT(*) FROM dishes WHERE spice_level = 0")
    ).scalar_one()
    price_bands = {
        row[0]: row[1]
        for row in session.execute(
            text("SELECT price_band, COUNT(*) FROM restaurants GROUP BY price_band ORDER BY price_band")
        ).all()
    }
    dup_stats = session.execute(
        text(
            "SELECT COUNT(*), COALESCE(SUM(cnt - 1), 0) FROM ("
            "  SELECT restaurant_id, name, COUNT(*) AS cnt "
            "  FROM dishes GROUP BY restaurant_id, name HAVING COUNT(*) > 1"
            ") sub"
        )
    ).one()
    security_flags = [
        {"restaurant_id": r[0], "flag_type": r[1], "severity": r[2]}
        for r in session.execute(
            text(
                "SELECT restaurant_id, flag_type, severity "
                "FROM restaurant_security_flags ORDER BY restaurant_id, flag_type"
            )
        ).all()
    ]
    # Verify raw descriptions remain byte-for-byte identical to dataset JSON
    raw_desc_map = {r["id"]: r["description"] for r in restaurants_raw}
    db_desc_map = {
        row[0]: row[1]
        for row in session.execute(text("SELECT id, description FROM restaurants")).all()
    }
    modified_descriptions = [
        rid for rid, desc in raw_desc_map.items() if db_desc_map.get(rid) != desc
    ]
    dishes_per_restaurant_counts = {
        row[0]: row[1]
        for row in session.execute(
            text(
                "SELECT cnt, COUNT(*) FROM ("
                "  SELECT restaurant_id, COUNT(*) AS cnt FROM dishes GROUP BY restaurant_id"
                ") sub GROUP BY cnt ORDER BY cnt"
            )
        ).all()
    }
    demo_users = session.execute(
        text("SELECT COUNT(*) FROM users WHERE is_demo_profile = TRUE")
    ).scalar_one()

    return {
        "restaurants_count": restaurants_count,
        "dishes_count": dishes_count,
        "orphan_dishes": orphan_dishes,
        "dishes_per_restaurant_distribution": dishes_per_restaurant_counts,
        "closed_count": len(closed_ids),
        "closed_ids": closed_ids,
        "spice_level_zero_count": spice_zero_count,
        "price_band_distribution": price_bands,
        "duplicate_name_pairs": dup_stats[0],
        "duplicate_extra_rows": int(dup_stats[1]),
        "security_flags_count": len(security_flags),
        "security_flags": security_flags,
        "modified_descriptions": modified_descriptions,
        "demo_users": demo_users,
        "dataset_parity": (
            restaurants_count == len(restaurants_raw)
            and dishes_count == len(dishes_raw)
            and not modified_descriptions
        ),
    }


def main() -> None:
    with SessionLocal() as session:
        report = verify_database(session)
    print(json.dumps(report, indent=2))
    if not report["dataset_parity"] or report["orphan_dishes"] != 0:
        sys.exit(1)
    if report["closed_count"] != 9 or report["security_flags_count"] != 8:
        sys.exit(1)


if __name__ == "__main__":
    main()
