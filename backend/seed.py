"""
Create the tables and load the venue (config/venue.yaml + config/cameras.yaml)
into PostgreSQL/PostGIS.

    python -m backend.seed            create tables + load / update the venue
    python -m backend.seed --reset    also delete old history (observations, alerts, ...)
"""
import argparse
from pathlib import Path

import yaml

from . import db

PROJECT = Path(__file__).resolve().parent.parent


def point(latlon):
    lat, lon = latlon
    return f"SRID=4326;POINT({lon} {lat})"


def line(latlons):
    return "SRID=4326;LINESTRING(" + ", ".join(f"{lon} {lat}" for lat, lon in latlons) + ")"


def polygon(latlons):
    ring = list(latlons) + [latlons[0]]
    return "SRID=4326;POLYGON((" + ", ".join(f"{lon} {lat}" for lat, lon in ring) + "))"


def image_polygon(pixels):
    ring = list(pixels) + [pixels[0]]
    return "POLYGON((" + ", ".join(f"{x} {y}" for x, y in ring) + "))"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true", help="delete history tables too")
    args = ap.parse_args()

    db.open_pool()
    db.execute((Path(__file__).parent / "schema.sql").read_text())
    venue = yaml.safe_load((PROJECT / "config" / "venue.yaml").read_text())
    cams = yaml.safe_load((PROJECT / "config" / "cameras.yaml").read_text())

    if args.reset:
        db.execute("TRUNCATE observations, metrics, alerts, recommendations")
    db.execute("DELETE FROM parking_slots")
    for table in ("cameras", "roads", "lots", "shuttle_stops", "gates"):
        db.execute(f"DELETE FROM {table}")

    for g in venue["gates"]:
        db.execute("INSERT INTO gates VALUES (%s, %s, ST_GeomFromEWKT(%s))", (g["id"], g["name"], point(g["location"])))
    for r in venue["roads"]:
        db.execute("INSERT INTO roads VALUES (%s, %s, %s, ST_GeomFromEWKT(%s))", (r["id"], r["name"], r.get("gate"), line(r["line"])))
    for lot in venue["lots"]:
        db.execute("INSERT INTO lots VALUES (%s, %s, %s, %s, %s, ST_GeomFromEWKT(%s))",
                   (lot["id"], lot["name"], lot.get("gate"), lot["capacity"], lot.get("manual_occupied"), polygon(lot["polygon"])))
    for s in venue["shuttle_stops"]:
        db.execute("INSERT INTO shuttle_stops VALUES (%s, %s, ST_GeomFromEWKT(%s))", (s["id"], s["name"], point(s["location"])))

    where = {c["id"]: c["location"] for c in venue.get("cameras", [])}
    for c in cams["cameras"]:
        url = f"{cams['rtsp_base'].rstrip('/')}/{c['stream']}"
        geom = point(where[c["id"]]) if c["id"] in where else None
        db.execute("INSERT INTO cameras VALUES (%s, %s, %s, %s, %s, ST_GeomFromEWKT(%s))",
                   (c["id"], c["name"], c["type"], c["target"], url, geom))

    # parking slots drawn for each parking camera (image pixel polygons)
    import sys
    sys.path.insert(0, str(PROJECT))
    from vision.zones import all_slots, load_zones
    n_slots = 0
    for c in cams["cameras"]:
        if c["type"] != "parking":
            continue
        rows = [(c["target"], i + 1, c["id"], image_polygon(s)) for i, s in enumerate(all_slots(load_zones(c["id"])))]
        db.executemany("INSERT INTO parking_slots (lot_id, slot_no, camera_id, image_poly) VALUES (%s, %s, %s, ST_GeomFromText(%s, 0))", rows)
        n_slots += len(rows)

    print(f"Venue '{venue['name']}' loaded: {len(venue['gates'])} gates, {len(venue['roads'])} roads, "
          f"{len(venue['lots'])} lots, {len(venue['shuttle_stops'])} stops, {len(cams['cameras'])} cameras, {n_slots} parking slots.")
    db.close_pool()


if __name__ == "__main__":
    main()
