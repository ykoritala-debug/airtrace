
const $ = selector => document.querySelector(selector);

const CATS = {
  "Good": "#2E9E5B",
  "Satisfactory": "#8DB43E",
  "Moderate": "#E3B02E",
  "Poor": "#E07B2E",
  "Very poor": "#C93C3C",
  "Severe": "#7A2A52"
};

const OP = {
  "live": 0.9,
  "last available": 0.6,
  "historical": 0.3
};

const GEO_TYPES = {
  major_road: {
    label: "Major road",
    color: "#e67e22"
  },
  industrial: {
    label: "Industrial area",
    color: "#8e44ad"
  },
  construction: {
    label: "Construction area",
    color: "#d35400"
  },
  school: {
    label: "School",
    color: "#2980b9"
  },
  hospital: {
    label: "Hospital",
    color: "#c0392b"
  }
};

let S = null;
let activeTab = "now";
let geospatialData = null;

const stationCoordinates = new Map();
let investigationMarkers = [];

const map = L.map("map").setView([22.5, 80], 5);

L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  attribution: "© OpenStreetMap contributors"
}).addTo(map);

const stationLayer = L.layerGroup().addTo(map);
const fireLayer = L.layerGroup();
const investigationLayer = L.layerGroup().addTo(map);
const geospatialLayer = L.layerGroup().addTo(map);

L.control.layers(null, {
  "AQI Monitoring Stations": stationLayer,
  "🔥 Satellite Fire Hotspots": fireLayer,
  "📍 Selected Station Investigation": investigationLayer,
  "🏙️ Nearby Geographical Features": geospatialLayer
}, {
  collapsed: false
}).addTo(map);


// --------------------------------------------------
// COMMON HELPERS
// --------------------------------------------------

function escapeHTML(value) {
  return String(value ?? "").replace(/[&<>"']/g, ch => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;"
  })[ch]);
}

function validNumber(value) {
  return value !== null &&
    value !== undefined &&
    value !== "" &&
    Number.isFinite(Number(value));
}

function displayNumber(value, suffix = "") {
  return validNumber(value)
    ? `${escapeHTML(value)}${suffix}`
    : "Unavailable";
}

function err(message) {
  return `<div class="err">${escapeHTML(message)}</div>`;
}

async function api(url) {
  const response = await fetch(url);

  let result;

  try {
    result = await response.json();
  } catch {
    throw new Error("The server returned an invalid response.");
  }

  if (!response.ok) {
    throw new Error(
      result.detail || result.message || "Request failed"
    );
  }

  return result;
}


// --------------------------------------------------
// AQI LEGEND
// --------------------------------------------------

const legend = L.control({
  position: "bottomleft"
});

legend.onAdd = () => {
  const div = L.DomUtil.create("div", "legend");

  div.innerHTML =
    Object.entries(CATS)
      .map(([name, color]) =>
        `<div><b style="background:${color}"></b>${name}</div>`
      ).join("") +
    "<div class='mute'>Faded = older reading</div>";

  return div;
};

legend.addTo(map);


// --------------------------------------------------
// NASA FIRMS GLOBAL HOTSPOT MAP
// --------------------------------------------------

async function loadFireHotspots() {
  try {
    const result = await api("/api/fires");

    fireLayer.clearLayers();

    if (result.status !== "success") {
      console.warn("NASA FIRMS unavailable:", result.message);
      return;
    }

    (result.detections || []).forEach(fire => {
      const lat = Number(fire.latitude);
      const lon = Number(fire.longitude);

      if (!Number.isFinite(lat) || !Number.isFinite(lon)) {
        return;
      }

      const marker = L.circleMarker([lat, lon], {
        radius: 7,
        color: "#7f1d1d",
        weight: 1.5,
        fillColor: "#ff5722",
        fillOpacity: 0.9
      });

      marker.bindPopup(`
        <div style="min-width:190px">
          <h3>🔥 Satellite Fire Detection</h3>
          <b>Date:</b> ${escapeHTML(fire.date)}<br>
          <b>Time (UTC):</b> ${escapeHTML(fire.time_utc)}<br>
          <b>Satellite:</b> ${escapeHTML(fire.satellite)}<br>
          <b>Confidence:</b> ${escapeHTML(fire.confidence)}<br>
          <b>FRP:</b> ${displayNumber(fire.frp, " MW")}<br>
          <b>Day/Night:</b> ${escapeHTML(fire.daynight)}<br>
          <b>Latitude:</b> ${escapeHTML(fire.latitude)}<br>
          <b>Longitude:</b> ${escapeHTML(fire.longitude)}
          <hr>
          <small>Potential fire detection. Field verification required.</small>
        </div>
      `);

      marker.addTo(fireLayer);
    });

    const status = $("#status");

    if (status) {
      const base = status.textContent.split(" · NASA FIRMS:")[0];
      status.textContent =
        `${base} · NASA FIRMS: ${result.count} hotspot(s)`;
    }

  } catch (error) {
    console.error("NASA FIRMS loading error:", error);
  }
}


// --------------------------------------------------
// WIND DIRECTION ASSESSMENT
// --------------------------------------------------

