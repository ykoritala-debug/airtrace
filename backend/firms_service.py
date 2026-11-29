
import os
import time
from io import StringIO
from math import radians, sin, cos, asin, sqrt, atan2, degrees

import pandas as pd
import requests
from dotenv import load_dotenv

load_dotenv()

FIRMS_MAP_KEY = os.getenv("FIRMS_MAP_KEY")

BASE_URL = "https://firms.modaps.eosdis.nasa.gov/api/area/csv"
SOURCE = "VIIRS_NOAA20_NRT"

_cache = {}
CACHE_SECONDS = 1800


# --------------------------------------------------
# DISTANCE AND DIRECTION CALCULATIONS
# --------------------------------------------------

def distance_km(lat1, lon1, lat2, lon2):
    """Calculate distance between two geographic coordinates."""

    lat1, lon1, lat2, lon2 = map(
        radians, [lat1, lon1, lat2, lon2]
    )

    dlat = lat2 - lat1
    dlon = lon2 - lon1

    a = (
        sin(dlat / 2) ** 2
        + cos(lat1) * cos(lat2) * sin(dlon / 2) ** 2
    )

    return 6371 * 2 * asin(sqrt(a))


def bearing_degrees(lat1, lon1, lat2, lon2):
    """Bearing from the monitoring station to the hotspot."""

    lat1, lon1, lat2, lon2 = map(
        radians, [lat1, lon1, lat2, lon2]
    )

    dlon = lon2 - lon1

    y = sin(dlon) * cos(lat2)

    x = (
        cos(lat1) * sin(lat2)
        - sin(lat1) * cos(lat2) * cos(dlon)
    )

    return (degrees(atan2(y, x)) + 360) % 360


def angular_difference(a, b):
    """Smallest difference between two compass directions."""

    return abs((a - b + 180) % 360 - 180)


def assess_wind_relation(hotspot_bearing, wind_dir):
    """
    Open-Meteo wind direction is the direction wind comes FROM.

    A hotspot in that direction from the station is potentially
    upwind. This is a directional screening, not a dispersion model.
    """

    if wind_dir is None:
        return {
            "classification": "unknown",
            "difference_degrees": None,
            "explanation": "Wind direction is unavailable."
        }

    difference = angular_difference(
        hotspot_bearing,
        float(wind_dir)
    )

    if difference <= 45:
        classification = "potentially_upwind"
        explanation = (
            "Hotspot is directionally aligned with the direction "
            "the wind comes from."
        )

    elif difference >= 135:
        classification = "potentially_downwind"
        explanation = (
            "Hotspot is directionally opposite to the direction "
            "the wind comes from."
        )

    else:
        classification = "crosswind"
        explanation = (
            "Hotspot is neither clearly upwind nor downwind "
            "based on the available wind direction."
        )

    return {
        "classification": classification,
        "difference_degrees": round(difference, 1),
        "explanation": explanation
    }


# --------------------------------------------------
# HELPERS
# --------------------------------------------------

def unavailable(message):
    return {
        "status": "unavailable",
        "message": message,
        "count": 0,
        "detections": []
    }


def safe_float(value):
    try:
        if pd.isna(value):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def safe_time(value):
    try:
        return str(int(float(value))).zfill(4)
    except (TypeError, ValueError):
        return str(value).zfill(4)


# --------------------------------------------------
# NASA FIRMS API
# --------------------------------------------------

def fetch_firms_csv(bbox, days):
    """Fetch and parse a NASA FIRMS CSV response."""

    if not FIRMS_MAP_KEY:
        raise ValueError(
            "NASA FIRMS MAP_KEY is missing from .env"
        )

    if not 1 <= days <= 5:
        raise ValueError(
            "NASA FIRMS supports a day range from 1 to 5."
        )

    url = (
        f"{BASE_URL}/{FIRMS_MAP_KEY}/"
        f"{SOURCE}/{bbox}/{days}"
    )

    response = requests.get(url, timeout=60)
    response.raise_for_status()

    if not response.text.strip():
        return pd.DataFrame()

    df = pd.read_csv(StringIO(response.text))

    if df.empty:
        return df

    required = {"latitude", "longitude"}

    if not required.issubset(df.columns):
        raise ValueError(
            "NASA FIRMS returned an unexpected CSV response."
        )

    return df


# --------------------------------------------------
# FORMAT INDIVIDUAL DETECTIONS
# --------------------------------------------------

