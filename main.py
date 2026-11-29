
"""Run using: uvicorn main:app --reload"""

import os
from dotenv import load_dotenv

load_dotenv()

import requests
import numpy as np
import pandas as pd

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import data
import analysis as an

from backend import firms_service
from backend import geospatial_service


# ==================================================
# CONFIGURATION
# ==================================================

load_dotenv()

TOMTOM_API_KEY = os.getenv("TOMTOM_API_KEY")
TOMTOM_BASE_URL = "https://api.tomtom.com"

app = FastAPI(
    title="AIRTRACE AI - India",
    version="0.2.0"
)


# ==================================================
# AQI CALCULATION
# ==================================================

CATS = [
    (50, "Good", "#2E9E5B"),
    (100, "Satisfactory", "#8DB43E"),
    (200, "Moderate", "#E3B02E"),
    (300, "Poor", "#E07B2E"),
    (400, "Very poor", "#C93C3C"),
    (500, "Severe", "#7A2A52")
]


def calculate_aqi(pm25):
    """PM2.5 sub-index using the CPCB breakpoints shared with analysis.py."""

    if pm25 is None:
        return None

    try:
        value = float(pm25)
    except (ValueError, TypeError):
        return None

    if value != value or value < 0:
        return None

    return round(float(np.interp(value, an.BP["pm25"], an.SB)))


def calculate_station_aqi(readings):
    """CPCB-style AQI: the highest sub-index among measured pollutants.

    Returns (aqi, dominant_pollutant, basis_text).
    """

    subs = {}

    for pollutant in an.BP:

        value = readings.get(pollutant)

        if value is None:
            continue

        try:
            value = float(value)
        except (TypeError, ValueError):
            continue

        if value != value or value < 0:
            continue

        subs[pollutant] = float(
            np.interp(value, an.BP[pollutant], an.SB)
        )

    if not subs:
        return None, None, "No valid pollutant readings"

    dominant = max(subs, key=subs.get)

    names = ", ".join(
        p.upper().replace("PM25", "PM2.5") for p in subs
    )

    basis = (
        "PM2.5 only"
        if list(subs) == ["pm25"]
        else f"Highest sub-index of {len(subs)} pollutants ({names})"
    )

    return round(subs[dominant]), dominant, basis


def category_for_aqi(aqi):

    if aqi is None:
        return "Unavailable", "#64748b"

    for limit, name, color in CATS:

        if aqi <= limit:
            return name, color

    return "Severe", "#7A2A52"


def data_type_for_timestamp(timestamp):

    if timestamp is None:
        return "historical"

    try:

        ts = pd.Timestamp(timestamp)

        if ts.tzinfo is None:
            ts = ts.tz_localize("UTC")

        age = (
            pd.Timestamp.now(tz="UTC") - ts
        ).total_seconds()

        if age <= 3600:
            return "live"

        if age <= 86400:
            return "last available"

        return "historical"

    except Exception:
        return "historical"


# ==================================================
# COMMON HELPERS
# ==================================================

def guard(func, *args, **kwargs):

    try:
        return func(*args, **kwargs)

    except Exception as exc:

        print(
            f"Error in {func.__name__}: {exc}"
        )

        return None


def get_location_coordinates(location):

    coordinates = location.get("coordinates") or {}

    return (
        coordinates.get("latitude"),
        coordinates.get("longitude")
    )


def safe_timestamp(value):

    try:
        return pd.Timestamp(value).isoformat()

    except Exception:
        return None


# ==================================================
# TOMTOM REQUEST HELPER
# ==================================================

def tomtom_request(url, params=None):

    if not TOMTOM_API_KEY:

        raise HTTPException(
            status_code=500,
            detail="TOMTOM_API_KEY is missing from .env"
        )

    request_params = dict(params or {})

    request_params["key"] = TOMTOM_API_KEY

    try:

        response = requests.get(
            url,
            params=request_params,
            timeout=20
        )

        response.raise_for_status()

        return response.json()

    except requests.RequestException as exc:

        raise HTTPException(
            status_code=502,
            detail=f"TomTom request failed: {exc}"
        )


# ==================================================
# TOMTOM LIVE TRAFFIC FLOW
# ==================================================