function windLabel(fire) {
  const relation = fire?.wind_relation?.classification;

  const labels = {
    potentially_upwind: "Potentially upwind",
    potentially_downwind: "Potentially downwind",
    crosswind: "Crosswind",
    unknown: "Wind direction unavailable"
  };

  return labels[relation] || "Wind relationship unavailable";
}

function windColor(fire) {
  const relation = fire?.wind_relation?.classification;

  if (relation === "potentially_upwind") return "#d97706";
  if (relation === "potentially_downwind") return "#64748b";
  if (relation === "crosswind") return "#0d9488";

  return "#7c3aed";
}


// --------------------------------------------------
// HOTSPOT POPUP
// --------------------------------------------------

function hotspotPopup(fire, index) {
  const relation = fire.wind_relation || {};

  return `
    <div style="min-width:210px">
      <h3>🔥 Hotspot ${index + 1}</h3>
      <b>Distance:</b> ${displayNumber(fire.distance_km, " km")}<br>
      <b>Bearing:</b> ${displayNumber(fire.bearing_degrees, "°")}<br>
      <b>Wind assessment:</b> ${escapeHTML(windLabel(fire))}<br>
      <b>Date:</b> ${escapeHTML(fire.date)}<br>
      <b>Time UTC:</b> ${escapeHTML(fire.time_utc)}<br>
      <b>Satellite:</b> ${escapeHTML(fire.satellite)}<br>
      <b>Confidence:</b> ${escapeHTML(fire.confidence)}<br>
      <b>FRP:</b> ${displayNumber(fire.frp, " MW")}<br>
      <b>Coordinates:</b>
      ${escapeHTML(fire.latitude)}, ${escapeHTML(fire.longitude)}
      <hr>
      <small>
        ${escapeHTML(
          relation.explanation ||
          "Directional screening only; this does not prove smoke transport."
        )}
      </small>
    </div>
  `;
}


// --------------------------------------------------
// SELECTED STATION INVESTIGATION MAP
// --------------------------------------------------

function renderInvestigationMap() {
  investigationLayer.clearLayers();
  investigationMarkers = [];

  if (!S || S.fires?.status !== "success") {
    return;
  }

  const station = stationCoordinates.get(String(S.id));

  if (!station) return;

  const stationPoint = [station.lat, station.lon];
  const radius = Number(S.fires.radius_km || 50);

  L.circle(stationPoint, {
    radius: radius * 1000,
    color: "#2563eb",
    weight: 1.5,
    dashArray: "5 6",
    fillColor: "#60a5fa",
    fillOpacity: 0.035
  }).bindPopup(`
    <b>${escapeHTML(S.name)}</b><br>
    FIRMS search radius: ${radius} km
  `).addTo(investigationLayer);

  L.circleMarker(stationPoint, {
    radius: 9,
    color: "#1d4ed8",
    weight: 3,
    fillColor: "#ffffff",
    fillOpacity: 1
  }).bindPopup(`
    <b>Selected AQI station</b><br>
    ${escapeHTML(S.name)}
  `).addTo(investigationLayer);

  const detections = Array.isArray(S.fires.detections)
    ? S.fires.detections
    : [];

  detections.forEach((fire, index) => {
    const lat = Number(fire.latitude);
    const lon = Number(fire.longitude);

    if (!Number.isFinite(lat) || !Number.isFinite(lon)) {
      return;
    }

    const point = [lat, lon];
    const color = windColor(fire);

    L.polyline([stationPoint, point], {
      color,
      weight: 1.5,
      opacity: 0.7,
      dashArray: "4 6"
    }).addTo(investigationLayer);

    const marker = L.circleMarker(point, {
      radius: 9,
      color: "#7f1d1d",
      weight: 2,
      fillColor: color,
      fillOpacity: 0.95
    });

    marker.bindPopup(hotspotPopup(fire, index));
    marker.addTo(investigationLayer);

    investigationMarkers[index] = marker;
  });
}

function focusHotspot(index) {
  const marker = investigationMarkers[index];

  if (!marker) return;

  investigationLayer.addTo(map);

  map.setView(
    marker.getLatLng(),
    Math.max(map.getZoom(), 9)
  );

  marker.openPopup();
}


// --------------------------------------------------
// OPENSTREETMAP GEOSPATIAL INTELLIGENCE
// --------------------------------------------------

function geospatialPopup(feature) {
  const typeInfo = GEO_TYPES[feature.type] || {
    label: feature.type || "Geographical feature",
    color: "#64748b"
  };

  return `
    <div style="min-width:190px">
      <h3>${escapeHTML(feature.name || typeInfo.label)}</h3>

      <b>Feature type:</b>
      ${escapeHTML(typeInfo.label)}
      <br>

      <b>Distance from station:</b>
      ${displayNumber(feature.distance_km, " km")}
      <br>

      <b>Coordinates:</b>
      ${displayNumber(feature.lat)},
      ${displayNumber(feature.lon)}
      <br>

      <b>OSM element:</b>
      ${escapeHTML(feature.osm_type || "Unavailable")}
      #${escapeHTML(feature.osm_id || "Unavailable")}

      <hr>

      <small>
        OpenStreetMap geographical context.
        This feature is not proof of pollution emissions.
      </small>
    </div>
  `;
}


