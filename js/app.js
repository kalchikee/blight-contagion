/* ── Blight Contagion — Interactive Map ─────────────────────────────────── */

// ── Config ──────────────────────────────────────────────────────────────────
const DATA = {
  tracts:      "data/tract_analysis.geojson",
  demolitions: "data/demolitions_recent.geojson",
  stats:       "data/stats.json",
};

const RISK_COLORS = {
  "Very Low":  "#1a1a3e",
  "Low":       "#2d3a6a",
  "Moderate":  "#f4a261",
  "High":      "#e07020",
  "Very High": "#e63946",
};

const LISA_COLORS = {
  "Hot Spot (High-High)":        "#e63946",
  "Cold Spot (Low-Low)":         "#1d3557",
  "Spatial Outlier (Low-High)":  "#f4a261",
  "Spatial Outlier (High-Low)":  "#457b9d",
  "Not Significant":             "#1e1e24",
};

const MCM_BREAKS = [0, 5, 10, 20, 35, 100];
const MCM_COLORS = ["#0d0d1a", "#1d3557", "#2d6a9f", "#f4a261", "#e63946"];

// ── Map Init ─────────────────────────────────────────────────────────────────
const map = L.map("map", {
  center: [42.35, -83.1],
  zoom: 11,
  zoomControl: true,
  preferCanvas: true,
});

L.tileLayer(
  "https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png",
  {
    attribution: '&copy; <a href="https://carto.com/">CARTO</a> &copy; OpenStreetMap',
    subdomains: "abcd",
    maxZoom: 19,
  }
).addTo(map);

// ── State ────────────────────────────────────────────────────────────────────
let tractLayer = null;
let demoLayer  = null;
let blightHeat = null;
let activeBaseLayer = "risk";
let tractData = null;
let demoData  = null;
let stats     = null;

