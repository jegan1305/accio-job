"""SmartRank — transparent deterministic ranking engine.

Scores only FoodGuard-approved candidates using normalized [0, 1] sub-scores
scaled to 0..100, with exact duplicate (restaurant_id, name, price) collapsing
and deterministic tie-breaking.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

RANK_PRESETS: dict[str, dict[str, float]] = {
    "balanced": {
        "rating": 0.30,
        "eta": 0.25,
        "value": 0.20,
        "spice_match": 0.15,
        "trust_bonus": 0.10,
    },
    "fastest": {
        "rating": 0.20,
        "eta": 0.50,
        "value": 0.15,
        "spice_match": 0.05,
        "trust_bonus": 0.10,
    },
    "cheapest": {
        "rating": 0.20,
        "eta": 0.15,
        "value": 0.50,
        "spice_match": 0.05,
        "trust_bonus": 0.10,
    },
    "best_rated": {
        "rating": 0.55,
        "eta": 0.15,
        "value": 0.10,
        "spice_match": 0.10,
        "trust_bonus": 0.10,
    },
}


@dataclass(frozen=True)
class SmartRankBreakdown:
    total_score: float
    preset: str
    components: dict[str, float]
    weights: dict[str, float]

    def to_dict(self) -> dict[str, object]:
        return {
            "total_score": self.total_score,
            "preset": self.preset,
            "components": self.components,
            "weights": self.weights,
        }


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def score_dish(
    *,
    dish_rating: float,
    restaurant_rating: float,
    eta_minutes: int,
    price: int,
    spice_level: int,
    security_flagged: bool,
    preset: str = "balanced",
    budget_ceiling: int | None = None,
    eta_ceiling: int = 60,
    target_spice: int | None = None,
) -> SmartRankBreakdown:
    """Compute a deterministic 0..100 SmartRank score and per-factor breakdown."""
    weights = RANK_PRESETS.get(preset, RANK_PRESETS["balanced"])
    active_preset = preset if preset in RANK_PRESETS else "balanced"

    # Linear blended rating (0.65 dish + 0.35 restaurant) mapped from [2.5, 5.0] -> [0, 1]
    blended_rating = 0.65 * float(dish_rating) + 0.35 * float(restaurant_rating)
    rating_norm = _clamp01((blended_rating - 2.5) / 2.5)

    # ETA score: faster is higher, scaled against eta_ceiling (min 15 min)
    eta_ceil = max(15, int(eta_ceiling))
    eta_norm = _clamp01(1.0 - (float(eta_minutes) / float(eta_ceil)))

    # Value score: cheaper relative to budget_ceiling (explicit max_price or saved
    # user default_budget), falling back to ₹750 (above observed dataset max ₹706).
    price_ceil = float(budget_ceiling) if budget_ceiling and budget_ceiling > 0 else 750.0
    value_norm = _clamp01(1.0 - (float(price) / price_ceil))

    # Spice match score: neutral 0.75 when unspecified, exact=1.0 when targeted
    if target_spice is None:
        spice_norm = 0.75
    else:
        spice_norm = _clamp01(1.0 - (abs(int(spice_level) - int(target_spice)) / 5.0))

    # Trust bonus: clean security flag + restaurant rating quality
    trust_base = _clamp01((float(restaurant_rating) - 3.0) / 2.0)
    trust_norm = trust_base if not security_flagged else max(0.0, trust_base - 0.35)

    components = {
        "rating": round(rating_norm * weights["rating"] * 100.0, 2),
        "eta": round(eta_norm * weights["eta"] * 100.0, 2),
        "value": round(value_norm * weights["value"] * 100.0, 2),
        "spice_match": round(spice_norm * weights["spice_match"] * 100.0, 2),
        "trust_bonus": round(trust_norm * weights["trust_bonus"] * 100.0, 2),
    }
    total = round(sum(components.values()), 2)
    return SmartRankBreakdown(
        total_score=total,
        preset=active_preset,
        components=components,
        weights=dict(weights),
    )


def score_restaurant(
    *,
    rating: float,
    price_band: int,
    is_open: bool,
    security_flagged: bool,
    eta_minutes: int | None = None,
) -> float:
    """Compute transparent 0..100 score for restaurant listings."""
    rating_score = _clamp01((float(rating) - 2.5) / 2.5) * 55.0
    open_score = 20.0 if is_open else 0.0
    value_score = _clamp01(1.0 - ((float(price_band) - 1.0) / 3.0)) * 10.0
    eta_score = (
        _clamp01(1.0 - (float(eta_minutes) / 60.0)) * 10.0 if eta_minutes is not None else 5.0
    )
    trust_score = 5.0 if not security_flagged else 0.0
    return round(rating_score + open_score + value_score + eta_score + trust_score, 2)


def deduplicate_ranked_dishes(items: Sequence[dict[str, object]]) -> list[dict[str, object]]:
    """Collapse exact (restaurant_id, name, price) duplicates while keeping best-ranked ID.

    Preserves all rows in PostgreSQL; prevents redundant cards in top-K lists.
    """
    seen: set[tuple[str, str, int]] = set()
    unique: list[dict[str, object]] = []
    for item in items:
        key = (str(item["restaurant_id"]), str(item["name"]), int(item["price"]))
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique
