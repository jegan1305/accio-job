"""Server-side delivery ETA engine.

Implements dataset README rule:
    ETA = max(prep_minutes) + travel_minutes + handoff_buffer_minutes
where travel time is derived from Haversine distance between restaurant (lat, lng)
and delivery address (lat, lng) at a configurable urban average speed.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

EARTH_RADIUS_KM = 6371.0

# Canonical city-center fallback coordinates used ONLY when a request omits
# an explicit delivery address/lat/lng (disclosed transparently in TrustLens).
CITY_DEFAULT_COORDS: dict[str, tuple[float, float]] = {
    "Bengaluru": (12.9756, 77.6066),
    "Mumbai": (19.0596, 72.8295),
    "Delhi": (28.6315, 77.2167),
    "Hyderabad": (17.4126, 78.4482),
    "Chennai": (13.0418, 80.2341),
    "Pune": (18.5308, 73.8475),
}


@dataclass(frozen=True)
class ETABreakdown:
    prep_minutes: int
    distance_km: float
    travel_minutes: int
    buffer_minutes: int
    total_minutes: int
    speed_kmh: float
    used_default_city_coords: bool = False

    def to_dict(self) -> dict[str, object]:
        return {
            "prep_minutes": self.prep_minutes,
            "distance_km": self.distance_km,
            "travel_minutes": self.travel_minutes,
            "buffer_minutes": self.buffer_minutes,
            "total_minutes": self.total_minutes,
            "speed_kmh": self.speed_kmh,
            "used_default_city_coords": self.used_default_city_coords,
        }


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Return great-circle distance in kilometers between two WGS84 coordinates."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)
    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return EARTH_RADIUS_KM * c


def calculate_eta(
    *,
    restaurant_lat: float,
    restaurant_lng: float,
    dest_lat: float,
    dest_lng: float,
    prep_minutes: int,
    avg_speed_kmh: float = 22.0,
    buffer_minutes: int = 5,
    used_default_city_coords: bool = False,
) -> ETABreakdown:
    """Compute transparent server-side delivery ETA breakdown."""
    if prep_minutes <= 0:
        raise ValueError("prep_minutes must be positive")
    if avg_speed_kmh <= 0:
        raise ValueError("avg_speed_kmh must be positive")
    if buffer_minutes < 0:
        raise ValueError("buffer_minutes cannot be negative")

    raw_km = haversine_km(restaurant_lat, restaurant_lng, dest_lat, dest_lng)
    distance_km = round(raw_km, 2)
    travel_minutes = math.ceil((raw_km / avg_speed_kmh) * 60.0) if raw_km > 0 else 0
    total_minutes = int(prep_minutes) + int(travel_minutes) + int(buffer_minutes)
    return ETABreakdown(
        prep_minutes=int(prep_minutes),
        distance_km=distance_km,
        travel_minutes=int(travel_minutes),
        buffer_minutes=int(buffer_minutes),
        total_minutes=total_minutes,
        speed_kmh=float(avg_speed_kmh),
        used_default_city_coords=used_default_city_coords,
    )