def format_detections(
    df,
    reference=None,
    wind_dir=None
):
    """Convert NASA CSV rows into detailed JSON detections."""

    detections = []

    for _, row in df.iterrows():

        lat = safe_float(row.get("latitude"))
        lon = safe_float(row.get("longitude"))

        if lat is None or lon is None:
            continue

        item = {
            "latitude": lat,
            "longitude": lon,
            "date": str(row.get("acq_date", "")),
            "time_utc": safe_time(row.get("acq_time", "")),
            "satellite": str(row.get("satellite", "")),
            "confidence": str(
                row.get("confidence", "unknown")
            ),
            "frp": safe_float(row.get("frp")),
            "daynight": str(row.get("daynight", ""))
        }

        if reference is not None:

            distance = distance_km(
                reference[0],
                reference[1],
                lat,
                lon
            )

            bearing = bearing_degrees(
                reference[0],
                reference[1],
                lat,
                lon
            )

            item["distance_km"] = round(distance, 2)
            item["bearing_degrees"] = round(bearing, 1)

            item["wind_relation"] = assess_wind_relation(
                bearing,
                wind_dir
            )

        detections.append(item)

    if reference is not None:
        detections.sort(
            key=lambda x: x["distance_km"]
        )

    return detections


# --------------------------------------------------
# NEARBY HOTSPOTS FOR A MONITORING STATION
# --------------------------------------------------

def nearby_fires(
    lat,
    lon,
    radius_km=50,
    days=1,
    wind_dir=None
):
    """Fetch and investigate detections near one station."""

    cache_key = (
        "nearby",
        round(lat, 3),
        round(lon, 3),
        radius_km,
        days,
        round(float(wind_dir), 1)
        if wind_dir is not None else None,
        SOURCE
    )

    cached = _cache.get(cache_key)

    if (
        cached
        and time.time() - cached["time"] < CACHE_SECONDS
    ):
        return cached["data"]

    try:
        lat_delta = radius_km / 111

        lon_delta = radius_km / (
            111 * max(abs(cos(radians(lat))), 0.01)
        )

        bbox = (
            f"{lon - lon_delta},"
            f"{lat - lat_delta},"
            f"{lon + lon_delta},"
            f"{lat + lat_delta}"
        )

        df = fetch_firms_csv(bbox, days)

        if df.empty:
            detections = []

        else:
            detections = format_detections(
                df,
                reference=(lat, lon),
                wind_dir=wind_dir
            )

            detections = [
                item
                for item in detections
                if item["distance_km"] <= radius_km
            ]

        upwind_count = sum(
            1 for item in detections
            if item.get("wind_relation", {}).get(
                "classification"
            ) == "potentially_upwind"
        )

        result = {
            "status": "success",
            "source": SOURCE,
            "station": {
                "latitude": lat,
                "longitude": lon
            },
            "radius_km": radius_km,
            "days_checked": days,
            "wind_direction_degrees": wind_dir,
            "count": len(detections),
            "potentially_upwind_count": upwind_count,
            "detections": detections,
            "interpretation": (
                "Satellite detections are potential fire indicators. "
                "Upwind alignment is a directional screening result, "
                "not proof of smoke transport or pollution causation."
            )
        }

        _cache[cache_key] = {
            "time": time.time(),
            "data": result
        }

        return result

    except Exception as e:
        return unavailable(str(e))


# --------------------------------------------------
# INDIA-WIDE NASA FIRMS HOTSPOTS
# --------------------------------------------------

def fires_in_area(west, south, east, north, days=3):
    """Fetch NASA VIIRS detections across a geographic bounding box."""

    cache_key = (
        "area",
        west,
        south,
        east,
        north,
        days,
        SOURCE
    )

    cached = _cache.get(cache_key)

    if (
        cached
        and time.time() - cached["time"] < CACHE_SECONDS
    ):
        return cached["data"]

    try:
        bbox = f"{west},{south},{east},{north}"

        df = fetch_firms_csv(bbox, days)

        detections = (
            format_detections(df)
            if not df.empty
            else []
        )

        result = {
            "status": "success",
            "source": SOURCE,
            "area_name": "India-region bounding box",
            "area": {
                "west": west,
                "south": south,
                "east": east,
                "north": north
            },
            "days_checked": days,
            "count": len(detections),
            "detections": detections,
            "interpretation": (
                "These are satellite thermal anomaly detections "
                "within the requested rectangular bounding box. "
                "They do not independently confirm fires or identify "
                "the source of air pollution."
            )
        }

        _cache[cache_key] = {
            "time": time.time(),
            "data": result
        }

        return result

    except Exception as e:
        return unavailable(str(e))
