"""
Loading the shapes drawn for each camera (config/zones/<CAM>.json).

A "slot row" is a 4-corner shape (top-left, top-right, bottom-right,
bottom-left) that holds N parking slots side by side. We cut it into N
equal slots along the left edge direction, so you only draw 1 shape per
row instead of 20 separate slots.
"""
import json
from pathlib import Path

import numpy as np

PROJECT = Path(__file__).resolve().parent.parent
ZONES_DIR = PROJECT / "config" / "zones"
REF_DIR = PROJECT / "config" / "ref"


def load_zones(cam_id):
    path = ZONES_DIR / f"{cam_id}.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text())


def save_zones(cam_id, zones):
    ZONES_DIR.mkdir(parents=True, exist_ok=True)
    (ZONES_DIR / f"{cam_id}.json").write_text(json.dumps(zones, indent=1))


def _lerp(p, q, t):
    return [p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t]


def split_row(corners, n):
    """Cut one 4-corner row into n slot polygons (along the long side)."""
    tl, tr, br, bl = [np.array(c, dtype=float) for c in corners]
    # the long side decides the direction we cut along
    vertical = np.linalg.norm(bl - tl) >= np.linalg.norm(tr - tl)
    slots = []
    for i in range(n):
        a, b = i / n, (i + 1) / n
        if vertical:   # slots stacked top to bottom
            poly = [_lerp(tl, bl, a), _lerp(tr, br, a), _lerp(tr, br, b), _lerp(tl, bl, b)]
        else:          # slots side by side left to right
            poly = [_lerp(tl, tr, a), _lerp(tl, tr, b), _lerp(bl, br, b), _lerp(bl, br, a)]
        slots.append([[round(x, 1), round(y, 1)] for x, y in poly])
    return slots


def all_slots(zones):
    """Every slot polygon for a parking camera: single slots + rows cut into slots."""
    slots = [s for s in zones.get("slots", [])]
    for row in zones.get("slot_rows", []):
        slots.extend(split_row(row["corners"], int(row["slots"])))
    return slots
