"""Zones, paths and settings."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

DATA_DIR = Path(os.environ.get("PGD_DATA_DIR") or ROOT / "data")
FRONTEND_DIST = ROOT / "frontend" / "dist"
STATIC_DIST = ROOT / "frontend" / "dist-static"  # backend-free build, see static_export.py
LOCAL_TZ = "Europe/Budapest"


def entsoe_token() -> str | None:
    return os.environ.get("ENTSOE_API_TOKEN") or None


def auto_refresh() -> bool:
    return os.environ.get("PGD_AUTO_REFRESH", "1") != "0"


@dataclass(frozen=True)
class Zone:
    code: str
    name: str
    entsoe: str  # entsoe-py area code
    ec_bzn: str  # energy-charts bidding zone (prices)
    ec_country: str  # energy-charts country (generation)
    ec_cbpf_name: str  # name used in energy-charts cross-border flow responses
    lat: float  # schematic position (capital city)
    lon: float


ZONES: dict[str, Zone] = {
    z.code: z
    for z in [
        Zone("HU", "Hungary", "HU", "HU", "hu", "Hungary", 47.50, 19.04),
        Zone("AT", "Austria", "AT", "AT", "at", "Austria", 48.21, 16.37),
        Zone("SK", "Slovakia", "SK", "SK", "sk", "Slovakia", 48.15, 17.11),
        Zone("UA", "Ukraine", "UA", "UA-IPS", "ua", "Ukraine", 48.62, 22.30),
        Zone("RO", "Romania", "RO", "RO", "ro", "Romania", 46.77, 23.59),
        Zone("RS", "Serbia", "RS", "RS", "rs", "Serbia", 44.79, 20.45),
        Zone("HR", "Croatia", "HR", "HR", "hr", "Croatia", 45.81, 15.98),
        Zone("SI", "Slovenia", "SI", "SI", "si", "Slovenia", 46.06, 14.51),
    ]
}
NEIGHBOURS = [c for c in ZONES if c != "HU"]

# Population-weighted points for the Hungarian weather features.
WEATHER_POINTS: dict[str, tuple[float, float, float]] = {
    # name: (lat, lon, weight)
    "budapest": (47.50, 19.04, 0.50),
    "debrecen": (47.53, 21.63, 0.11),
    "szeged": (46.25, 20.15, 0.10),
    "miskolc": (48.10, 20.78, 0.10),
    "pecs": (46.07, 18.23, 0.09),
    "gyor": (47.68, 17.63, 0.10),
}

# Production types counted as renewable when computing renewable share.
RENEWABLE_TYPES = {
    "Solar",
    "Wind onshore",
    "Wind offshore",
    "Hydro Run-of-River",
    "Hydro water reservoir",
    "Biomass",
    "Geothermal",
    "Other renewables",
}

# Backfill start dates.
LOAD_HISTORY_START = "2024-01-01"
MARKET_HISTORY_DAYS = 90
