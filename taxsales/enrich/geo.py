"""Geocoding (US Census) and flood zone (FEMA NFHL) lookups. Both are free, no key needed."""
from __future__ import annotations

CENSUS = "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress"
FEMA = "https://hazards.fema.gov/arcgis/rest/services/public/NFHL/MapServer/28/query"


def geocode(http, address: str, town: str) -> tuple[float, float] | None:
    q = f"{address}, {town}, CT"
    data = http.get_json(CENSUS, params={"address": q, "benchmark": "Public_AR_Current", "format": "json"})
    matches = data.get("result", {}).get("addressMatches") or []
    if not matches:
        return None
    c = matches[0]["coordinates"]
    return float(c["y"]), float(c["x"])


def flood_zone(http, lat: float, lon: float) -> dict | None:
    data = http.get_json(FEMA, params={
        "geometry": f"{lon},{lat}", "geometryType": "esriGeometryPoint", "inSR": 4326,
        "spatialRel": "esriSpatialRelIntersects", "outFields": "FLD_ZONE,ZONE_SUBTY,SFHA_TF,STATIC_BFE",
        "returnGeometry": "false", "f": "json",
    })
    feats = data.get("features") or []
    if not feats:
        return {"zone": None, "sfha": False, "note": "no mapped flood zone at this point"}
    a = feats[0]["attributes"]
    return {
        "zone": a.get("FLD_ZONE"),
        "subtype": a.get("ZONE_SUBTY"),
        "sfha": a.get("SFHA_TF") == "T",
        "bfe": a.get("STATIC_BFE") if (a.get("STATIC_BFE") or -9999) > -9000 else None,
    }