function renderGeospatialMap() {
  geospatialLayer.clearLayers();

  if (!S || !geospatialData ||
      geospatialData.status !== "success") {
    return;
  }

  const station = stationCoordinates.get(String(S.id));

  if (!station) return;

  const radius = Number(geospatialData.radius_km || 5);

  L.circle([station.lat, station.lon], {
    radius: radius * 1000,
    color: "#0f766e",
    weight: 1.5,
    dashArray: "3 6",
    fillColor: "#14b8a6",
    fillOpacity: 0.025
  }).bindPopup(`
    <b>Geographical investigation area</b><br>
    Radius: ${radius} km
  `).addTo(geospatialLayer);

  const features = Array.isArray(geospatialData.features)
    ? geospatialData.features
    : [];

  features.forEach(feature => {
    const lat = Number(feature.lat);
    const lon = Number(feature.lon);

    if (!Number.isFinite(lat) || !Number.isFinite(lon)) {
      return;
    }

    const typeInfo = GEO_TYPES[feature.type] || {
      label: feature.type || "Other",
      color: "#64748b"
    };

    const marker = L.circleMarker([lat, lon], {
      radius: feature.type === "major_road" ? 6 : 8,
      color: "#ffffff",
      weight: 1.5,
      fillColor: typeInfo.color,
      fillOpacity: 0.9
    });

    marker.bindPopup(geospatialPopup(feature));
    marker.addTo(geospatialLayer);
  });
}


async function loadGeospatialFeatures(id) {
  geospatialData = null;
  geospatialLayer.clearLayers();

  try {
    const result = await api(
      `/api/geospatial/${encodeURIComponent(id)}?radius_km=5`
    );

    // Prevent an earlier request from overwriting a newer station.
    if (!S || String(S.id) !== String(id)) {
      return;
    }

    geospatialData = result;

    if (result.status === "success") {
      renderGeospatialMap();
    }

    // Refresh the Sources tab if the user is already viewing it.
    if (activeTab === "src") {
      show("src");
    }

  } catch (error) {
    console.error("Geospatial data loading error:", error);

    if (S && String(S.id) === String(id)) {
      geospatialData = {
        status: "unavailable",
        message: error.message,
        count: 0,
        features: []
      };

      if (activeTab === "src") {
        show("src");
      }
    }
  }
}


function geospatialCard() {
  if (!geospatialData) {
    return `
      <div class="src">
        <b>🏙️ Nearby Geographical Intelligence</b>
        <span class="tag">Loading</span>

        <p class="mute">
          Retrieving OpenStreetMap features within 5 km
          of this monitoring station.
        </p>
      </div>
    `;
  }

  if (geospatialData.status !== "success") {
    return `
      <div class="src">
        <b>🏙️ Nearby Geographical Intelligence</b>
        <span class="tag">Unavailable</span>

        <p class="mute">
          ${escapeHTML(
            geospatialData.message ||
            "Geographical data could not be retrieved."
          )}
        </p>
      </div>
    `;
  }

  const counts = geospatialData.counts || {};
  const features = Array.isArray(geospatialData.features)
    ? geospatialData.features
    : [];

  const countRows = Object.entries(GEO_TYPES)
    .map(([key, info]) => `
      <tr>
        <td>
          <span style="
            display:inline-block;
            width:9px;
            height:9px;
            border-radius:50%;
            background:${info.color};
            margin-right:6px
          "></span>
          ${escapeHTML(info.label)}
        </td>
        <td>${displayNumber(counts[key] || 0)}</td>
      </tr>
    `).join("");

  const nearby = features.slice(0, 8);

  return `
    <div class="src">
      <b>🏙️ Nearby Geographical Intelligence</b>

      <span class="tag">
        ${displayNumber(geospatialData.count)} features
      </span>

      <p class="mute">
        Source: ${escapeHTML(
          geospatialData.source || "OpenStreetMap"
        )}
        <br>
        Search radius:
        ${displayNumber(geospatialData.radius_km, " km")}
      </p>

      <table>
        ${countRows}
      </table>

      ${
        nearby.length
          ? `
            <h4>Nearby mapped features</h4>

            ${
              nearby.map((feature, index) => {
                const info = GEO_TYPES[feature.type] || {
                  label: feature.type || "Other",
                  color: "#64748b"
                };

                return `
                  <div class="src">
                    <b>
                      ${index + 1}.
                      ${escapeHTML(feature.name || info.label)}
                    </b>

                    <span class="tag">
                      ${escapeHTML(info.label)}
                    </span>

                    <p class="mute">
                      Distance:
                      ${displayNumber(feature.distance_km, " km")}
                      <br>
                      Coordinates:
                      ${displayNumber(feature.lat)},
                      ${displayNumber(feature.lon)}
                    </p>
                  </div>
                `;
              }).join("")
            }
          `
          : `
            <p class="mute">
              No matching mapped features were returned
              within this search radius.
            </p>
          `
      }

      <p class="mute">
        ${escapeHTML(geospatialData.interpretation || "")}
      </p>

      <p class="mute">
        These features provide geographical context only.
        A nearby road, industrial area or construction site
        does not establish that it caused the station's pollution.
      </p>

      <button
        type="button"
        id="show-geospatial-map"
      >
        Show features on map
      </button>
    </div>
  `;
}