// ── Utilities ────────────────────────────────────────────────────────────────
function fmt(n, decimals = 0) {
  if (n == null || isNaN(n)) return "—";
  return Number(n).toLocaleString(undefined, {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}

function mcmColor(pct) {
  for (let i = MCM_BREAKS.length - 2; i >= 0; i--) {
    if (pct >= MCM_BREAKS[i]) return MCM_COLORS[i];
  }
  return MCM_COLORS[0];
}

// ── Choropleth style functions ────────────────────────────────────────────────
function styleRisk(feat) {
  const cat = feat.properties.risk_category || "Very Low";
  return {
    fillColor: RISK_COLORS[cat] || "#1a1a2e",
    fillOpacity: 0.82,
    color: "#0d0d0f",
    weight: 0.5,
    opacity: 0.7,
  };
}

function styleLISA(feat) {
  const ct = feat.properties.cluster_type || "Not Significant";
  return {
    fillColor: LISA_COLORS[ct] || "#1e1e24",
    fillOpacity: feat.properties.lisa_sig ? 0.85 : 0.35,
    color: "#0d0d0f",
    weight: 0.5,
    opacity: 0.7,
  };
}

function styleMCM(feat) {
  const pct = feat.properties.mcm_vacancy_pct || 0;
  return {
    fillColor: mcmColor(pct),
    fillOpacity: 0.82,
    color: "#0d0d0f",
    weight: 0.5,
    opacity: 0.7,
  };
}

// ── Tract interaction ─────────────────────────────────────────────────────────
let highlighted = null;

function onTractClick(e) {
  const p = e.target.feature.properties;
  showTractInfo(p);

  if (highlighted) highlighted.setStyle({ weight: 0.5, color: "#0d0d0f" });
  e.target.setStyle({ weight: 2, color: "#ffffff" });
  highlighted = e.target;
}

function onTractHover(e) {
  if (e.target !== highlighted) {
    e.target.setStyle({ weight: 1.5, color: "#aaaacc" });
  }
}

function onTractOut(e) {
  if (e.target !== highlighted) {
    e.target.setStyle({ weight: 0.5, color: "#0d0d0f" });
  }
}

function makeTractLayer(styleFunc) {
  return L.geoJSON(tractData, {
    style: styleFunc,
    onEachFeature: (feat, layer) => {
      layer.on({ click: onTractClick, mouseover: onTractHover, mouseout: onTractOut });
    },
  });
}

// ── Layer switching ──────────────────────────────────────────────────────────
function setBaseLayer(mode) {
  activeBaseLayer = mode;
  if (tractLayer) map.removeLayer(tractLayer);

  let styleFunc, legendConfig;
  if (mode === "risk") {
    styleFunc = styleRisk;
    legendConfig = buildRiskLegend;
  } else if (mode === "lisa") {
    styleFunc = styleLISA;
    legendConfig = buildLISALegend;
  } else {
    styleFunc = styleMCM;
    legendConfig = buildMCMLegend;
  }

  tractLayer = makeTractLayer(styleFunc).addTo(map);

  // Keep demolition/blight overlays on top
  if (demoLayer && map.hasLayer(demoLayer)) {
    demoLayer.bringToFront();
  }

  document.querySelectorAll(".layer-toggle").forEach(el => el.classList.remove("active"));
  document.getElementById(`toggle-${mode}`).classList.add("active");

  legendConfig();
}

// ── Legend builders ──────────────────────────────────────────────────────────
function buildLegend(title, items) {
  document.getElementById("legend-title").textContent = title;
  const body = document.getElementById("legend-body");
  body.innerHTML = items
    .map(([color, label]) =>
      `<div class="legend-item">
        <div class="legend-swatch" style="background:${color}"></div>
        <span>${label}</span>
      </div>`
    )
    .join("");
}

function buildRiskLegend() {
  buildLegend("Vacancy Risk Score", [
    [RISK_COLORS["Very High"], "Very High (80–100)"],
    [RISK_COLORS["High"],      "High (60–80)"],
    [RISK_COLORS["Moderate"],  "Moderate (40–60)"],
    [RISK_COLORS["Low"],       "Low (20–40)"],
    [RISK_COLORS["Very Low"],  "Very Low (0–20)"],
  ]);
}

function buildLISALegend() {
  buildLegend("LISA Clusters (p < 0.05)", [
    [LISA_COLORS["Hot Spot (High-High)"],        "Hot Spot — High-High"],
    [LISA_COLORS["Spatial Outlier (High-Low)"],  "Outlier — High-Low"],
    [LISA_COLORS["Spatial Outlier (Low-High)"],  "Outlier — Low-High"],
    [LISA_COLORS["Cold Spot (Low-Low)"],         "Cold Spot — Low-Low"],
    [LISA_COLORS["Not Significant"],             "Not Significant"],
  ]);
}

function buildMCMLegend() {
  buildLegend("MCM Vacancy % (2013–14)", [
    [MCM_COLORS[4], "> 35%"],
    [MCM_COLORS[3], "20–35%"],
    [MCM_COLORS[2], "10–20%"],
    [MCM_COLORS[1], "5–10%"],
    [MCM_COLORS[0], "< 5%"],
  ]);
}

// ── Demolition overlay ───────────────────────────────────────────────────────
function toggleDemos(show) {
  if (!demoData) return;
  if (show && !demoLayer) {
    demoLayer = L.geoJSON(demoData, {
      pointToLayer: (feat, latlng) =>
        L.circleMarker(latlng, {
          radius: 3,
          fillColor: "#ffd166",
          color: "transparent",
          fillOpacity: 0.7,
          weight: 0,
        }),
      onEachFeature: (feat, layer) => {
        const p = feat.properties;
        layer.bindPopup(
          `<strong>${p.address || "Unknown"}</strong><br/>
           Demolished: ${p.demolition_date || "Unknown"}<br/>
           ${p.neighborhood ? "Neighborhood: " + p.neighborhood : ""}`,
          { maxWidth: 200 }
        );
      },
    });
  }
  if (show) {
    if (!map.hasLayer(demoLayer)) demoLayer.addTo(map);
  } else {
    if (demoLayer && map.hasLayer(demoLayer)) map.removeLayer(demoLayer);
  }
}

// ── Blight heatmap ───────────────────────────────────────────────────────────
function toggleBlight(show) {
  if (!tractData) return;
  if (show && !blightHeat) {
    // Build heatmap from tract centroids weighted by blight density
    const pts = tractData.features
      .map(f => {
        const coords = f.geometry;
        if (!coords) return null;
        // Compute rough centroid from geometry
        const centroid = getCentroid(f.geometry);
        const bd = f.properties.blight_density || 0;
        return bd > 0 ? [centroid[1], centroid[0], Math.min(bd / 200, 1)] : null;
      })
      .filter(Boolean);
    blightHeat = L.heatLayer(pts, {
      radius: 35, blur: 25, maxZoom: 14,
      gradient: { 0.1: "#06d6a0", 0.5: "#0077b6", 0.9: "#e63946" },
    });
  }
  if (show) {
    if (blightHeat && !map.hasLayer(blightHeat)) blightHeat.addTo(map);
  } else {
    if (blightHeat && map.hasLayer(blightHeat)) map.removeLayer(blightHeat);
  }
}

function getCentroid(geometry) {
  // Simple centroid for polygons
  if (!geometry) return [0, 0];
  const coords = geometry.coordinates;
  if (geometry.type === "Polygon") {
    const ring = coords[0];
    const x = ring.reduce((s, c) => s + c[0], 0) / ring.length;
    const y = ring.reduce((s, c) => s + c[1], 0) / ring.length;
    return [x, y];
  }
  if (geometry.type === "MultiPolygon") {
    const ring = coords[0][0];
    const x = ring.reduce((s, c) => s + c[0], 0) / ring.length;
    const y = ring.reduce((s, c) => s + c[1], 0) / ring.length;
    return [x, y];
  }
  return coords[0] || [0, 0];
}

// ── Tract info panel ─────────────────────────────────────────────────────────
function showTractInfo(p) {
  document.getElementById("info-default").style.display = "none";
  document.getElementById("info-tract").style.display = "block";

  document.getElementById("tract-name").textContent =
    p.NAMELSAD10 || `Tract ${p.GEOID10}`;

  const badge = document.getElementById("tract-risk-badge");
  const cat = p.risk_category || "Unknown";
  badge.textContent = `Risk: ${cat}`;
  badge.style.background = RISK_COLORS[cat] || "#333";
  badge.style.color = ["Very Low", "Low"].includes(cat) ? "#ccc" : "#fff";

  const rows = [
    ["Risk Score",          `${fmt(p.risk_score, 1)} / 100`],
    ["LISA Cluster",        p.cluster_type || "—"],
    ["DLBA Vacant Parcels", fmt(p.dlba_count)],
    ["DLBA Density (km²)",  fmt(p.dlba_density, 1)],
    ["Demolitions",         fmt(p.demo_count)],
    ["Demo Density (km²)",  fmt(p.demo_density, 1)],
    ["Blight Tickets",      fmt(p.blight_count)],
    ["Contagion Pressure",  fmt(p.dlba_spatial_lag, 1)],
    ["MCM Vacancy %",       `${fmt(p.mcm_vacancy_pct, 1)}%`],
    ["Likely Vacant (MCM)", fmt(p.Likely_Vacant)],
    ["Very Likely Vacant",  fmt(p.VeryLikely_Vacant)],
    ["Council District",    p.CounciDist || "—"],
    ["Area (km²)",          fmt(p.area_km2, 2)],
    ["Census Tract ID",     p.GEOID10 || "—"],
  ];

  document.getElementById("tract-table").innerHTML = rows
    .map(([label, val]) => `<tr><td>${label}</td><td>${val}</td></tr>`)
    .join("");
}

window.clearTractInfo = function () {
  document.getElementById("info-default").style.display = "block";
  document.getElementById("info-tract").style.display = "none";
  if (highlighted) {
    highlighted.setStyle({ weight: 0.5, color: "#0d0d0f" });
    highlighted = null;
  }
};

// ── Stat bar ─────────────────────────────────────────────────────────────────
function populateStats(s) {
  document.getElementById("stat-morans").textContent = s.morans_I_dlba.toFixed(4);
  document.getElementById("stat-p").textContent = `${s.morans_I_p.toFixed(3)}`;
  document.getElementById("stat-r2").textContent  = s.r_squared.toFixed(3);
  document.getElementById("stat-dlba").textContent =
    (s.total_dlba_parcels / 1000).toFixed(1) + "k";
  document.getElementById("stat-demos").textContent =
    (s.total_demolitions / 1000).toFixed(1) + "k";
  document.getElementById("stat-verdict").textContent =
    s.contagion_confirmed ? "CONFIRMED" : "NOT CONFIRMED";

  document.getElementById("finding-verdict").textContent =
    s.contagion_confirmed
      ? "SUPPORTED — vacancy clusters significantly"
      : "NOT CONFIRMED at p < 0.05";

  document.getElementById("finding-morans").textContent =
    `I = ${s.morans_I_dlba.toFixed(4)}, p = ${s.morans_I_p.toFixed(3)}, z = ${s.morans_I_z.toFixed(2)}`;

  document.getElementById("finding-lag").textContent =
    `r = ${s.spatial_lag_correlation.toFixed(4)} (neighbor vacancy)`;

  document.getElementById("finding-model").textContent =
    `R² = ${s.r_squared.toFixed(4)} (OLS + spatial lag)`;

  document.getElementById("finding-hotspots").textContent =
    `${s.hotspot_tracts} hot-spot tracts, ${s.high_risk_tracts} high-risk tracts`;

  const srcList = document.getElementById("source-list");
  Object.entries(s.data_sources).forEach(([, val]) => {
    const li = document.createElement("li");
    li.textContent = val;
    srcList.appendChild(li);
  });
}

// ── Main loader ───────────────────────────────────────────────────────────────
async function loadData() {
  try {
    const [tractsResp, demosResp, statsResp] = await Promise.all([
      fetch(DATA.tracts),
      fetch(DATA.demolitions),
      fetch(DATA.stats),
    ]);

    [tractData, demoData, stats] = await Promise.all([
      tractsResp.json(),
      demosResp.json(),
      statsResp.json(),
    ]);

    populateStats(stats);
    setBaseLayer("risk");
    buildRiskLegend();

    // Wire up layer controls
    document.querySelectorAll("input[name='base-layer']").forEach(radio => {
      radio.addEventListener("change", e => setBaseLayer(e.target.value));
    });

    document.getElementById("cb-demos").addEventListener("change", e => {
      document.getElementById("toggle-demos").classList.toggle("active", e.target.checked);
      toggleDemos(e.target.checked);
    });

    document.getElementById("cb-blight").addEventListener("change", e => {
      document.getElementById("toggle-blight").classList.toggle("active", e.target.checked);
      toggleBlight(e.target.checked);
    });

    // Hide loading screen
    document.getElementById("loading").style.display = "none";

  } catch (err) {
    console.error("Data load error:", err);
    document.querySelector(".loading-text").textContent =
      "Error loading data. Check console for details.";
  }
}

loadData();
