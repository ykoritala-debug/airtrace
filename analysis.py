
"""
AIRTRACE INDIA — ANALYSIS ENGINE

Modules:
1. AQI calculation and categories
2. Historical data preparation
3. PM2.5 anomaly detection
4. PM2.5-based AQI forecasting
5. Evidence-based source investigation
6. What-if simulation weights

Works only with real data passed by the backend.
"""

import numpy as np
import pandas as pd

from sklearn.ensemble import HistGradientBoostingRegressor


# --------------------------------------------------
# AQI BREAKPOINTS
# --------------------------------------------------

SB = [0, 50, 100, 200, 300, 400, 500]

BP = {
    "pm25": [0, 30, 60, 90, 120, 250, 380],
    "pm10": [0, 50, 100, 250, 350, 430, 510],
    "no2": [0, 40, 80, 180, 280, 400, 800],
    "so2": [0, 40, 80, 380, 800, 1600, 2100],
    "co": [0, 1, 2, 10, 17, 34, 50]
}

CATS = [
    (50, "Good", "#2E9E5B"),
    (100, "Satisfactory", "#8DB43E"),
    (200, "Moderate", "#E3B02E"),
    (300, "Poor", "#E07B2E"),
    (400, "Very poor", "#C93C3C"),
    (9999, "Severe", "#7A2A52")
]


# --------------------------------------------------
# HEALTH GUIDANCE
# --------------------------------------------------

HEALTH = {
    "Good": "Air is clean. Normal outdoor activity is fine.",

    "Satisfactory": (
        "Sensitive people should watch for symptoms "
        "during long outdoor exertion."
    ),

    "Moderate": (
        "Children, older adults and people with asthma "
        "should limit long outdoor activity."
    ),

    "Poor": (
        "Reduce outdoor exertion. Sensitive groups "
        "should stay indoors and wear masks outside."
    ),

    "Very poor": (
        "Avoid outdoor activity. Keep windows closed; "
        "use an N95 mask if you must go out."
    ),

    "Severe": (
        "Health emergency. Stay indoors and avoid "
        "all outdoor exertion."
    )
}


# --------------------------------------------------
# AUTHORITY ACTIONS
# --------------------------------------------------

ACTION = {
    "traffic": (
        "Inspect traffic flow and consider heavy-vehicle "
        "restrictions during peak hours."
    ),

    "dust": (
        "Inspect construction sites and road-dust "
        "control measures."
    ),

    "industry": (
        "Request inspection of nearby industrial "
        "emission sources."
    ),

    "burning": (
        "Send a field patrol to investigate potential "
        "open-burning locations."
    )
}


# --------------------------------------------------
# AQI CATEGORY
# --------------------------------------------------

def category(aqi):

    if aqi is None or pd.isna(aqi):
        return "Unavailable", "#64748b"

    for limit, name, color in CATS:

        if float(aqi) <= limit:
            return name, color

    return "Severe", "#7A2A52"


# --------------------------------------------------
# SUB-INDEX CALCULATION
# --------------------------------------------------

def pollutant_subindex(values, pollutant):

    if pollutant not in BP:
        return pd.Series(
            np.nan,
            index=values.index
        )

    breakpoints = BP[pollutant]

    return values.apply(
        lambda value: (
            float(np.interp(value, breakpoints, SB))
            if pd.notna(value) and value >= 0
            else np.nan
        )
    )


# --------------------------------------------------
# MULTI-POLLUTANT AQI
# --------------------------------------------------

def aqi_series(df):

    subindices = {}

    for pollutant in BP:

        if pollutant in df.columns:

            subindices[pollutant] = pollutant_subindex(
                df[pollutant],
                pollutant
            )

    if not subindices:

        return pd.Series(
            np.nan,
            index=df.index
        )

    result = pd.DataFrame(subindices)

    return result.max(axis=1, skipna=True)


# --------------------------------------------------
# PM2.5-ONLY AQI
# --------------------------------------------------

def pm25_aqi_series(df):

    if "pm25" not in df.columns:

        return pd.Series(
            np.nan,
            index=df.index
        )

    return pollutant_subindex(
        df["pm25"],
        "pm25"
    )


