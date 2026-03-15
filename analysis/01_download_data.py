"""
Blight Contagion -- Data Download Script
Downloads all required Detroit datasets from ArcGIS REST APIs.
"""

import urllib.request
import urllib.parse
import ssl
import json
import os
import time

ctx = ssl.create_default_context()
D3_BASE = "https://services2.arcgis.com/HsXtOCMp1Nis1Ogr/arcgis/rest/services"
CITY_BASE = "https://services2.arcgis.com/qvkbeam7Wirps6zC/arcgis/rest/services"
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")
os.makedirs(DATA_DIR, exist_ok=True)


def esri_to_geojson_geometry(esri_geom):
    """Convert ESRI JSON geometry to GeoJSON geometry."""
    if not esri_geom:
        return None
    if "x" in esri_geom and "y" in esri_geom:
        return {"type": "Point", "coordinates": [esri_geom["x"], esri_geom["y"]]}
    if "rings" in esri_geom:
        rings = esri_geom["rings"]
        if len(rings) == 1:
            return {"type": "Polygon", "coordinates": rings}
        return {"type": "MultiPolygon", "coordinates": [[r] for r in rings]}
    if "paths" in esri_geom:
        return {"type": "MultiLineString", "coordinates": esri_geom["paths"]}
    return None


def arcgis_query(base, service, layer, where, out_fields,
                 return_geometry, result_offset, result_count):
    url = (f"{base}/{service}/FeatureServer/{layer}/query"
           f"?where={urllib.parse.quote(where)}"
           f"&outFields={urllib.parse.quote(out_fields)}"
           f"&returnGeometry={'true' if return_geometry else 'false'}"
           f"&outSR=4326"
           f"&f=json"
           f"&resultOffset={result_offset}"
           f"&resultRecordCount={result_count}")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30, context=ctx) as r:
        return json.loads(r.read())


def download_all_pages(base, service, layer=0, where="1=1", out_fields="*",
                       return_geometry=True, page_size=1000):
    """Paginate through all records using ArcGIS JSON format."""
    all_features = []
    offset = 0
    print(f"  Downloading {service}...", end="", flush=True)
    while True:
        data = arcgis_query(base, service, layer, where, out_fields,
                            return_geometry, offset, page_size)
        if "error" in data:
            print(f" ERROR: {data['error']}")
            break
        features = data.get("features", [])
        # Convert to GeoJSON-like features
        for f in features:
            geojson_feat = {
                "type": "Feature",
                "properties": f.get("attributes", {}),
                "geometry": esri_to_geojson_geometry(f.get("geometry")) if return_geometry else None
            }
            all_features.append(geojson_feat)
        print(f" {len(all_features)}", end="", flush=True)
        exceeded = data.get("exceededTransferLimit", False)
        if not exceeded:
            break
        offset += len(features)
        time.sleep(0.3)
    print(f" -> {len(all_features)} total")
    return {"type": "FeatureCollection", "features": all_features}


def save_geojson(data, filename):
    path = os.path.join(DATA_DIR, filename)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)
    size_kb = os.path.getsize(path) / 1024
    print(f"  Saved {filename} ({size_kb:.0f} KB, {len(data['features'])} features)")
    return path


# === 1. MCM Vacancy Index by Census Tract (2013-14 survey) ===================
print("\n[1] MCM Vacancy Index (census tract level)...")
mcm = download_all_pages(
    D3_BASE, "MCM_VacancyIndex_Aggregated_11192014",
    out_fields="GEOID10,NAMELSAD10,Likely_Occupied,Potentially_Vacant,"
               "Likely_Vacant,VeryLikely_Vacant,Total_MCM_Parcel_Count,"
               "Pct_Likely_Occupied,Pct_Potentially_Vacant,Pct_Likely_Vacant,"
               "Pct_VeryLikely_Vacant,CounciDist",
)
save_geojson(mcm, "mcm_vacancy.geojson")

# === 2. Completed Residential Demolitions =====================================
print("\n[2] Completed Residential Demolitions...")
demolitions = download_all_pages(
    CITY_BASE, "Completed_Residential_Demolitions",
    out_fields="address,parcel_id,demolition_date,funding_source,"
               "council_district,neighborhood,price",
)
save_geojson(demolitions, "demolitions.geojson")

# === 3. Blight Tickets (2015+) ================================================
print("\n[3] Blight Tickets (2015-present)...")
blight = download_all_pages(
    CITY_BASE, "blight_tickets",
    where="ticket_issued_date >= '2015-01-01'",
    out_fields="ticket_id,address,ordinance_description,ticket_issued_date,"
               "disposition,neighborhood,council_district",
)
save_geojson(blight, "blight_tickets.geojson")

# === 4. Tax Foreclosures 2002-2019 (no geometry) ==============================
print("\n[4] Tax Foreclosures 2002-2019...")
foreclosures = download_all_pages(
    D3_BASE, "Detroit_Tax_Foreclosures_2002_through_2019",
    return_geometry=False,
    out_fields="prop_addr,prop_parcelnum,F2010,F2011,F2012,F2013,F2014,"
               "F2015,F2016,F2017,F2018,F2019",
)
records = [f["properties"] for f in foreclosures.get("features", [])]
path = os.path.join(DATA_DIR, "tax_foreclosures.json")
with open(path, "w", encoding="utf-8") as f:
    json.dump(records, f)
size_kb = os.path.getsize(path) / 1024
print(f"  Saved tax_foreclosures.json ({size_kb:.0f} KB, {len(records)} records)")

# === 5. DLBA-Owned Parcels (current) ==========================================
print("\n[5] DLBA-Owned Parcels...")
dlba = download_all_pages(
    D3_BASE, "Detroit_parcels_current_20250807_DLBAowned_parceljoin",
    out_fields="parcel_id,address,year_built,use_code_d,neighborho,"
               "DLBA_Inventory_Status,Latitude,Longitude,amt_assess",
)
save_geojson(dlba, "dlba_parcels.geojson")

# === 6. Detroit Blocks Vacancy Index ==========================================
print("\n[6] Detroit Blocks Vacancy Index...")
blocks_vac = download_all_pages(
    D3_BASE, "DetroitBlocks_withVacancyIndex",
    out_fields="*",
)
save_geojson(blocks_vac, "blocks_vacancy.geojson")

print("\nAll downloads complete.")
