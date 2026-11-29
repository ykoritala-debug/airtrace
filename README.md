# AIRTRACE - AI-powered air pollution monitoring, root-cause evidence and mitigation

Team AUMNIX - AI NextGen Hackathon 2026 (QubitSemi Solutions).
Live station data for India with a Hyderabad focus. Monitor the air, investigate the evidence.

## Features
- Live PM2.5 / PM10 / NO2 / SO2 / CO from OpenAQ v3 stations; CPCB-breakpoint AQI (max sub-index)
- Interactive Leaflet map, location search (TomTom), NASA FIRMS satellite fire layer
- Source evidence per station (traffic, dust, industry, burning) with an indicative share bar
- 1-3 day PM2.5-AQI forecast (HistGradientBoosting), validated chronologically against a "same-as-now" baseline
- Anomaly detection, rule-based citizen and authority alerts, what-if mitigation simulation
- OSM nearby roads / industry / construction / schools / hospitals

## Run
```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                   # then add your three keys
uvicorn main:app --reload
```
Open http://127.0.0.1:8000

## Honest limits
- Source shares are evidence-weighted screening values, not laboratory source apportionment.
- AQI uses latest hourly values; official CPCB AQI uses 24-hour averages.
- Weather is modelled (Open-Meteo). Station coverage and freshness depend on OpenAQ.
- Forecasts are flagged when they do not beat the baseline.

<video controls src="20261129-2025-13.4846793.mp4" title="Title"></video>