# --------------------------------------------------
# PREPARE DATA
# --------------------------------------------------

def prepare(aq, wx):

    if aq is None:
        aq = pd.DataFrame()

    if wx is None:
        wx = pd.DataFrame()

    df = wx.join(
        aq,
        how="outer"
    )

    df = df.sort_index()

    if len(aq.columns):

        df["aqi"] = aqi_series(df)

        df["pm25_aqi"] = pm25_aqi_series(df)

        # No pollutant measurements means no AQI.
        df.loc[
            df[list(aq.columns)].isna().all(axis=1),
            "aqi"
        ] = np.nan

    else:

        df["aqi"] = np.nan
        df["pm25_aqi"] = np.nan

    df["hour"] = df.index.hour
    df["dow"] = df.index.dayofweek

    return df


# --------------------------------------------------
# ANOMALY DETECTION
# --------------------------------------------------

def anomaly(df):

    if df is None or df.empty:
        return None

    if "pm25" not in df.columns:
        return None

    a = df.dropna(
        subset=["pm25"]
    )

    if len(a) < 48:
        return None

    last = a.iloc[-1]

    same_hour = (
        a[a.index.hour == last.name.hour]
        .iloc[:-1]
        .tail(14)
    )

    if len(same_hour) < 5:
        return None

    mean = same_hour["pm25"].mean()
    std = same_hour["pm25"].std()

    if pd.isna(std):
        return None

    z = (
        last["pm25"] - mean
    ) / (std + 1e-6)

    return {
        "z": round(float(z), 1),
        "abnormal": bool(z > 2.5)
    }


# --------------------------------------------------
# FORECAST HELPERS
# --------------------------------------------------

def _forecast_error(message, observations=0):

    return {
        "error": message,
        "observations": int(observations)
    }


# --------------------------------------------------
# PM2.5-BASED AQI FORECAST
# --------------------------------------------------

def forecast(df):

    """
    Predict PM2.5-based AQI for 1, 2 and 3 days ahead.

    Historical data is used for model training.
    Future weather is used only when available.

    Validation is chronological, not randomly shuffled.
    """

    if df is None or df.empty:

        return _forecast_error(
            "No station history is available."
        )

    if "pm25" not in df.columns:

        return _forecast_error(
            "PM2.5 measurements are unavailable."
        )

    d = df.copy().sort_index()

    d = d[
        ~d.index.duplicated(keep="last")
    ]

    # Convert to hourly frequency.
    d = d.resample("1h").mean()

    # PM2.5-based AQI.
    d["pm25_aqi"] = pollutant_subindex(
        d["pm25"],
        "pm25"
    )

    observed = d["pm25_aqi"].dropna()

    observation_count = len(observed)

    if observation_count < 72:

        return _forecast_error(
            (
                f"Only {observation_count} valid hourly "
                "PM2.5 observations are available. "
                "At least 72 are required."
            ),
            observation_count
        )

    # Weather variables.
    weather_columns = [
        "temp",
        "humidity",
        "wind_speed"
    ]

    for column in weather_columns:

        if column not in d.columns:
            d[column] = np.nan

    # Previous 24-hour AQI.
    d["lag24"] = d["pm25_aqi"].shift(24)

    d["hour"] = d.index.hour
    d["dow"] = d.index.dayofweek

    last = observed.index[-1]

    points = []
    metrics = []

    # Forecast horizons.
    for horizon in (24, 48, 72):

        # Weather at the target time.
        future_columns = []

        for column in weather_columns:

            future_name = column + "_future"

            d[future_name] = d[column].shift(
                -horizon
            )

            future_columns.append(future_name)

        feature_columns = [
            "pm25_aqi",
            "lag24",
            "hour",
            "dow",
            "temp",
            "humidity",
            "wind_speed"
        ] + future_columns

        X = d[feature_columns].copy()

        y = d["pm25_aqi"].shift(
            -horizon
        )

        valid = (
            X.notna().all(axis=1)
            & y.notna()
        )

        X_valid = X.loc[valid]
        y_valid = y.loc[valid]

        if len(X_valid) < 60:
            continue

        # Chronological 75/25 split.
        split = int(len(X_valid) * 0.75)

        if split <= 0 or split >= len(X_valid):
            continue

        test_start = X_valid.index[split]

        # Remove overlapping future targets
        # from the training set.
        train_mask = (
            X_valid.index
            + pd.Timedelta(hours=horizon)
            < test_start
        )

        test_mask = (
            X_valid.index >= test_start
        )

        X_train = X_valid.loc[train_mask]
        y_train = y_valid.loc[train_mask]

        X_test = X_valid.loc[test_mask]
        y_test = y_valid.loc[test_mask]

        if len(X_train) < 48 or len(X_test) < 12:
            continue

        model = HistGradientBoostingRegressor(
            max_iter=100,
            learning_rate=0.08,
            min_samples_leaf=8,
            random_state=42
        )

        model.fit(
            X_train,
            y_train
        )

        predictions = model.predict(
            X_test
        )

        mae = float(
            np.mean(
                np.abs(predictions - y_test)
            )
        )

        # Persistence baseline.
        baseline = float(
            np.mean(
                np.abs(
                    X_test["pm25_aqi"].values
                    - y_test.values
                )
            )
        )

        # Use latest observation for prediction.
        if last not in X.index:
            continue

        latest_features = X.loc[[last]]

        if latest_features.isna().any(axis=None):
            continue

        predicted = float(
            model.predict(
                latest_features
            )[0]
        )

        predicted = max(
            0,
            min(500, predicted)
        )

        points.append({
            "days": horizon // 24,
            "aqi": round(predicted),
            "low": max(
                0,
                round(predicted - mae)
            ),
            "high": min(
                500,
                round(predicted + mae)
            )
        })

        metrics.append({
            "days": horizon // 24,
            "model_mae": round(mae, 1),
            "same_as_now_mae": round(baseline, 1),
            "beats_baseline": bool(mae < baseline),
            "test_samples": int(len(X_test))
        })

    if not points:

        return _forecast_error(
            (
                "There are enough observations, but not enough "
                "complete historical weather and pollutant "
                "records to train and validate the forecast."
            ),
            observation_count
        )

    return {
        "now": round(float(observed.iloc[-1])),
        "points": points,
        "metrics": metrics,
        "observations": observation_count,
        "pollutant": "PM2.5",
        "model": "HistGradientBoostingRegressor"
    }