// --------------------------------------------------
// LOAD ALL INDIA STATIONS
// --------------------------------------------------

async function init() {
  try {
    const stations = await api("/api/stations");

    const countType = type =>
      stations.filter(s => s.data_type === type).length;

    $("#status").textContent =
      `${stations.length} OpenAQ stations in India · ` +
      `${countType("live")} live · ` +
      `${countType("last available")} last available · ` +
      `${countType("historical")} historical. ` +
      `AQI on the map uses PM2.5 only.`;

    stationLayer.clearLayers();
    stationCoordinates.clear();

    stations.forEach(station => {
      const lat = Number(station.lat);
      const lon = Number(station.lon);

      if (!Number.isFinite(lat) || !Number.isFinite(lon)) {
        return;
      }

      stationCoordinates.set(String(station.id), {
        lat,
        lon,
        name: station.name
      });

      const aqiText = validNumber(station.aqi)
        ? station.aqi
        : "Unavailable";

      L.circleMarker([lat, lon], {
        radius: 6,
        color: "#13222B",
        weight: 0.5,
        fillColor: station.color || "#777777",
        fillOpacity: OP[station.data_type] ?? 0.5
      })
        .bindTooltip(
          `${station.name}: AQI ${aqiText} ` +
          `(${station.category || "Unavailable"}) · ${station.data_type}`
        )
        .on("click", () => load(station.id))
        .addTo(stationLayer);
    });

    await loadFireHotspots();

  } catch (error) {
    $("#status").textContent = "";
    $("#panel").innerHTML = err(error.message);
  }
}


// --------------------------------------------------
// HISTORY GRAPH
// --------------------------------------------------

function line(points, height = 140) {
  const validPoints = (points || [])
    .filter(p => validNumber(p.y));

  if (!validPoints.length) {
    return `
      <p class="mute">
        Not enough valid data to display a graph.
      </p>
    `;
  }

  const W = 400;

  const values = validPoints.map(p => Number(p.y));
  const maxValue = Math.max(...values, 100) * 1.1;

  const X = index =>
    30 + index / Math.max(validPoints.length - 1, 1) * (W - 40);

  const Y = value =>
    height - 22 - Number(value) / maxValue * (height - 40);

  const coordinates = validPoints.map((p, i) =>
    `${X(i)},${Y(p.y)}`
  ).join(" ");

  return `
    <svg
      viewBox="0 0 ${W} ${height}"
      width="100%"
      role="img"
      aria-label="AQI history graph"
    >
      <polyline
        fill="none"
        stroke="#13222B"
        stroke-width="2"
        points="${coordinates}"
      />

      ${
        validPoints.map((p, i) => `
          ${
            validPoints.length < 12
              ? `
                <circle
                  cx="${X(i)}"
                  cy="${Y(p.y)}"
                  r="4"
                  fill="#13222B"
                />
                <text
                  x="${X(i)}"
                  y="${Y(p.y) - 8}"
                  text-anchor="middle"
                >${escapeHTML(p.y)}</text>
              `
              : ""
          }

          ${
            p.l
              ? `
                <text
                  x="${X(i)}"
                  y="${height - 5}"
                  text-anchor="middle"
                >${escapeHTML(p.l)}</text>
              `
              : ""
          }
        `).join("")
      }
    </svg>
  `;
}


// --------------------------------------------------
// TRAFFIC INVESTIGATION
// --------------------------------------------------

function trafficCard() {
  const traffic = S.traffic;

  if (!traffic || traffic.status !== "success") {
    return `
      <div class="src">
        <b>TomTom Traffic Flow</b>
        <span class="tag">Unavailable</span>

        <p class="mute">
          ${escapeHTML(
            traffic?.reason ||
            "Traffic flow data is not available for this station."
          )}
        </p>

        <p class="mute">
          Traffic evidence cannot be assessed without road-speed data.
        </p>
      </div>
    `;
  }

  return `
    <div class="src">
      <b>TomTom Traffic Flow</b>

      <span class="tag">
        ${escapeHTML(traffic.congestion_level || "Unknown")}
      </span>

      <table>
        <tr>
          <td>Current road speed</td>
          <td>${displayNumber(traffic.current_speed_kmph, " km/h")}</td>
        </tr>
        <tr>
          <td>Free-flow speed</td>
          <td>${displayNumber(traffic.free_flow_speed_kmph, " km/h")}</td>
        </tr>
        <tr>
          <td>Congestion</td>
          <td>${displayNumber(traffic.congestion_percent, "%")}</td>
        </tr>
        <tr>
          <td>Road class</td>
          <td>${escapeHTML(traffic.road_class || "Unavailable")}</td>
        </tr>
        <tr>
          <td>Data confidence</td>
          <td>${displayNumber(traffic.confidence)}</td>
        </tr>
        <tr>
          <td>Road closure</td>
          <td>${escapeHTML(traffic.road_closure ?? "Unknown")}</td>
        </tr>
      </table>

      <p class="mute">
        Congestion is calculated by comparing current road speed
        with free-flow speed. This is a road-segment observation,
        not a measurement of traffic volume or pollution emissions.
      </p>
    </div>
  `;
}