def get_traffic_flow(lat, lon):

    url = (
        f"{TOMTOM_BASE_URL}/traffic/services/4/"
        "flowSegmentData/absolute/10/json"
    )

    try:

        result = tomtom_request(
            url,
            {
                "point": f"{lat},{lon}",
                "unit": "kmph"
            }
        )

        flow = result.get(
            "flowSegmentData",
            {}
        )

        current_speed = flow.get("currentSpeed")
        free_speed = flow.get("freeFlowSpeed")

        if current_speed is None or free_speed is None:

            return {
                "status": "unavailable",
                "reason": "Traffic speed data unavailable"
            }

        if free_speed <= 0:
            congestion = 0

        else:

            congestion = (
                (free_speed - current_speed)
                / free_speed
            ) * 100

        congestion = max(
            0,
            min(100, congestion)
        )

        if congestion < 20:
            level = "Low"

        elif congestion < 50:
            level = "Moderate"

        else:
            level = "High"

        return {
            "status": "success",
            "current_speed_kmph": current_speed,
            "free_flow_speed_kmph": free_speed,
            "congestion_percent": round(congestion, 2),
            "congestion_level": level,
            "road_class": flow.get("frc"),
            "confidence": flow.get("confidence"),
            "road_closure": flow.get("roadClosure")
        }

    except Exception as exc:

        print("TomTom traffic error:", exc)

        return {
            "status": "unavailable",
            "reason": "TomTom traffic data could not be retrieved"
        }


def clean(value):
    """Make a structure JSON-safe: NaN/inf -> None, numpy -> python."""

    if isinstance(value, dict):
        return {k: clean(v) for k, v in value.items()}

    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]

    if isinstance(value, (np.floating, float)):
        value = float(value)
        return value if np.isfinite(value) else None

    if isinstance(value, np.integer):
        return int(value)

    if isinstance(value, np.bool_):
        return bool(value)

    return value


def build_alerts(
    aqi, category, dominant, anomaly, forecast,
    fires, traffic, top_source, data_type
):
    """Plain-language alerts derived only from the data returned."""

    alerts = []

    if aqi is not None and aqi > 200:
        who = (
            "Everyone should limit outdoor activity."
            if aqi > 300
            else "Sensitive groups should avoid outdoor exertion."
        )
        alerts.append(
            f"AQI {aqi} ({category}); main pollutant "
            f"{(dominant or 'unknown').upper().replace('PM25', 'PM2.5')}. "
            + who
        )

    if anomaly and anomaly.get("abnormal"):
        alerts.append(
            "Abnormal spike: PM2.5 is far above this station's usual "
            "level for this hour. Authorities may wish to inspect."
        )

    points = (forecast or {}).get("points") or []
    metrics = (forecast or {}).get("metrics") or []

    for point, metric in zip(points, metrics):

        if (
            point.get("aqi", 0) > 300
            and metric.get("beats_baseline")
        ):
            alerts.append(
                f"Forecast: AQI may reach about {point['aqi']} "
                f"within {point['days']} day(s)."
            )
            break

    upwind = int((fires or {}).get("potentially_upwind_count") or 0)

    if upwind:
        alerts.append(
            f"{upwind} satellite fire detection(s) lie upwind within "
            "50 km. This is a screening signal, not confirmed smoke."
        )

    if (
        (traffic or {}).get("status") == "success"
        and traffic.get("congestion_level") == "High"
    ):
        alerts.append(
            "Heavy road congestion near the station "
            f"({traffic.get('congestion_percent')}%)."
        )

    if data_type == "historical":
        alerts.append(
            "Station data is more than 24 hours old; "
            "treat readings with caution."
        )

    return alerts


# ==================================================
# STATION LIST
# ==================================================

@app.get("/api/stations")
def get_stations():

    try:

        locations = data.india_locations()
        latest = data.latest_pm25()

    except Exception as exc:

        print("OpenAQ station error:", exc)

        raise HTTPException(
            status_code=503,
            detail=str(exc)
        )

    stations = []

    for location_id, location in locations.items():

        lat, lon = get_location_coordinates(location)

        if lat is None or lon is None:
            continue

        latest_reading = latest.get(location_id)

        if latest_reading:

            pm25, timestamp = latest_reading

            aqi = calculate_aqi(pm25)

            data_type = data_type_for_timestamp(
                timestamp
            )

        else:

            aqi = None
            timestamp = None
            data_type = "historical"

        category, color = category_for_aqi(aqi)

        stations.append({

            "id": location_id,

            "name": location.get(
                "name",
                "Unnamed station"
            ),

            "lat": lat,
            "lon": lon,

            "aqi": (
                aqi if aqi is not None else "N/A"
            ),

            "category": category,
            "color": color,

            "data_type": data_type,

            "time": safe_timestamp(timestamp)
        })

    return stations


