"""
Blight Contagion -- Spatial Analysis Pipeline
Performs spatial contagion analysis on Detroit vacancy data.

Steps:
  1. Spatial join DLBA parcels, demolitions, blight tickets -> census tracts
  2. Compute Moran's I spatial autocorrelation
  3. Compute LISA (Local Moran's I) cluster detection
  4. OLS regression with spatial lag variable (contagion hypothesis test)
  5. Compute Vacancy Risk Score for each tract
  6. Export web-ready GeoJSON outputs
"""

import json
import os
import math
import warnings
warnings.filterwarnings("ignore")

import numpy as np
import pandas as pd
import geopandas as gpd
from shapely.geometry import shape, Point
import libpysal
from libpysal import weights
import esda

# ─── Paths ────────────────────────────────────────────────────────────────────
BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "..", "data")
RAW = os.path.join(DATA, "raw")
os.makedirs(DATA, exist_ok=True)


# ─── 1. Load Base Data ────────────────────────────────────────────────────────
print("[1] Loading data...")

tracts = gpd.read_file(os.path.join(DATA, "mcm_vacancy.geojson"))
tracts = tracts.to_crs("EPSG:4326")
tracts_proj = tracts.to_crs("EPSG:26917")  # UTM Zone 17N for distance calcs
print(f"    Tracts: {len(tracts)} census tracts")

dlba = gpd.read_file(os.path.join(RAW, "dlba_parcels.geojson"))
dlba = dlba[dlba.geometry.notnull()]
dlba = dlba.to_crs("EPSG:4326")
print(f"    DLBA parcels: {len(dlba)} records")

demos = gpd.read_file(os.path.join(RAW, "demolitions.geojson"))
demos = demos[demos.geometry.notnull()]
demos = demos.to_crs("EPSG:4326")
print(f"    Demolitions: {len(demos)} records")

blight = gpd.read_file(os.path.join(RAW, "blight_tickets.geojson"))
blight = blight[blight.geometry.notnull()]
blight = blight.to_crs("EPSG:4326")
print(f"    Blight tickets: {len(blight)} records")


# ─── 2. Spatial Join: Count Points in Each Tract ─────────────────────────────
print("\n[2] Spatial joins (counting features per tract)...")

# DLBA parcel count per tract (proxy for current vacancy)
dlba_join = gpd.sjoin(dlba[["geometry"]], tracts[["GEOID10", "geometry"]],
                      how="left", predicate="within")
dlba_counts = dlba_join.groupby("GEOID10").size().reset_index(name="dlba_count")
tracts = tracts.merge(dlba_counts, on="GEOID10", how="left")
tracts["dlba_count"] = tracts["dlba_count"].fillna(0).astype(int)
print(f"    DLBA: max={tracts['dlba_count'].max()}, mean={tracts['dlba_count'].mean():.1f}")

# Demolition count per tract
demo_join = gpd.sjoin(demos[["geometry"]], tracts[["GEOID10", "geometry"]],
                      how="left", predicate="within")
demo_counts = demo_join.groupby("GEOID10").size().reset_index(name="demo_count")
tracts = tracts.merge(demo_counts, on="GEOID10", how="left")
tracts["demo_count"] = tracts["demo_count"].fillna(0).astype(int)
print(f"    Demos: max={tracts['demo_count'].max()}, mean={tracts['demo_count'].mean():.1f}")

# Blight ticket count per tract
blight_join = gpd.sjoin(blight[["geometry"]], tracts[["GEOID10", "geometry"]],
                        how="left", predicate="within")
blight_counts = blight_join.groupby("GEOID10").size().reset_index(name="blight_count")
tracts = tracts.merge(blight_counts, on="GEOID10", how="left")
tracts["blight_count"] = tracts["blight_count"].fillna(0).astype(int)
print(f"    Blight: max={tracts['blight_count'].max()}, mean={tracts['blight_count'].mean():.1f}")

# Area-normalized densities (per km2)
tracts_proj_area = tracts.to_crs("EPSG:26917")
tracts["area_km2"] = tracts_proj_area.geometry.area / 1e6
tracts["dlba_density"] = tracts["dlba_count"] / tracts["area_km2"].clip(lower=0.01)
tracts["demo_density"] = tracts["demo_count"] / tracts["area_km2"].clip(lower=0.01)
tracts["blight_density"] = tracts["blight_count"] / tracts["area_km2"].clip(lower=0.01)

# Composite MCM vacancy score (weighted)
tracts["mcm_vacancy_pct"] = (
    tracts["Pct_Likely_Vacant"].fillna(0) * 2 +
    tracts["Pct_VeryLikely_Vacant"].fillna(0) * 3 +
    tracts["Pct_Potentially_Vacant"].fillna(0) * 1
).clip(upper=100)


# ─── 3. Spatial Weights Matrix ────────────────────────────────────────────────
print("\n[3] Building spatial weights matrix (Queen contiguity)...")
# Use projected tracts for weights
tracts_w = tracts.reset_index(drop=True)
try:
    w = weights.Queen.from_dataframe(tracts_w, silence_warnings=True)
    w.transform = "r"  # row-standardize
    print(f"    Weights: {w.n} units, avg {w.mean_neighbors:.1f} neighbors")
except Exception as e:
    print(f"    Queen failed ({e}), falling back to KNN-8")
    w = weights.KNN.from_dataframe(tracts_w, k=8, silence_warnings=True)
    w.transform = "r"


# ─── 4. Spatial Autocorrelation (Moran's I) ───────────────────────────────────
print("\n[4] Moran's I spatial autocorrelation tests...")

metrics = {
    "dlba_density": "DLBA (Current Vacancy) Density",
    "demo_density": "Demolition Density",
    "blight_density": "Blight Ticket Density",
    "mcm_vacancy_pct": "MCM Vacancy % (2013-14 Survey)",
}
morans = {}
for col, label in metrics.items():
    y = tracts_w[col].fillna(0).values
    mi = esda.Moran(y, w, permutations=999)
    morans[col] = {"I": mi.I, "p_sim": mi.p_sim, "z_norm": mi.z_norm}
    sig = "***" if mi.p_sim < 0.001 else "**" if mi.p_sim < 0.01 else "*" if mi.p_sim < 0.05 else ""
    print(f"    {label}:")
    print(f"      Moran's I = {mi.I:.4f}, p = {mi.p_sim:.4f} {sig}")


# ─── 5. LISA (Local Moran's I) — Cluster Detection ────────────────────────────
print("\n[5] LISA cluster detection (Local Moran's I on DLBA vacancy density)...")
y_dlba = tracts_w["dlba_density"].fillna(0).values
lisa = esda.Moran_Local(y_dlba, w, permutations=999, seed=42)

# Cluster labels: 1=HH, 2=LH, 3=LL, 4=HL (significant only)
cluster_map = {0: "Not Significant", 1: "Hot Spot (High-High)",
               2: "Spatial Outlier (Low-High)", 3: "Cold Spot (Low-Low)",
               4: "Spatial Outlier (High-Low)"}
tracts_w["lisa_q"] = lisa.q
tracts_w["lisa_p"] = lisa.p_sim
tracts_w["lisa_sig"] = (lisa.p_sim < 0.05).astype(int)
tracts_w["cluster_type"] = [
    cluster_map[q * sig] for q, sig in zip(lisa.q, (lisa.p_sim < 0.05).astype(int))
]
sig_counts = tracts_w["cluster_type"].value_counts()
print(f"    Significant clusters (p<0.05):")
for name, cnt in sig_counts.items():
    if name != "Not Significant":
        print(f"      {name}: {cnt} tracts")


# ─── 6. Spatial Lag Variable (Contagion Metric) ───────────────────────────────
print("\n[6] Computing spatial lag (contagion pressure)...")
y_dlba_norm = (y_dlba - y_dlba.mean()) / (y_dlba.std() + 1e-9)
spatial_lag = weights.lag_spatial(w, y_dlba)
tracts_w["dlba_spatial_lag"] = spatial_lag
tracts_w["dlba_spatial_lag_norm"] = (
    (spatial_lag - spatial_lag.mean()) / (spatial_lag.std() + 1e-9)
)
print(f"    Lag correlation with DLBA density: r={np.corrcoef(y_dlba, spatial_lag)[0,1]:.4f}")


# ─── 7. Risk Score Model (OLS with Spatial Lag) ───────────────────────────────
print("\n[7] Risk Score Model...")

from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import LinearRegression

features = ["mcm_vacancy_pct", "demo_density", "blight_density",
            "dlba_spatial_lag_norm"]
X_df = tracts_w[features].fillna(0)
y_val = tracts_w["dlba_density"].fillna(0).values

scaler = StandardScaler()
X_scaled = scaler.fit_transform(X_df)

model = LinearRegression()
model.fit(X_scaled, y_val)
y_pred = model.predict(X_scaled)

r2 = 1 - np.sum((y_val - y_pred)**2) / np.sum((y_val - y_val.mean())**2)
print(f"    R² = {r2:.4f}")
for feat, coef in zip(features, model.coef_):
    print(f"      {feat}: coef={coef:.4f}")

# Risk score: normalize predicted values to 0-100
y_pred_clipped = np.clip(y_pred, 0, None)
if y_pred_clipped.max() > 0:
    risk_raw = y_pred_clipped / y_pred_clipped.max() * 100
else:
    risk_raw = np.zeros_like(y_pred)

# Also add spatial lag component for "contagion risk"
lag_norm = tracts_w["dlba_spatial_lag_norm"].values
lag_norm_clipped = np.clip(lag_norm, 0, None)
lag_score = lag_norm_clipped / (lag_norm_clipped.max() + 1e-9) * 100

# Final risk score: 60% model prediction + 40% spatial contagion pressure
risk_score = 0.6 * risk_raw + 0.4 * lag_score
tracts_w["risk_score"] = np.round(risk_score, 1)
tracts_w["risk_category"] = pd.cut(
    tracts_w["risk_score"],
    bins=[-1, 20, 40, 60, 80, 101],
    labels=["Very Low", "Low", "Moderate", "High", "Very High"]
)
print(f"    Risk score distribution:")
print(tracts_w["risk_category"].value_counts().to_string())