// --------------------------------------------------
// LOAD A SELECTED STATION
// --------------------------------------------------

async function load(id) {
  $("#panel").innerHTML =
    "<p class='hint'>Loading station data...</p>";

  geospatialData = null;
  geospatialLayer.clearLayers();

  try {
    S = await api("/api/station/" + encodeURIComponent(id));

    activeTab = "now";

    renderInvestigationMap();
    show("now");

    // Load OSM features separately so a slow Overpass response
    // does not delay the station's main information.
    loadGeospatialFeatures(id);

  } catch (error) {
    $("#panel").innerHTML = err(error.message);
  }
}


// --------------------------------------------------
// WHAT-IF WEIGHTS
// --------------------------------------------------

function getWhatIfWeights() {
  const backendWeights =
    S && S.weights && typeof S.weights === "object"
      ? S.weights
      : {};

  const entries = Object.entries(backendWeights)
    .filter(([key, value]) =>
      key &&
      validNumber(value) &&
      Number(value) >= 0
    );

  if (entries.length) {
    const total = entries.reduce(
      (sum, [, value]) => sum + Number(value),
      0
    );

    if (total > 0) {
      return {
        weights: Object.fromEntries(
          entries.map(([key, value]) => [
            key,
            Number(value) / total
          ])
        ),
        fallback: false
      };
    }
  }

  return {
    weights: {
      "Traffic": 0.25,
      "Industrial emissions": 0.25,
      "Dust": 0.25,
      "Burning": 0.25
    },
    fallback: true
  };
}


// --------------------------------------------------
// WHAT-IF CALCULATION
// --------------------------------------------------

function updateWhatIf() {
  if (!S || !validNumber(S.aqi)) return;

  const sliders = [
    ...document.querySelectorAll("#body input[type='range']")
  ];

  if (!sliders.length) return;

  let totalReduction = 0;

  sliders.forEach(slider => {
    const weight = Number(slider.dataset.weight) || 0;
    const reduction = Number(slider.value) / 100;

    totalReduction += weight * reduction;

    const output =
      slider.parentElement.querySelector("output");

    if (output) {
      output.textContent = slider.value + "%";
    }
  });

  const localShare = 0.75;

  const originalAQI = Number(S.aqi);

  const estimatedAQI = Math.max(
    0,
    Math.round(
      originalAQI * (1 - localShare * totalReduction)
    )
  );

  const result = $("#sim");

  if (result) {
    result.textContent =
      `Illustrative AQI: ${originalAQI} → ${estimatedAQI}`;
  }
}


// --------------------------------------------------
// AQI DISPLAY EXPLANATION
// --------------------------------------------------

const SOURCE_COLORS = {
  traffic: "#f59e0b",
  dust: "#a16207",
  industry: "#7c3aed",
  burning: "#dc2626"
};

function shareBars() {
  const w = S.weights || {};
  const entries = Object.entries(w)
    .filter(([, v]) => validNumber(v))
    .sort((x, y) => y[1] - x[1]);

  if (!entries.length || entries.every(([, v]) => v === 0)) {
    return "<p class='mute'>Not enough evidence to estimate shares.</p>";
  }

  return `<div class="shares">${entries.map(([k, v]) => `
    <div class="share-row">
      <span class="share-name">${escapeHTML(k[0].toUpperCase() + k.slice(1))}</span>
      <span class="share-track"><i style="width:${Math.round(v * 100)}%;background:${SOURCE_COLORS[k] || "#64748b"}"></i></span>
      <span class="share-val">${Math.round(v * 100)}%</span>
    </div>`).join("")}</div>`;
}

function aqiExplanation() {
  const basis = S.aqi_basis || "PM2.5 only";
  const dom = S.dominant_pollutant
    ? ` Dominant pollutant: ${escapeHTML(
        String(S.dominant_pollutant).toUpperCase().replace("PM25", "PM2.5")
      )}.`
    : "";

  return validNumber(S.aqi)
    ? `<p class="mute">AQI basis: ${escapeHTML(basis)} (CPCB breakpoints,
        latest hourly values).${dom} Official CPCB AQI uses 24-hour averages,
        so treat this as an indicative real-time value.</p>`
    : `<p class="mute">AQI cannot be calculated: no valid pollutant
        readings were returned for this station.</p>`;
}


// --------------------------------------------------
// TAB CONTENT
// --------------------------------------------------

