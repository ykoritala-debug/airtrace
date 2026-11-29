
"""
AIRTRACE AI — GEOSPATIAL INTELLIGENCE
Uses OpenStreetMap data through the Overpass API.
"""

import math
import time
import requests

OVERPASS_URL = "https://overpass-api.de/api/interpreter"

_cache = {}
CACHE_SECONDS = 1800


def distance_km(lat1, lon1, lat2, lon2):
    """Calculate straight-line distance between two coordinates."""

    radius = 6371

    p1 = math.radians(lat1)
    p2 = math.radians(lat2)

    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)

    a = (
        math.sin(dp / 2) ** 2
        + math.cos(p1)
        * math.cos(p2)
        * math.sin(dl / 2) ** 2
    )

    return radius * 2 * math.atan2(
        math.sqrt(a),
        math.sqrt(1 - a)
    )


def classify(tags):

    if tags.get("highway") in {
        "motorway", "trunk", "primary",
        "secondary", "tertiary"
    }:
        return "major_road"

    if tags.get("landuse") == "industrial":
        return "industrial"

    if (
        tags.get("landuse") == "construction"
        or tags.get("construction")
    ):
        return "construction"

    if tags.get("amenity") == "school":
        return "school"

    if tags.get("amenity") == "hospital":
        return "hospital"

    return "other"


def get_coordinates(element):

    # Nodes have direct coordinates.
    if "lat" in element and "lon" in element:
        return element["lat"], element["lon"]

    # Ways and relations generally return a center.
    center = element.get("center", {})

    if "lat" in center and "lon" in center:
        return center["lat"], center["lon"]

    return None, None


def nearby_features(lat, lon, radius_km=5):

    radius_km = max(0.5, min(float(radius_km), 10))

    cache_key = (
        round(float(lat), 4),
        round(float(lon), 4),
        round(radius_km, 1)
    )

    cached = _cache.get(cache_key)

    if cached and time.time() - cached["time"] < CACHE_SECONDS:
        return cached["data"]

    radius_m = int(radius_km * 1000)

    query = f"""
    [out:json][timeout:25];

    (
      nwr(around:{radius_m},{lat},{lon})
        [highway~"^(motorway|trunk|primary|secondary|tertiary)$"];

      nwr(around:{radius_m},{lat},{lon})
        [landuse=industrial];

      nwr(around:{radius_m},{lat},{lon})
        [landuse=construction];

      nwr(around:{radius_m},{lat},{lon})
        [construction];

      nwr(around:{radius_m},{lat},{lon})
        [amenity=school];

      nwr(around:{radius_m},{lat},{lon})
        [amenity=hospital];
    );

    out center tags;
    """

    response = requests.post(
        OVERPASS_URL,
        data={"data": query},
        headers={
            "User-Agent": "AirTraceAI/1.0"
        },
        timeout=40
    )

    response.raise_for_status()

    elements = response.json().get("elements", [])

    features = []
    seen = set()

    for element in elements:

        tags = element.get("tags", {})

        feature_type = classify(tags)

        if feature_type == "other":
            continue

        feature_lat, feature_lon = get_coordinates(element)

        if feature_lat is None or feature_lon is None:
            continue

        distance = distance_km(
            lat,
            lon,
            feature_lat,
            feature_lon
        )

        key = (
            element.get("type"),
            element.get("id")
        )

        if key in seen:
            continue

        seen.add(key)

        name = (
            tags.get("name")
            or tags.get("name:en")
            or feature_type.replace("_", " ").title()
        )

        features.append({
            "id": f"{key[0]}-{key[1]}",
            "name": name,
            "type": feature_type,
            "lat": feature_lat,
            "lon": feature_lon,
            "distance_km": round(distance, 2),
            "osm_type": key[0],
            "osm_id": key[1]
        })

    features.sort(
        key=lambda item: item["distance_km"]
    )

    counts = {}

    for feature in features:
        feature_type = feature["type"]

        counts[feature_type] = (
            counts.get(feature_type, 0) + 1
        )

    result = {
        "status": "success",
        "center": {
            "lat": lat,
            "lon": lon
        },
        "radius_km": radius_km,
        "count": len(features),
        "counts": counts,
        "features": features,
        "source": "OpenStreetMap / Overpass API",
        "interpretation": (
            "Mapped geographical features are investigation "
            "context, not proof of pollution sources."
        )
    }

    _cache[cache_key] = {
        "time": time.time(),
        "data": result
    }

    return result
