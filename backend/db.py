"""Database connection (PostgreSQL + PostGIS) and the few queries we need.

FALLBACK: if PostgreSQL is not reachable when the backend starts, FlowWatch
keeps running without it. Nothing is stored, the map comes straight from
config/venue.yaml and the nearest-lot search uses the same ground-distance
maths in Python. The dashboard shows "database: offline (in-memory mode)".
"""
import json
import math
import os
from pathlib import Path

import yaml

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://flowwatch:flowwatch@127.0.0.1:5432/flowwatch")

try:   # the PostgreSQL driver may be missing or blocked on some PCs -> in-memory mode
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool
    pool = ConnectionPool(DATABASE_URL, min_size=1, max_size=8, open=False,
                          kwargs={"row_factory": dict_row, "autocommit": True})
except Exception as _e:
    print(f"[db] PostgreSQL driver not available ({_e.__class__.__name__}): in-memory mode")
    pool = None


ONLINE = False
PROJECT = Path(__file__).resolve().parent.parent


def open_pool(required=True):
    """Connect to PostgreSQL. With required=False a failure switches to in-memory mode."""
    global ONLINE
    try:
        if pool is None:
            raise RuntimeError("no PostgreSQL driver")
        pool.open(wait=True, timeout=6)
        ONLINE = True
    except Exception as e:
        if required:
            raise
        try:
            pool.close()
        except Exception:
            pass
        ONLINE = False
        print(f"[db] PostgreSQL not reachable ({e.__class__.__name__}). Running WITHOUT a database (in-memory mode).")


def close_pool():
    if ONLINE:
        pool.close()


def query(sql, params=None):
    if not ONLINE:
        return []
    with pool.connection() as conn:
        return conn.execute(sql, params).fetchall()


def execute(sql, params=None):
    if not ONLINE:
        return
    with pool.connection() as conn:
        conn.execute(sql, params)


def executemany(sql, rows):
    if not rows or not ONLINE:
        return
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.executemany(sql, rows)


# --- venue as GeoJSON (for the Leaflet map) -------------------------------
def _venue_from_yaml():
    """Same GeoJSON as PostGIS would return, built from the config files."""
    v = yaml.safe_load((PROJECT / "config" / "venue.yaml").read_text())
    cams = yaml.safe_load((PROJECT / "config" / "cameras.yaml").read_text())["cameras"]
    def pt(ll): return {"type": "Point", "coordinates": [ll[1], ll[0]]}
    def fc(items): return {"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": g, "properties": p} for g, p in items]}
    where = {c["id"]: c["location"] for c in v.get("cameras", [])}
    return {
        "gates": fc((pt(g["location"]), {"id": g["id"], "name": g["name"]}) for g in v["gates"]),
        "roads": fc(({"type": "LineString", "coordinates": [[b, a] for a, b in r["line"]]},
                     {"id": r["id"], "name": r["name"], "gate_id": r.get("gate")}) for r in v["roads"]),
        "lots": fc(({"type": "Polygon", "coordinates": [[[b, a] for a, b in l["polygon"] + [l["polygon"][0]]]]},
                    {"id": l["id"], "name": l["name"], "gate_id": l.get("gate"), "capacity": l["capacity"]}) for l in v["lots"]),
        "stops": fc((pt(s["location"]), {"id": s["id"], "name": s["name"]}) for s in v["shuttle_stops"]),
        "cameras": fc((pt(where[c["id"]]), {"id": c["id"], "name": c["name"], "type": c["type"], "target_id": c["target"]})
                      for c in cams if c["id"] in where),
    }


def _metres(a, b):
    """Ground distance between two [lat, lon] points (haversine)."""
    r = 6371000
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def venue_geojson():
    if not ONLINE:
        return _venue_from_yaml()

    def fc(sql):
        rows = query(sql)
        return {"type": "FeatureCollection", "features": [
            {"type": "Feature", "geometry": json.loads(r.pop("geojson")), "properties": r} for r in rows]}
    return {
        "gates": fc("SELECT id, name, ST_AsGeoJSON(geom) AS geojson FROM gates"),
        "roads": fc("SELECT id, name, gate_id, ST_AsGeoJSON(geom) AS geojson FROM roads"),
        "lots": fc("SELECT id, name, gate_id, capacity, ST_AsGeoJSON(geom) AS geojson FROM lots"),
        "stops": fc("SELECT id, name, ST_AsGeoJSON(geom) AS geojson FROM shuttle_stops"),
        "cameras": fc("SELECT id, name, type, target_id, ST_AsGeoJSON(geom) AS geojson FROM cameras"),
    }


def nearest_lot_with_space(from_lot, free_by_lot, min_free):
    """PostGIS: the closest other lot that still has at least `min_free` free spaces.

    free_by_lot = {"LOT-A": 12, "LOT-B": 80, ...}  (current free spaces from the cameras)
    Distance is measured on the ground in metres (geography).
    """
    if not ONLINE:
        lots = yaml.safe_load((PROJECT / "config" / "venue.yaml").read_text())["lots"]
        centre = {l["id"]: [sum(p[0] for p in l["polygon"]) / len(l["polygon"]), sum(p[1] for p in l["polygon"]) / len(l["polygon"])] for l in lots}
        options = [(round(_metres(centre[from_lot], centre[l["id"]])), l) for l in lots
                   if l["id"] != from_lot and free_by_lot.get(l["id"], 0) >= min_free]
        if not options:
            return None
        d, l = min(options, key=lambda o: o[0])
        return {"id": l["id"], "name": l["name"], "gate_id": l.get("gate"), "free": int(free_by_lot[l["id"]]), "distance_m": d}
    ids = list(free_by_lot.keys())
    frees = [int(free_by_lot[i]) for i in ids]
    rows = query(
        """
        WITH status AS (SELECT unnest(%s::text[]) AS id, unnest(%s::int[]) AS free)
        SELECT l.id, l.name, l.gate_id, s.free,
               round(ST_Distance(l.geom::geography, src.geom::geography))::int AS distance_m
        FROM lots l
        JOIN status s ON s.id = l.id
        JOIN lots src ON src.id = %s
        WHERE l.id <> src.id AND s.free >= %s
        ORDER BY l.geom <-> src.geom
        LIMIT 1
        """,
        (ids, frees, from_lot, min_free),
    )
    return rows[0] if rows else None


def save_slots(lot_id, slots_str):
    """Store per-slot occupancy ('0101...') for a lot."""
    if not ONLINE:
        return
    execute(
        """
        UPDATE parking_slots p SET occupied = (substr(%s, p.slot_no, 1) = '1'), updated_at = now()
        WHERE p.lot_id = %s AND p.slot_no <= length(%s)
          AND p.occupied IS DISTINCT FROM (substr(%s, p.slot_no, 1) = '1')
        """,
        (slots_str, lot_id, slots_str, slots_str),
    )