const tabs = {

  // CURRENT POLLUTION
  now: () => {
    const readings = S.readings || {};
    const history = Array.isArray(S.history)
      ? S.history
      : [];

    const pollutantRows = Object.entries(readings)
      .map(([key, value]) => `
        <tr>
          <td>${escapeHTML(
            key.toUpperCase().replace("PM25", "PM2.5")
          )}</td>
          <td>${escapeHTML(value)}</td>
        </tr>
      `).join("");

    const historyPoints = history
      .filter(h => validNumber(h.aqi))
      .map((h, index) => ({
        y: h.aqi,
        l: index % 7 === 0
          ? String(h.t || "").slice(5, 10)
          : ""
      }));

    return `
      <h4>Measured pollutant readings</h4>

      ${
        pollutantRows
          ? `<table>${pollutantRows}</table>`
          : "<p class='mute'>No pollutant readings are available.</p>"
      }

      <table>
        <tr>
          <td>Wind speed</td>
          <td>${displayNumber(S.wind?.speed, " km/h")}</td>
        </tr>
        <tr>
          <td>Wind direction</td>
          <td>${displayNumber(S.wind?.dir, "°")}</td>
        </tr>
      </table>

      ${aqiExplanation()}

      <p class="mute">
        Reading time (UTC):
        ${escapeHTML(
          String(S.time || "Unavailable")
            .slice(0, 16)
            .replace("T", " ")
        )}
      </p>

      <h4>Available AQI history</h4>
      ${line(historyPoints)}

      <h4>Abnormal pattern check</h4>

      <p>
        ${
          S.anomaly
            ? (
                S.anomaly.abnormal
                  ? `Abnormal pattern detected: ${displayNumber(S.anomaly.z)} standard deviations from the usual pattern.`
                  : `No abnormal pattern detected (${displayNumber(S.anomaly.z)} standard deviations from the usual pattern).`
              )
            : "Not enough historical data to judge an abnormal pattern."
        }
      </p>
    `;
  },


  // FORECAST
  fc: () => {
    const forecast = S.forecast || {};

    const points = Array.isArray(forecast.points)
      ? forecast.points.filter(p => validNumber(p.aqi))
      : [];

    const metrics = Array.isArray(forecast.metrics)
      ? forecast.metrics
      : [];

    if (forecast.error || points.length === 0) {
      return `
        <h4>Air quality forecast</h4>

        <div class="src">
          <b>Forecast currently unavailable</b>

          <p class="mute">
            ${escapeHTML(
              forecast.error ||
              "The backend did not return enough valid forecast points."
            )}
          </p>

          <p class="mute">
            A forecast requires usable historical PM2.5 observations.
            Other pollutant readings cannot be substituted into this
            PM2.5-based AQI forecast.
          </p>
        </div>

        <h4>Current observation</h4>

        <p>
          ${
            validNumber(S.aqi)
              ? `Latest available PM2.5-based AQI: ${escapeHTML(S.aqi)}`
              : "PM2.5-based AQI is unavailable."
          }
        </p>

        <h4>Historical data available</h4>

        <p>
          ${
            Array.isArray(S.history) && S.history.length
              ? `${S.history.length} historical AQI record(s) were returned.`
              : "No usable AQI history was returned for this station."
          }
        </p>

        <p class="mute">
          No future values are invented when the forecasting model
          does not have sufficient data.
        </p>
      `;
    }

    const chartPoints = [];

    if (validNumber(forecast.now)) {
      chartPoints.push({
        y: forecast.now,
        l: "Now"
      });
    }

    points.forEach(point => {
      chartPoints.push({
        y: point.aqi,
        l: `+${point.days}d`
      });
    });

    return `
      <h4>PM2.5-based AQI forecast</h4>

      ${line(chartPoints)}

      <table>
        <tr>
          <th>Day</th>
          <th>Predicted AQI</th>
          <th>Likely range</th>
          <th>Model error</th>
          <th>Baseline error</th>
          <th>Beats baseline?</th>
        </tr>

        ${
          points.map((point, index) => `
            <tr>
              <td>+${escapeHTML(point.days)} days</td>
              <td>${escapeHTML(point.aqi)}</td>
              <td>
                ${displayNumber(point.low)} –
                ${displayNumber(point.high)}
              </td>
              <td>
                ${displayNumber(metrics[index]?.model_mae)}
              </td>
              <td>
                ${displayNumber(metrics[index]?.same_as_now_mae)}
              </td>
              <td>
                ${metrics[index]?.beats_baseline
                  ? '<span class="tag good">Yes</span>'
                  : '<span class="tag bad">No - low confidence</span>'}
              </td>
            </tr>
          `).join("")
        }
      </table>

      <p class="mute">
        Predictions use available station history and weather inputs.
        Model errors are expressed in AQI points. Forecasts are estimates,
        not guaranteed future measurements.
      </p>
    `;
  },


  // SOURCE INVESTIGATION
  src: () => {
    const evidence = Array.isArray(S.evidence)
      ? S.evidence
      : [];

    const fires = S.fires || {};

    return `
      <p class="mute">
        Probable sources ranked by available evidence. Shares below are
        <b>indicative</b>: each source's evidence score divided by the total.
        They are not laboratory source apportionment.
      </p>

      ${shareBars()}

      ${
        evidence.length
          ? evidence.map(item => `
              <div class="src">
                <b>
                  ${escapeHTML(
                    String(item.source || "Unknown")
                      .replace(/^./, c => c.toUpperCase())
                  )}
                </b>

                <span class="tag">
                  ${escapeHTML(item.level || "Unclassified")}
                </span>

                <br>

                <span class="mute">
                  ${escapeHTML(item.why || "No explanation supplied.")}
                </span>
              </div>
            `).join("")
          : "<p class='mute'>No source evidence available.</p>"
      }

      ${trafficCard()}

      ${geospatialCard()}

      <h4>🔥 NASA FIRMS Hotspot Investigation</h4>

      ${
        fires.status === "success"
          ? `
            <div class="src">
              <b>${escapeHTML(fires.count)} satellite detection(s)</b>

              <br>

              <span class="mute">
                Source: ${escapeHTML(fires.source || "NASA FIRMS")}
                <br>
                Search radius: ${displayNumber(fires.radius_km, " km")}
                <br>
                Period: ${displayNumber(fires.days_checked, " day(s)")}
                <br>
                Potentially upwind:
                ${displayNumber(fires.potentially_upwind_count)}
                <br>
                Wind direction:
                ${displayNumber(fires.wind_direction_degrees, "°")}
              </span>
            </div>

            ${
              Array.isArray(fires.detections) &&
              fires.detections.length
                ? `
                  <p class="mute">
                    Select a detection to highlight its location.
                    Dashed lines show geographic separation, not
                    a smoke-dispersion path.
                  </p>

                  ${
                    fires.detections.map((fire, index) => `
                      <div class="src hotspot-card">
                        <b>🔥 Hotspot ${index + 1}</b>

                        <span class="tag">
                          ${escapeHTML(windLabel(fire))}
                        </span>

                        <br>

                        <span class="mute">
                          Distance:
                          ${displayNumber(fire.distance_km, " km")}
                          <br>

                          Bearing from station:
                          ${displayNumber(fire.bearing_degrees, "°")}
                          <br>

                          Confidence:
                          ${escapeHTML(fire.confidence || "Unavailable")}
                          <br>

                          FRP:
                          ${displayNumber(fire.frp, " MW")}
                          <br>

                          Date/time (UTC):
                          ${escapeHTML(fire.date || "Unavailable")}
                          ${escapeHTML(fire.time_utc || "")}
                          <br>

                          Satellite:
                          ${escapeHTML(fire.satellite || "Unavailable")}
                          <br>

                          Coordinates:
                          ${escapeHTML(fire.latitude)},
                          ${escapeHTML(fire.longitude)}
                          <br>

                          ${escapeHTML(
                            fire.wind_relation?.explanation ||
                            "Wind relationship unavailable."
                          )}
                        </span>

                        <br>

                        <button
                          type="button"
                          class="hotspot-focus"
                          data-hotspot-index="${index}"
                        >
                          Show on map
                        </button>
                      </div>
                    `).join("")
                  }
                `
                : `
                  <p class="mute">
                    No satellite detections were returned within
                    this search radius and period.
                  </p>
                `
            }

            <p class="mute">
              ${escapeHTML(fires.interpretation || "")}
            </p>
          `
          : `
            <p class="mute">
              NASA FIRMS data unavailable:
              ${escapeHTML(
                fires.message || "No details supplied."
              )}
            </p>
          `
      }

      <p class="mute">
        Satellite thermal detections are potential fire indicators.
        Upwind alignment is a directional screening result.
        Neither proves waste burning, smoke transport or a causal
        contribution to local pollution.
      </p>
    `;
  },


  // WHAT-IF
  wi: () => {
    const result = getWhatIfWeights();

    if (!validNumber(S.aqi)) {
      return `
        <h4>What-if simulation</h4>

        <p class="mute">
          The simulation cannot run because this station does not
          currently have a valid PM2.5-based AQI.
        </p>
      `;
    }

    return `
      <p class="mute">
        Adjust the assumed reduction for each source.
        The resulting AQI is an illustrative scenario, not a
        measured prediction of actual pollution changes.
      </p>

      ${
        result.fallback
          ? `
            <p class="mute">
              Illustrative default weights are being used because
              source weights were not supplied by the backend.
              These are not measured source contributions.
            </p>
          `
          : `
            <p class="mute">
              Weights are normalized from backend evidence scores.
              They are not chemical source-apportionment measurements.
            </p>
          `
      }

      <div class="whatif-sliders">
        ${
          Object.entries(result.weights).map(([key, weight]) => `
            <label class="sl">
              <span>${escapeHTML(key)}</span>

              <input
                type="range"
                min="0"
                max="100"
                step="5"
                value="0"
                data-weight="${weight}"
              >

              <output>0%</output>
            </label>
          `).join("")
        }
      </div>

      <h3 id="sim">
        Illustrative AQI: ${escapeHTML(S.aqi)}
      </h3>

      <p class="mute">
        Assumption: 75% of AQI responds to simulated local-source
        reductions. This simplified model does not simulate
        atmospheric chemistry, weather changes or pollutant transport.
      </p>
    `;
  },


  // ALERTS
  al: () => {
    const alerts = Array.isArray(S.alerts)
      ? S.alerts
      : [];

    return `
      ${
        alerts.length
          ? alerts.map(alert =>
              `<p>⚠️ ${escapeHTML(alert)}</p>`
            ).join("")
          : "<p>No alerts for this station.</p>"
      }

      <h4>Citizens</h4>

      <p>
        ${escapeHTML(
          S.health || "No health guidance available."
        )}
      </p>

      <h4>Authorities</h4>

      <p>
        ${escapeHTML(
          S.authority || "No authority action available."
        )}
      </p>
    `;
  }
};


