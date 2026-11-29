"""Real data only: OpenAQ v3 (needs OPENAQ_API_KEY) and Open-Meteo (no key)."""
import os, time, requests, pandas as pd

BASE = "https://api.openaq.org/v3"
_cache = {}
PARAMS = {"pm25", "pm10", "no2", "so2", "co"}
# Convert to the units CPCB uses: NO2/SO2 in ug/m3, CO in mg/m3.
FACTOR = {("co", "ppm"): 1.145, ("co", "ppb"): 0.001145, ("co", "µg/m³"): .001,
          ("no2", "ppm"): 1880, ("no2", "ppb"): 1.88,
          ("so2", "ppm"): 2620, ("so2", "ppb"): 2.62}


class NoKey(Exception):
    pass


def cached(k, ttl, fn):
    v = _cache.get(k)
    if v and time.time() - v[0] < ttl:
        return v[1]
    r = fn()
    _cache[k] = (time.time(), r)
    return r


def oaq(path, **params):
    key = os.environ.get("OPENAQ_API_KEY", "")
    if not key:
        raise NoKey("Set the OPENAQ_API_KEY environment variable and restart the server.")
    for _ in range(3):
        r = requests.get(BASE + path, headers={"X-API-Key": key}, params=params, timeout=40)
        if r.status_code == 429:
            time.sleep(4); continue
        r.raise_for_status()
        return r.json().get("results", [])
    raise RuntimeError("OpenAQ rate limit reached. Wait a minute and retry.")


def india_locations():
    def f():
        out, p = [], 1
        while p <= 10:
            rs = oaq("/locations", iso="IN", limit=1000, page=p)
            out += rs
            if len(rs) < 1000: break
            p += 1
        return {x["id"]: x for x in out if x.get("coordinates")}
    return cached("loc", 6 * 3600, f)


def latest_pm25():
    """Latest PM2.5 per India location. PM2.5 is OpenAQ parameter 2."""
    def f():
        locs, out, p = india_locations(), {}, 1
        while p <= 40:
            rs = oaq("/parameters/2/latest", limit=1000, page=p)
            for x in rs:
                l = locs.get(x.get("locationsId"))
                if l and x.get("value") is not None and x["value"] >= 0:
                    out[l["id"]] = (x["value"], pd.Timestamp(x["datetime"]["utc"]))
            if len(rs) < 1000: break
            p += 1
        return out
    return cached("pm25", 1800, f)


def history(loc_id, days=21):
    """Hourly history per pollutant for one station, as a UTC DataFrame."""
    def f():
        loc = india_locations()[loc_id]
        end = pd.Timestamp.now(tz="UTC"); start = end - pd.Timedelta(days=days)
        cols = {}
        for s in loc.get("sensors", []):
            name = (s.get("parameter") or {}).get("name")
            if name not in PARAMS: continue
            unit = (s["parameter"].get("units") or "")
            rs = oaq(f"/sensors/{s['id']}/hours", datetime_from=start.isoformat(), datetime_to=end.isoformat(), limit=1000)
            vals = {}
            for x in rs:
                t = pd.Timestamp(x["period"]["datetimeFrom"]["utc"]).tz_convert(None).floor("h")
                if x.get("value") is not None and x["value"] >= 0:
                    vals[t] = x["value"] * FACTOR.get((name, unit), 1)
            if vals: cols[name] = pd.Series(vals)
        return pd.DataFrame(cols).sort_index()
    return cached(f"h{loc_id}", 1800, f)


def weather(lat, lon):
    """Open-Meteo: last 21 days plus 4 forecast days, hourly, UTC."""
    def f():
        r = requests.get("https://api.open-meteo.com/v1/forecast", timeout=30, params=dict(
            latitude=lat, longitude=lon, past_days=21, forecast_days=4, timezone="GMT",
            hourly="temperature_2m,relative_humidity_2m,wind_speed_10m,wind_direction_10m"))
        r.raise_for_status()
        h = r.json()["hourly"]
        return pd.DataFrame({"temp": h["temperature_2m"], "humidity": h["relative_humidity_2m"],
                             "wind_speed": h["wind_speed_10m"], "wind_dir": h["wind_direction_10m"]},
                            index=pd.to_datetime(h["time"]))
    return cached(f"w{round(lat, 1)}{round(lon, 1)}", 1800, f)