# --------------------------------------------------
# SOURCE EVIDENCE ANALYSIS
# --------------------------------------------------

def evidence(df, fires=None, traffic=None):

    if df is None or df.empty:

        df = pd.DataFrame()

    fires = fires or {}
    traffic = traffic or {}

    # The frame also holds forecast-weather rows in the future, which have
    # no pollutant values. Use the latest row that has measurements and fill
    # gaps from the previous 6 hours so one missing sensor does not hide it.
    latest = pd.Series(dtype=float)

    pollutant_cols = [
        c for c in ("pm25", "pm10", "no2", "so2", "co")
        if c in df.columns
    ]

    if not df.empty and pollutant_cols:
        measured = df.dropna(how="all", subset=pollutant_cols)
        if not measured.empty:
            recent = measured.tail(6)
            latest = recent.ffill().iloc[-1]

    ev = []
    weights = {}

    # ----------------------------------------------
    # TRAFFIC
    # ----------------------------------------------

    no2 = latest.get("no2", np.nan)

    congestion = traffic.get(
        "congestion_percent"
    )

    traffic_score = 0.0

    traffic_reasons = []

    if pd.notna(no2):

        no2_score = min(
            max(float(no2) / 80, 0),
            1
        )

        traffic_score = max(
            traffic_score,
            no2_score
        )

        traffic_reasons.append(
            f"Measured NO2: {float(no2):.1f} µg/m³."
        )

    if (
        traffic.get("status") == "success"
        and congestion is not None
    ):

        congestion_score = min(
            max(
                (float(congestion) - 20) / 60,
                0
            ),
            1
        )

        traffic_score = max(
            traffic_score,
            congestion_score
        )

        traffic_reasons.append(
            f"Nearby road congestion: {congestion}%."
        )

    if traffic_reasons:

        ev.append({
            "source": "traffic",
            "level": (
                "Strong" if traffic_score >= 0.6
                else "Moderate" if traffic_score >= 0.3
                else "Weak"
            ),
            "why": " ".join(traffic_reasons),
            "score": round(traffic_score, 2)
        })

        weights["traffic"] = traffic_score

    else:

        ev.append({
            "source": "traffic",
            "level": "Insufficient",
            "why": (
                "NO2 or nearby road-flow evidence "
                "is unavailable."
            ),
            "score": 0
        })

        weights["traffic"] = 0

    # ----------------------------------------------
    # INDUSTRIAL EMISSIONS
    # ----------------------------------------------

    so2 = latest.get("so2", np.nan)

    if pd.notna(so2):

        industry_score = min(
            max(float(so2) / 80, 0),
            1
        )

        ev.append({
            "source": "industry",
            "level": (
                "Strong" if industry_score >= 0.6
                else "Moderate" if industry_score >= 0.3
                else "Weak"
            ),
            "why": (
                f"Measured SO2: {float(so2):.1f} µg/m³. "
                "SO2 can have industrial sources but is "
                "not unique to industry."
            ),
            "score": round(industry_score, 2)
        })

        weights["industry"] = industry_score

    else:

        ev.append({
            "source": "industry",
            "level": "Insufficient",
            "why": "SO2 measurement is unavailable.",
            "score": 0
        })

        weights["industry"] = 0

    # ----------------------------------------------
    # DUST
    # ----------------------------------------------

    pm10 = latest.get("pm10", np.nan)
    pm25 = latest.get("pm25", np.nan)

    if pd.notna(pm10) and pd.notna(pm25):

        dust_score = min(
            max(
                (float(pm10) - float(pm25)) / 150,
                0
            ),
            1
        )

        ev.append({
            "source": "dust",
            "level": (
                "Strong" if dust_score >= 0.6
                else "Moderate" if dust_score >= 0.3
                else "Weak"
            ),
            "why": (
                f"PM10: {float(pm10):.1f} µg/m³; "
                f"PM2.5: {float(pm25):.1f} µg/m³. "
                "The coarse-particle difference is only "
                "a screening indicator, not proof of dust."
            ),
            "score": round(dust_score, 2)
        })

        weights["dust"] = dust_score

    else:

        ev.append({
            "source": "dust",
            "level": "Insufficient",
            "why": "PM10 or PM2.5 measurement is unavailable.",
            "score": 0
        })

        weights["dust"] = 0

    # ----------------------------------------------
    # POTENTIAL BURNING
    # ----------------------------------------------

    co = latest.get("co", np.nan)

    fire_count = int(
        fires.get("potentially_upwind_count", 0) or 0
    )

    burning_score = 0.0

    burning_reasons = []

    if pd.notna(co):

        co_score = min(
            max(float(co) / 2, 0),
            1
        )

        burning_score = max(
            burning_score,
            co_score
        )

        burning_reasons.append(
            f"Measured CO: {float(co):.2f}."
        )

    if fire_count > 0:

        fire_score = min(
            fire_count / 5,
            1
        )

        burning_score = max(
            burning_score,
            fire_score
        )

        burning_reasons.append(
            f"{fire_count} potentially upwind satellite "
            "thermal detection(s) were found."
        )

    if burning_reasons:

        ev.append({
            "source": "burning",
            "level": (
                "Strong" if burning_score >= 0.6
                else "Moderate" if burning_score >= 0.3
                else "Weak"
            ),
            "why": " ".join(burning_reasons) +
                   " These observations do not establish "
                   "open burning or smoke transport.",
            "score": round(burning_score, 2)
        })

        weights["burning"] = burning_score

    else:

        ev.append({
            "source": "burning",
            "level": "Insufficient",
            "why": (
                "No sufficient supporting CO or "
                "directional hotspot evidence is available."
            ),
            "score": 0
        })

        weights["burning"] = 0

    # ----------------------------------------------
    # NORMALIZE WHAT-IF WEIGHTS
    # ----------------------------------------------

    total = sum(
        weights.values()
    )

    normalized = {
        key: (
            value / total
            if total > 0
            else 0
        )
        for key, value in weights.items()
    }

    return (
        sorted(
            ev,
            key=lambda item: -item["score"]
        ),
        normalized
    )