// --------------------------------------------------
// TAB LABELS
// --------------------------------------------------

const names = {
  now: "Now",
  fc: "Forecast",
  src: "Sources",
  wi: "What-if",
  al: "Alerts"
};


// --------------------------------------------------
// DISPLAY SELECTED STATION
// --------------------------------------------------

function show(tabName) {
  if (!S || !tabs[tabName]) return;

  activeTab = tabName;

  const aqiAvailable = validNumber(S.aqi);

  $("#panel").innerHTML = `
    <h2 style="margin:0">
      ${escapeHTML(S.name)}
    </h2>

    <div style="
      display:flex;
      gap:14px;
      align-items:flex-end;
      margin-top:8px
    ">
      <div
        class="big"
        style="color:${escapeHTML(S.color || "#777777")}"
      >
        ${aqiAvailable ? escapeHTML(S.aqi) : "N/A"}
      </div>

      <div>
        <div class="cat">
          ${escapeHTML(S.category || "Unavailable")}
        </div>

        <span class="tag">
          ${escapeHTML(S.data_type || "Unknown")}
        </span>
      </div>
    </div>

    ${
      !aqiAvailable
        ? `
          <p class="mute">
            PM2.5-based AQI is unavailable for this station.
          </p>
        `
        : ""
    }

    <div class="tabs">
      ${
        Object.entries(names).map(([key, name]) => `
          <button
            type="button"
            data-t="${key}"
            class="${key === tabName ? "on" : ""}"
          >
            ${name}
          </button>
        `).join("")
      }
    </div>

    <div id="body">
      ${tabs[tabName]()}
    </div>
  `;
}