# ==================================================
# NASA FIRMS AREA HOTSPOTS
# ==================================================

@app.get("/api/fires")
def get_fires(
    west: float = 68.1,
    south: float = 6.5,
    east: float = 97.4,
    north: float = 37.6,
    days: int = 3
):

    if not 1 <= days <= 5:

        raise HTTPException(
            status_code=400,
            detail="Days must be between 1 and 5"
        )

    return firms_service.fires_in_area(
        west=west,
        south=south,
        east=east,
        north=north,
        days=days
    )


# ==================================================
# OPENSTREETMAP GEOSPATIAL INTELLIGENCE
# ==================================================

@app.get("/api/geospatial/{sid}")
def get_geospatial(
    sid: int,
    radius_km: float = 5
):

    if not 0.5 <= radius_km <= 10:

        raise HTTPException(
            status_code=400,
            detail="Radius must be between 0.5 and 10 km"
        )

    locations = guard(
        data.india_locations
    )

    if locations is None or sid not in locations:

        raise HTTPException(
            status_code=404,
            detail="Station not found"
        )

    location = locations[sid]

    lat, lon = get_location_coordinates(
        location
    )

    if lat is None or lon is None:

        raise HTTPException(
            status_code=404,
            detail="Station coordinates unavailable"
        )

    try:

        result = geospatial_service.nearby_features(
            lat,
            lon,
            radius_km=radius_km
        )

        return result

    except requests.RequestException as exc:

        print("OpenStreetMap error:", exc)

        raise HTTPException(
            status_code=502,
            detail="Geographical data service is temporarily unavailable"
        )

    except Exception as exc:

        print("Geospatial error:", exc)

        raise HTTPException(
            status_code=500,
            detail="Could not retrieve geographical features"
        )


# ==================================================
# STATION INVESTIGATION
# ==================================================