# ─── 8. Export Web-Ready GeoJSON ──────────────────────────────────────────────
print("\n[8] Exporting web-ready files...")

# Round numeric columns
for col in ["dlba_density", "demo_density", "blight_density",
            "dlba_spatial_lag", "dlba_spatial_lag_norm", "area_km2",
            "mcm_vacancy_pct"]:
    tracts_w[col] = tracts_w[col].round(2)

# Keep only needed columns for web
keep_cols = [
    "GEOID10", "NAMELSAD10", "CounciDist",
    "Total_MCM_Parcel_Count", "Likely_Occupied", "Likely_Vacant",
    "VeryLikely_Vacant", "Pct_Likely_Vacant", "Pct_VeryLikely_Vacant",
    "mcm_vacancy_pct",
    "dlba_count", "dlba_density",
    "demo_count", "demo_density",
    "blight_count", "blight_density",
    "dlba_spatial_lag", "cluster_type", "lisa_sig",
    "risk_score", "risk_category",
    "area_km2", "geometry"
]
keep_cols = [c for c in keep_cols if c in tracts_w.columns]
web_tracts = tracts_w[keep_cols].copy()
web_tracts["risk_category"] = web_tracts["risk_category"].astype(str)

out_tracts = os.path.join(DATA, "tract_analysis.geojson")
web_tracts.to_file(out_tracts, driver="GeoJSON")
sz = os.path.getsize(out_tracts) / 1024
print(f"    tract_analysis.geojson ({sz:.0f} KB, {len(web_tracts)} tracts)")

# Recent demolitions (last 5 years from dataset)
demos_recent = demos.copy()
if "demolition_date" in demos.columns:
    # Field is stored as epoch milliseconds (int64)
    demos["demolition_date_dt"] = pd.to_datetime(
        demos["demolition_date"], unit="ms", errors="coerce")
    cutoff = pd.Timestamp("2019-01-01")
    demos_recent = demos[demos["demolition_date_dt"] >= cutoff].copy()
    demos_recent["demolition_date"] = demos_recent["demolition_date_dt"].dt.strftime("%Y-%m-%d")
demos_out = demos_recent[["address", "demolition_date", "council_district",
                           "neighborhood", "geometry"]].copy() if "demolition_date" in demos_recent.columns else demos_recent[["address","geometry"]].copy()
out_demos = os.path.join(DATA, "demolitions_recent.geojson")
demos_out.to_file(out_demos, driver="GeoJSON")
sz = os.path.getsize(out_demos) / 1024
print(f"    demolitions_recent.geojson ({sz:.0f} KB, {len(demos_out)} records)")

# Summary statistics for dashboard
moran_dlba = morans["dlba_density"]
stats = {
    "total_tracts": int(len(tracts_w)),
    "total_dlba_parcels": int(tracts_w["dlba_count"].sum()),
    "total_demolitions": int(len(demos)),
    "demolitions_since_2019": int(len(demos_recent)),
    "blight_tickets_2022plus": int(len(blight)),
    "morans_I_dlba": round(float(moran_dlba["I"]), 4),
    "morans_I_p": round(float(moran_dlba["p_sim"]), 4),
    "morans_I_z": round(float(moran_dlba["z_norm"]), 4),
    "contagion_confirmed": bool(moran_dlba["p_sim"] < 0.05 and moran_dlba["I"] > 0),
    "r_squared": round(float(r2), 4),
    "model_coefficients": {
        feat: round(float(coef), 4)
        for feat, coef in zip(features, model.coef_)
    },
    "risk_distribution": {str(k): int(v) for k, v in tracts_w["risk_category"].value_counts().items()},
    "high_risk_tracts": int((tracts_w["risk_score"] >= 60).sum()),
    "hotspot_tracts": int((tracts_w["cluster_type"] == "Hot Spot (High-High)").sum()),
    "pct_avg_vacant_mcm": round(float(tracts_w["Pct_Likely_Vacant"].fillna(0).mean()), 2),
    "spatial_lag_correlation": round(float(np.corrcoef(y_dlba, spatial_lag)[0, 1]), 4),
    "data_sources": {
        "mcm_survey": "Motor City Mapping, 2013-14 (Data Driven Detroit)",
        "dlba_parcels": "Detroit Land Bank Authority Inventory, 2025",
        "demolitions": "Completed Residential Demolitions, City of Detroit",
        "blight_tickets": "Blight Tickets 2022+, City of Detroit"
    }
}
out_stats = os.path.join(DATA, "stats.json")
with open(out_stats, "w", encoding="utf-8") as f:
    json.dump(stats, f, indent=2)
print(f"    stats.json saved")

print(f"\nAnalysis complete.")
print(f"  Contagion hypothesis: {'SUPPORTED' if stats['contagion_confirmed'] else 'NOT CONFIRMED'}")
print(f"  Moran's I = {stats['morans_I_dlba']} (p = {stats['morans_I_p']})")
print(f"  Spatial lag correlation = {stats['spatial_lag_correlation']}")
print(f"  Model R2 = {stats['r_squared']}")