// --------------------------------------------------
// CLICK EVENTS
// --------------------------------------------------

document.addEventListener("click", event => {
  const hotspotButton =
    event.target.closest(".hotspot-focus");

  if (hotspotButton && S) {
    focusHotspot(
      Number(hotspotButton.dataset.hotspotIndex)
    );
    return;
  }

  const geoButton =
    event.target.closest("#show-geospatial-map");

  if (geoButton && S) {
    geospatialLayer.addTo(map);

    const station = stationCoordinates.get(String(S.id));

    if (station) {
      map.setView(
        [station.lat, station.lon],
        Math.max(map.getZoom(), 12)
      );
    }

    return;
  }

  const tabButton =
    event.target.closest(".tabs button");

  if (tabButton && S) {
    show(tabButton.dataset.t);
  }
});


// --------------------------------------------------
// WHAT-IF SLIDER EVENTS
// --------------------------------------------------

document.addEventListener("input", event => {
  if (
    !event.target.matches("#body input[type='range']") ||
    !S
  ) {
    return;
  }

  updateWhatIf();
});


// --------------------------------------------------
// REFRESH NASA FIRMS EVERY 30 MINUTES
// --------------------------------------------------

setInterval(loadFireHotspots, 30 * 60 * 1000);


// --------------------------------------------------
// START APPLICATION
// --------------------------------------------------

// --------------------------------------------------
// LOCATION SEARCH (TomTom)
// --------------------------------------------------

function nearestStationId(lat, lon) {
  let best = null;
  let bestD = Infinity;

  stationCoordinates.forEach((c, id) => {
    const d = (c.lat - lat) ** 2 + ((c.lon - lon) * Math.cos(lat * Math.PI / 180)) ** 2;
    if (d < bestD) { bestD = d; best = id; }
  });

  // ~0.5 degree (about 55 km) cut-off
  return bestD < 0.25 ? best : null;
}

const searchForm = $("#search-form");

if (searchForm) {
  searchForm.addEventListener("submit", async event => {
    event.preventDefault();

    const q = $("#search-input").value.trim();
    const box = $("#search-results");

    if (!q) return;

    box.innerHTML = "<div class='sr-item mute'>Searching...</div>";

    try {
      const res = await api("/api/search-location?q=" + encodeURIComponent(q));
      const results = (res.results || []).filter(r => r.position);

      if (!results.length) {
        box.innerHTML = "<div class='sr-item mute'>No places found.</div>";
        return;
      }

      box.innerHTML = results.map((r, i) => `
        <button type="button" class="sr-item" data-i="${i}">
          ${escapeHTML(r.address?.freeformAddress || r.poi?.name || "Place")}
        </button>`).join("");

      box.onclick = e => {
        const b = e.target.closest(".sr-item[data-i]");
        if (!b) return;
        const r = results[Number(b.dataset.i)];
        const { lat, lon } = r.position;
        map.setView([lat, lon], 11);
        box.innerHTML = "";
        const id = nearestStationId(lat, lon);
        if (id) load(id);
        else $("#panel").innerHTML = "<p class='hint'>No monitoring station within about 55 km of that place.</p>";
      };
    } catch (error) {
      box.innerHTML = `<div class='sr-item err'>${escapeHTML(error.message)}</div>`;
    }
  });
}

init();
