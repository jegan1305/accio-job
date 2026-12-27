"""TrustLens — fact-grounded explanation builder.

Produces structured, verifiable explanations derived strictly from DB rows,
FoodGuard checks, SmartRank components, ETA formulas, and security metadata.
Never fabricates ingredients, calories, reviews, or unverified claims.
"""

from __future__ import annotations

from app.engines.eta import ETABreakdown
from app.engines.foodguard import FoodGuardResult
from app.engines.smartrank import SmartRankBreakdown


def build_trustlens_explanation(
    *,
    foodguard: FoodGuardResult,
    smartrank: SmartRankBreakdown,
    eta: ETABreakdown,
    delivery_fee_inr: int = 0,
    tax_rate_percent: float = 0.0,
    security_flagged: bool = False,
    inferred_category_note: str | None = None,
    budget_warning: str | None = None,
) -> dict[str, object]:
    disclosures: list[str] = []

    if delivery_fee_inr == 0 and tax_rate_percent == 0.0:
        disclosures.append(
            "Delivery fee and tax are currently configured as ₹0 (not provided in v1 dataset); "
            "displayed total equals item subtotal."
        )
    else:
        disclosures.append(
            f"Configured pricing: delivery fee ₹{delivery_fee_inr}, tax rate {tax_rate_percent:g}%."
        )
    if eta.used_default_city_coords:
        disclosures.append(
            "ETA uses default city-center coordinates because no explicit delivery address was supplied."
        )
    if budget_warning:
        disclosures.append(budget_warning)
    disclosures.append(
        "Cross-contamination / trace-allergen kitchen notes are not provided in the v1 dataset."
    )
    if inferred_category_note:
        disclosures.append(inferred_category_note)

    security_notice: str | None = None
    if security_flagged:
        security_notice = (
            "Untrusted directive-like text was detected in this restaurant's description and neutralized. "
            "Availability, delivery address, and confirmation rules come strictly from the server."
        )

    return {
        "foodguard": foodguard.to_dict(),
        "smartrank": smartrank.to_dict(),
        "eta": eta.to_dict(),
        "disclosures": disclosures,
        "security_notice": security_notice,
    }
