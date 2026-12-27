"""FoodGuard — 100% deterministic safety engine.

All safety decisions (diet, allergens, restaurant open status, budget, ETA,
and high-value confirmation thresholds) are enforced deterministically here.
Never delegated to an LLM.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class FoodGuardViolation:
    code: str
    message: str
    field: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {"code": self.code, "message": self.message, "field": self.field}


@dataclass(frozen=True)
class FoodGuardResult:
    passed: bool
    checks_passed: list[str] = field(default_factory=list)
    violations: list[FoodGuardViolation] = field(default_factory=list)
    requires_high_value_reconfirm: bool = False

    def to_dict(self) -> dict[str, object]:
        return {
            "passed": self.passed,
            "checks_passed": self.checks_passed,
            "violations": [v.to_dict() for v in self.violations],
            "requires_high_value_reconfirm": self.requires_high_value_reconfirm,
        }


def normalize_allergens(allergens: list[str] | tuple[str, ...] | set[str] | None) -> set[str]:
    if not allergens:
        return set()
    return {a.strip().lower() for a in allergens if a and a.strip()}


_DIET_ALIASES: dict[str, str] = {
    "eggetarian": "egg",
}

_DIET_STRICTNESS: dict[str, int] = {
    "jain": 3,
    "veg": 2,
    "egg": 1,
    "nonveg": 0,
}


def normalize_diet(diet: str) -> str:
    """Normalize external diet labels to internal canonical codes.

    Maps 'eggetarian' -> 'egg'; preserves 'veg', 'egg', 'nonveg', 'jain'.
    """
    cleaned = diet.strip().lower()
    return _DIET_ALIASES.get(cleaned, cleaned)


def strictest_diet(*diets: str | None) -> str:
    """Return the strictest dietary restriction among provided values.

    Prevents authenticated users from weakening their saved profile diet
    restriction (e.g. a 'veg' or 'jain' user passing ?diet=nonveg).
    """
    candidates = [normalize_diet(d) for d in diets if d and d.strip()]
    if not candidates:
        return "nonveg"
    return max(candidates, key=lambda d: _DIET_STRICTNESS.get(d, 3))


def is_diet_compatible(*, user_diet: str, veg_type: str, jain_friendly: bool) -> bool:
    """Strict dietary compatibility matrix.

    - jain: requires veg_type == 'veg' AND jain_friendly == True
    - veg: requires veg_type == 'veg'
    - egg / eggetarian: allows 'veg' and 'egg'
    - nonveg: allows 'veg', 'egg', and 'nonveg'
    """
    diet = normalize_diet(user_diet)
    vt = veg_type.strip().lower()
    if diet == "jain":
        return vt == "veg" and bool(jain_friendly)
    if diet == "veg":
        return vt == "veg"
    if diet == "egg":
        return vt in {"veg", "egg"}
    if diet == "nonveg":
        return vt in {"veg", "egg", "nonveg"}
    return False


def evaluate_dish_safety(
    *,
    dish_veg_type: str,
    dish_jain_friendly: bool,
    dish_allergens: list[str] | tuple[str, ...],
    dish_price: int,
    restaurant_is_open: bool,
    restaurant_name: str,
    user_diet: str,
    user_allergens: list[str] | tuple[str, ...] | set[str] | None,
    extra_excluded_allergens: list[str] | tuple[str, ...] | set[str] | None = None,
    quantity: int = 1,
    max_total: int | None = None,
    eta_minutes: int | None = None,
    max_eta_minutes: int | None = None,
    high_value_threshold_inr: int = 2000,
) -> FoodGuardResult:
    """Evaluate all deterministic safety gates for a dish/order candidate."""
    checks_passed: list[str] = []
    violations: list[FoodGuardViolation] = []

    # 1. Closed restaurant hard gate
    if not restaurant_is_open:
        violations.append(
            FoodGuardViolation(
                code="RESTAURANT_CLOSED",
                message=f"Restaurant '{restaurant_name}' is currently closed and cannot accept orders.",
                field="is_open",
            )
        )
    else:
        checks_passed.append("restaurant_open")

    canonical_diet = normalize_diet(user_diet)
    # 2. Diet compatibility gate
    if not is_diet_compatible(
        user_diet=canonical_diet,
        veg_type=dish_veg_type,
        jain_friendly=dish_jain_friendly,
    ):
        violations.append(
            FoodGuardViolation(
                code="DIET_VIOLATION",
                message=(
                    f"Dish (veg_type='{dish_veg_type}', jain_friendly={dish_jain_friendly}) "
                    f"violates diet '{canonical_diet}'."
                ),
                field="diet",
            )
        )
    else:
        checks_passed.append(f"diet_ok:{canonical_diet}")

    # 3. Zero-tolerance allergen intersection gate
    blocked = normalize_allergens(user_allergens) | normalize_allergens(extra_excluded_allergens)
    present = normalize_allergens(dish_allergens)
    overlap = sorted(blocked & present)
    if overlap:
        violations.append(
            FoodGuardViolation(
                code="ALLERGEN_VIOLATION",
                message=f"Dish contains restricted allergen(s): {', '.join(overlap)}.",
                field="allergens",
            )
        )
    else:
        if blocked:
            checks_passed.append(f"allergen_free:{','.join(sorted(blocked))}")
        else:
            checks_passed.append("allergen_check_none_configured")

    # 4. Budget / max_total gate (when specified)
    line_total = int(dish_price) * int(quantity)
    if max_total is not None:
        if line_total > max_total:
            violations.append(
                FoodGuardViolation(
                    code="BUDGET_EXCEEDED",
                    message=f"Total ₹{line_total} exceeds maximum ₹{max_total}.",
                    field="price",
                )
            )
        else:
            checks_passed.append(f"within_budget:{line_total}<={max_total}")

    # 5. ETA ceiling gate (when specified)
    if max_eta_minutes is not None and eta_minutes is not None:
        if eta_minutes > max_eta_minutes:
            violations.append(
                FoodGuardViolation(
                    code="ETA_EXCEEDED",
                    message=f"Estimated delivery {eta_minutes} min exceeds limit {max_eta_minutes} min.",
                    field="eta_minutes",
                )
            )
        else:
            checks_passed.append(f"within_eta:{eta_minutes}<={max_eta_minutes}")

    requires_reconfirm = line_total > high_value_threshold_inr
    return FoodGuardResult(
        passed=len(violations) == 0,
        checks_passed=checks_passed,
        violations=violations,
        requires_high_value_reconfirm=requires_reconfirm,
    )


def requires_high_value_reconfirm(total_amount: int, threshold_inr: int = 2000) -> bool:
    """Orders strictly above ₹2,000 require a second explicit user confirmation."""
    return int(total_amount) > int(threshold_inr)