@app.get("/api/station/{sid}")
def get_station(sid: int):

    # ----------------------------------------------
    # FIND STATION
    # ----------------------------------------------

    locations = guard(
        data.india_locations
    )

    if locations is None or sid not in locations:

        raise HTTPException(
            status_code=404,
            detail="Station not found"
        )

    location = locations[sid]

    lat, lon = get_location_coordinates(
        location
    )

    if lat is None or lon is None:

        raise HTTPException(
            status_code=404,
            detail="Station coordinates unavailable"
        )

    # ----------------------------------------------
    # OPENAQ HISTORY
    # ----------------------------------------------

    history_df = guard(
        data.history,
        sid,
        days=21
    )

    if history_df is None:
        history_df = pd.DataFrame()

    # ----------------------------------------------
    # WEATHER
    # ----------------------------------------------

    weather_df = guard(
        data.weather,
        lat,
        lon
    )

    if weather_df is None:
        weather_df = pd.DataFrame()

    wind_speed = None
    wind_dir = None
    temperature = None
    humidity = None

    if not weather_df.empty:

        now_utc = pd.Timestamp.now(tz="UTC").tz_localize(None)

        past = weather_df[weather_df.index <= now_utc]

        latest_weather = (
            past.iloc[-1] if not past.empty else weather_df.iloc[0]
        )

        wind_speed = latest_weather.get("wind_speed")
        wind_dir = latest_weather.get("wind_dir")

        temperature = latest_weather.get("temp")
        humidity = latest_weather.get("humidity")

    # ----------------------------------------------
    # PREPARE ANALYSIS DATA
    # ----------------------------------------------

    df = guard(
        an.prepare,
        history_df,
        weather_df
    )

    if df is None:
        df = pd.DataFrame()

    # ----------------------------------------------
    # LATEST POLLUTANT READINGS
    # ----------------------------------------------

    readings = {}
    measured = []

    if not history_df.empty:

        for pollutant in [
            "pm25",
            "pm10",
            "no2",
            "so2",
            "co"
        ]:

            if pollutant not in history_df.columns:
                continue

            series = history_df[pollutant].dropna()

            if series.empty:
                continue

            readings[pollutant] = round(
                float(series.iloc[-1]),
                2
            )

            measured.append(pollutant)

    # ----------------------------------------------
    # LATEST PM2.5 READING
    # ----------------------------------------------

    latest = guard(
        data.latest_pm25
    )

    station_timestamp = None

    if latest and sid in latest:

        latest_pm25, station_timestamp = latest[sid]

        # Use the dedicated latest PM2.5 reading
        # if history does not contain PM2.5.

        if "pm25" not in readings:

            readings["pm25"] = round(
                float(latest_pm25),
                2
            )

            if "pm25" not in measured:
                measured.append("pm25")

    # ----------------------------------------------
    # AQI
    # ----------------------------------------------

    aqi, dominant, aqi_basis = calculate_station_aqi(readings)

    category, color = category_for_aqi(aqi)

    # ----------------------------------------------
    # HISTORY GRAPH
    # ----------------------------------------------

    history_points = []

    if (
        not history_df.empty
        and "pm25" in history_df.columns
    ):

        for timestamp, row in history_df.iterrows():

            value = row.get("pm25")

            if pd.isna(value):
                continue

            point_aqi = calculate_aqi(value)

            if point_aqi is not None:

                history_points.append({

                    "t": pd.Timestamp(
                        timestamp
                    ).isoformat(),

                    "aqi": point_aqi
                })

    # ----------------------------------------------
    # TOMTOM TRAFFIC
    # ----------------------------------------------

    traffic = get_traffic_flow(
        lat,
        lon
    )

    # ----------------------------------------------
    # NASA FIRMS NEARBY HOTSPOTS
    # ----------------------------------------------

    fires = guard(
        firms_service.nearby_fires,
        lat,
        lon,
        radius_km=50,
        days=1,
        wind_dir=wind_dir
    )

    if fires is None:

        fires = {
            "status": "unavailable",
            "message": "NASA FIRMS data unavailable",
            "count": 0,
            "detections": []
        }

    else:

        fires.setdefault("status", "success")

        fires.setdefault(
            "message",
            ""
        )

        fires.setdefault(
            "interpretation",
            (
                "Thermal detections are potential fire "
                "evidence, not confirmation of a "
                "pollution source."
            )
        )

    # ----------------------------------------------
    # SOURCE EVIDENCE
    # ----------------------------------------------

    evidence = []
    weights = {}

    if not df.empty:

        try:

            evidence, weights = an.evidence(
                df,
                fires,
                traffic
            )

        except Exception as exc:

            print(
                "Source evidence error:",
                exc
            )

    # ----------------------------------------------
    # ANOMALY DETECTION
    # ----------------------------------------------

    anomaly = None

    if not df.empty:

        anomaly = guard(
            an.anomaly,
            df
        )

    # ----------------------------------------------
    # AQI FORECAST
    # ----------------------------------------------

    forecast = None

    if not df.empty:

        forecast = guard(
            an.forecast,
            df
        )

    if forecast is None:

        forecast = {
            "error": "Unable to generate forecast",
            "now": aqi or 0,
            "points": [],
            "metrics": []
        }

    # ----------------------------------------------
    # AUTHORITY RECOMMENDATION
    # ----------------------------------------------

    top_source = (
        max(
            weights,
            key=weights.get
        )
        if weights and max(weights.values()) > 0
        else None
    )

    authority = (
        an.ACTION.get(
            top_source,
            "Continue monitoring"
        )
        if top_source
        else "Continue monitoring"
    )

    # ----------------------------------------------
    # HEALTH MESSAGE
    # ----------------------------------------------

    health = (
        an.HEALTH.get(category, "Follow local air-quality guidance.")
        if aqi is not None
        else (
            "Current AQI is unavailable because "
            "no valid pollutant reading was found."
        )
    )

    # ----------------------------------------------
    # ALERTS
    # ----------------------------------------------

    alerts = build_alerts(
        aqi=aqi,
        category=category,
        dominant=dominant,
        anomaly=anomaly,
        forecast=forecast,
        fires=fires,
        traffic=traffic,
        top_source=top_source,
        data_type=data_type_for_timestamp(station_timestamp)
    )

    # ----------------------------------------------
    # FINAL RESPONSE
    # ----------------------------------------------

    return clean({

        "id": sid,

        "name": location.get(
            "name",
            "Unnamed station"
        ),

        "lat": lat,
        "lon": lon,

        "aqi": (
            aqi if aqi is not None else "N/A"
        ),

        "category": category,
        "color": color,

        "data_type": data_type_for_timestamp(
            station_timestamp
        ),

        "time": (
            safe_timestamp(station_timestamp)
            or pd.Timestamp.now(
                tz="UTC"
            ).isoformat()
        ),

        "readings": readings,
        "measured": measured,

        "wind": {
            "speed": (
                wind_speed
                if wind_speed is not None
                else "N/A"
            ),

            "dir": (
                wind_dir
                if wind_dir is not None
                else "N/A"
            )
        },

        "weather": {
            "temperature": temperature,
            "humidity": humidity,
            "wind_speed": wind_speed,
            "wind_direction": wind_dir
        },

        "history": history_points,

        "anomaly": anomaly,
        "forecast": forecast,

        "traffic": traffic,
        "fires": fires,

        "evidence": evidence,
        "weights": weights,

        "alerts": alerts,

        "aqi_basis": aqi_basis,
        "dominant_pollutant": dominant,

        "health": health,
        "authority": authority
    })


# ==================================================
# TOMTOM LOCATION SEARCH
# ==================================================

@app.get("/api/search-location")
def search_location(q: str):

    if not q.strip():

        raise HTTPException(
            status_code=400,
            detail="Search query cannot be empty"
        )

    url = (
        f"{TOMTOM_BASE_URL}/search/2/search/"
        f"{requests.utils.quote(q)}.json"
    )

    return tomtom_request(
        url,
        {
            "countrySet": "IN",
            "limit": 5
        }
    )


# ==================================================
# ROUTE REQUEST MODEL
# ==================================================

class RouteRequest(BaseModel):

    origin_lat: float = Field(
        ...,
        ge=-90,
        le=90
    )

    origin_lon: float = Field(
        ...,
        ge=-180,
        le=180
    )

    destination_lat: float = Field(
        ...,
        ge=-90,
        le=90
    )

    destination_lon: float = Field(
        ...,
        ge=-180,
        le=180
    )

    travel_mode: str = "car"

    traffic: bool = True


# ==================================================
# TOMTOM ROUTING
# ==================================================

@app.post("/api/route")
def calculate_route(request: RouteRequest):

    origin = (
        f"{request.origin_lat},"
        f"{request.origin_lon}"
    )

    destination = (
        f"{request.destination_lat},"
        f"{request.destination_lon}"
    )

    url = (
        f"{TOMTOM_BASE_URL}/routing/1/"
        f"calculateRoute/{origin}:{destination}/json"
    )

    result = tomtom_request(
        url,
        {
            "traffic": str(
                request.traffic
            ).lower(),

            "travelMode": request.travel_mode,

            "routeType": "fastest",

            "computeTravelTimeFor": "all",

            "sectionType": "traffic"
        }
    )

    routes = result.get(
        "routes",
        []
    )

    if not routes:

        raise HTTPException(
            status_code=404,
            detail="No route found"
        )

    route = routes[0]

    summary = route.get(
        "summary",
        {}
    )

    route_points = []

    for leg in route.get("legs", []):

        for point in leg.get("points", []):

            route_points.append({

                "lat": point["latitude"],
                "lon": point["longitude"]

            })

    return {

        "distance_km": round(
            summary.get(
                "lengthInMeters",
                0
            ) / 1000,
            2
        ),

        "travel_time_minutes": round(
            summary.get(
                "travelTimeInSeconds",
                0
            ) / 60,
            2
        ),

        "traffic_delay_minutes": round(
            summary.get(
                "trafficDelayInSeconds",
                0
            ) / 60,
            2
        ),

        "no_traffic_minutes": round(
            summary.get(
                "noTrafficTravelTimeInSeconds",
                0
            ) / 60,
            2
        ),

        "live_traffic_minutes": round(
            summary.get(
                "liveTrafficIncidentsTravelTimeInSeconds",
                0
            ) / 60,
            2
        ),

        "traffic_enabled": request.traffic,

        "travel_mode": request.travel_mode,

        "route_points": route_points
    }


# ==================================================
# FRONTEND
# ==================================================

app.mount(
    "/",
    StaticFiles(
        directory="static",
        html=True
    ),
    name="static"
)
