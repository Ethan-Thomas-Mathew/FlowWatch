"""
Decision engine.  Every second it combines the newest numbers from all
cameras and turns them into:

  1. a status for every road, lot, shuttle stop and camera
  2. alerts (with hysteresis so they do not flicker on and off)
  3. a short-term forecast: "Lot A full in ~8 min"
  4. recommendations for the operators:
       - redirect vehicles to the nearest lot with space (PostGIS query)
       - deploy / release shuttles (simple queueing estimate)
  5. text for the driver guidance signs at each gate

All thresholds come from config/rules.yaml (re-read automatically).
"""
import threading
import time
from collections import deque
from pathlib import Path

import numpy as np
import yaml

from . import db
from .scenario import KEY_MIN, STOP_ARRIVALS, Scenario

PROJECT = Path(__file__).resolve().parent.parent
RULES_PATH = PROJECT / "config" / "rules.yaml"
LEVEL_ORDER = {"clear": 0, "moderate": 1, "heavy": 2}


class Engine:
    def __init__(self):
        self.lock = threading.Lock()
        self.venue = yaml.safe_load((PROJECT / "config" / "venue.yaml").read_text())
        self.cams = yaml.safe_load((PROJECT / "config" / "cameras.yaml").read_text())["cameras"]
        self.rules, self.rules_mtime = {}, 0
        self.load_rules()
        self.mode = "live"
        self.mode_started = time.time()
        self.scenario = Scenario()
        self.shuttles_active = int(self.rules["shuttle"]["active"])
        self.latest = {}                # camera id -> newest event
        self.received = {}              # camera id -> time we got it
        self.alerts = {}                # key -> active alert
        self.last_recs = {}             # key -> message (so we only store changes)
        self.last_metrics_save = 0
        self.reset_history()

    # ------------------------------------------------------------------ setup
    def load_rules(self):
        try:
            m = RULES_PATH.stat().st_mtime
            if m != self.rules_mtime:
                self.rules = yaml.safe_load(RULES_PATH.read_text())
                self.rules_mtime = m
        except Exception as e:      # a typo in the file should not crash the backend
            print(f"[engine] could not read rules.yaml: {e}")

    def reset_history(self):
        self.lot_hist = {lot["id"]: deque(maxlen=2000) for lot in self.venue["lots"]}
        self.road_hist = {road["id"]: deque(maxlen=200) for road in self.venue["roads"]}
        self.levels = {}
        self.first_seen = {}

    def clock(self):
        """Time in minutes. In scenario mode this is the simulated clock."""
        return self.scenario.sim_minutes() if self.mode == "scenario" else time.time() / 60.0

    # ------------------------------------------------------------ operator input
    def set_mode(self, mode):
        with self.lock:
            self.mode = mode
            self.mode_started = time.time()
            for key in list(self.alerts):
                self._clear_alert(key)
            self.last_recs.clear()
            self.reset_history()
            self.shuttles_active = int(self.rules["shuttle"]["active"])
            if mode == "scenario":
                self.scenario.start(self.rules.get("scenario", {}).get("speed", 5))

    def set_shuttles(self, n):
        with self.lock:
            self.shuttles_active = max(0, min(int(n), int(self.rules["shuttle"]["max_fleet"])))

    def ingest(self, events):
        now = time.time()
        rows = []
        with self.lock:
            for ev in events:
                cid = ev.get("camera_id")
                if not cid:
                    continue
                self.latest[cid], self.received[cid] = ev, now
                rows.append((cid, ev.get("target"), ev.get("type"), _json(ev)))
                slots = ev.get("metrics", {}).get("slots")
                if slots:
                    try:
                        db.save_slots(ev["target"], slots)
                    except Exception as e:
                        print(f"[engine] slot save failed: {e}")
        db.executemany("INSERT INTO observations (camera_id, target_id, kind, data) VALUES (%s, %s, %s, %s::jsonb)", rows)

    # ------------------------------------------------------------------ helpers
    def service_rate(self, active=None):
        """People per minute the shuttles can carry away from a stop."""
        s = self.rules["shuttle"]
        n = self.shuttles_active if active is None else active
        return n * s["capacity"] / s["round_trip_min"]

    def camera_for(self, target):
        for c in self.cams:
            if c["target"] == target and c.get("enabled", True):
                return c["id"]
        return None

    def live_metrics(self, target):
        cid = self.camera_for(target)
        if not cid or cid not in self.latest:
            return None
        if time.time() - self.received[cid] > self.rules["camera_health"]["offline_after_s"]:
            return None
        return self.latest[cid].get("metrics") or None

    # --------------------------------------------------------------------- tick
    def tick(self):
        with self.lock:
            self.load_rules()
            R = self.rules
            now_min = self.clock()
            capacities = {lot["id"]: lot["capacity"] for lot in self.venue["lots"]}
            scen = None
            if self.mode == "scenario":
                scen = self.scenario.values(capacities, {"STOP-1": self.service_rate()})

            roads = self._roads(scen, now_min)
            lots = self._lots(scen, now_min)
            stops = self._stops(scen)
            cameras = self._cameras()
            self._update_alerts(roads, lots, stops, cameras)
            recs, signs, summary = self._recommend(roads, lots, stops)
            self._save_metrics(roads, lots, stops)
            return {
                "ts": time.time(), "mode": self.mode,
                "scenario": {"t_min": scen["t_min"], "done": scen["done"], "length_min": 30} if scen else None,
                "venue": {"name": self.venue["name"], "center": self.venue["center"], "zoom": self.venue["zoom"]},
                "roads": roads, "lots": lots, "stops": stops, "cameras": cameras,
                "alerts": sorted(self.alerts.values(), key=lambda a: (-_LEVEL_RANK[a["level"]], -a["raised_at"])),
                "recommendations": recs, "signs": signs, "summary": summary,
                "shuttle": {"active": self.shuttles_active, "max_fleet": R["shuttle"]["max_fleet"],
                            "capacity": R["shuttle"]["capacity"], "round_trip_min": R["shuttle"]["round_trip_min"]},
            }

    # ------------------------------------------------------------------ roads
    def _roads(self, scen, now_min):
        R = self.rules["roads"]
        out = []
        for road in self.venue["roads"]:
            rid = road["id"]
            src = "scenario" if scen else "camera"
            m = scen["roads"].get(rid) if scen else self.live_metrics(rid)
            if m is None:
                out.append({"id": rid, "name": road["name"], "gate_id": road.get("gate"), "level": "unknown",
                            "flow_vpm": None, "in_view": None, "source": "no data"})
                continue
            in_view = m.get("in_view_avg", m.get("in_view", 0))
            hist = self.road_hist[rid]
            hist.append((now_min, in_view, m.get("flow_vpm", 0)))
            window = R.get("smoothing_s", 10) / 60.0 if not scen else 0.5
            recent = [h for h in hist if now_min - h[0] <= window] or [hist[-1]]
            in_view = float(np.mean([h[1] for h in recent]))
            flow = float(np.mean([h[2] for h in recent]))
            th = {**R["default"], **R.get(rid, {})}
            if in_view >= th["heavy_in_view"] and flow <= th["heavy_max_flow"]:
                level = "heavy"
            elif in_view >= th["moderate_in_view"]:
                level = "moderate"
            else:
                level = "clear"
            out.append({"id": rid, "name": road["name"], "gate_id": road.get("gate"), "level": level,
                        "flow_vpm": round(flow, 1), "in_view": round(in_view, 1), "source": src,
                        "camera_id": self.camera_for(rid)})
        return out

    # ------------------------------------------------------------------- lots
    def _lots(self, scen, now_min):
        R = self.rules["lots"]
        out = []
        for lot in self.venue["lots"]:
            lid, cap = lot["id"], lot["capacity"]
            if scen and lid in scen["lots"]:
                occ, src = scen["lots"][lid]["occupied"], "scenario"
            elif lot.get("manual_occupied") is not None and not self.camera_for(lid):
                occ, src = lot["manual_occupied"], "manual count"
            else:
                m = self.live_metrics(lid)
                if m is None:
                    out.append({"id": lid, "name": lot["name"], "gate_id": lot.get("gate"), "capacity": cap,
                                "occupied": None, "free": None, "pct": None, "source": "no data",
                                "trend_per_min": None, "minutes_to_full": None})
                    continue
                occ, cap, src = m["occupied"], m.get("capacity", cap), "camera"
            hist = self.lot_hist[lid]
            if src == "camera":
                first = self.first_seen.setdefault(lid, now_min)
                if now_min - first < 1.0:       # ignore the first minute of camera data (detector warm-up)
                    hist.clear()
            hist.append((now_min, occ))
            trend = self._trend(hist, now_min, R["forecast_window_min"])
            free = max(cap - occ, 0)
            mtf = round(free / trend, 1) if trend and trend > 0.05 and free > 0 else None
            out.append({"id": lid, "name": lot["name"], "gate_id": lot.get("gate"), "capacity": cap,
                        "occupied": occ, "free": free, "pct": round(100 * occ / max(cap, 1), 1), "source": src,
                        "trend_per_min": round(trend, 2) if trend is not None else None, "minutes_to_full": mtf,
                        "camera_id": self.camera_for(lid)})
        return out

    @staticmethod
    def _trend(hist, now_min, window_min):
        """Average change per minute over the last `window_min` minutes (straight-line fit).
        Arrivals minus departures, smoothed: no heavy machine learning needed."""
        pts = [(t, v) for t, v in hist if now_min - t <= window_min]
        if len(pts) < 5 or pts[-1][0] - pts[0][0] < min(1.0, window_min / 3):
            return None
        t = np.array([p[0] for p in pts])
        v = np.array([p[1] for p in pts], float)
        slope = np.polyfit(t - t[0], v, 1)[0]
        return float(slope)

    # ------------------------------------------------------------------ stops
    def _stops(self, scen):
        S = self.rules["shuttle"]
        out = []
        for stop in self.venue["shuttle_stops"]:
            sid = stop["id"]
            m = scen["stops"].get(sid) if scen else self.live_metrics(sid)
            if m is None:
                out.append({"id": sid, "name": stop["name"], "people": None, "source": "no data"})
                continue
            q, lam = m.get("people", 0), m.get("arrivals_per_min", 0.0)
            mu = self.service_rate()
            wait = round(q / mu, 1) if mu > 0 else None
            needed = self._shuttles_needed(q, lam)
            out.append({"id": sid, "name": stop["name"], "people": q, "arrivals_per_min": lam,
                        "service_per_min": round(mu, 2), "est_wait_min": wait,
                        "measured_dwell_s": m.get("avg_dwell_s"), "shuttles_active": self.shuttles_active,
                        "shuttles_needed": needed, "source": "scenario" if scen else "camera",
                        "camera_id": self.camera_for(sid)})
        return out

    def _shuttles_needed(self, queue, arrivals):
        """Smallest fleet that keeps up with arrivals (+10%) AND keeps the wait under target."""
        S = self.rules["shuttle"]
        for n in range(1, int(S["max_fleet"]) + 1):
            mu = self.service_rate(n)
            if mu >= arrivals and queue / mu <= S["target_wait_min"]:
                return n
        return int(S["max_fleet"])

    def whatif(self, extra):
        """Predict the queue for the next 30 minutes with `extra` more shuttles (arrival rate held steady)."""
        with self.lock:
            if self.mode == "scenario":
                q = self.scenario.queue.get("STOP-1", 0)
                lam = float(np.interp(self.scenario.sim_minutes(), KEY_MIN, STOP_ARRIVALS["STOP-1"]))
            else:
                m = self.live_metrics("STOP-1") or {}
                q, lam = m.get("people", 0), m.get("arrivals_per_min", 0.0)
            out = {}
            for label, n in (("current", self.shuttles_active), ("with_extra", self.shuttles_active + extra)):
                mu = self.service_rate(n)
                series = []
                for t in range(0, 31, 1):
                    qt = max(0.0, q + (lam - mu) * t)
                    series.append({"t": t, "queue": round(qt, 1), "wait": round(qt / mu, 1) if mu else None})
                out[label] = {"shuttles": n, "service_per_min": round(mu, 2), "series": series}
            return {"queue_now": q, "arrivals_per_min": round(lam, 2), "extra": extra, **out}

    # ---------------------------------------------------------------- cameras
    def _cameras(self):
        H = self.rules["camera_health"]
        now = time.time()
        out = []
        for c in self.cams:
            if not c.get("enabled", True):
                continue
            ev = self.latest.get(c["id"])
            age = now - self.received[c["id"]] if ev else None
            h = (ev or {}).get("health", {})
            if ev is None:
                status = "no feed"          # never connected (e.g. vision worker not started): shown, but no alert
            elif age > H["offline_after_s"]:
                status = "offline"
            elif not h.get("connected", True):
                status = "reconnecting"
            elif h.get("seconds_unchanged", 0) > H["frozen_after_s"]:
                status = "frozen"
            else:
                status = "ok"
            out.append({"id": c["id"], "name": c["name"], "type": c["type"], "target": c["target"],
                        "status": status, "source": h.get("source"), "fell_back_to_file": h.get("fell_back_to_file"),
                        "fps": h.get("fps_processed"), "last_seen_s": round(age, 1) if age is not None else None})
        return out

    # ----------------------------------------------------------------- alerts
    def _raise(self, key, level, target, message):
        a = self.alerts.get(key)
        if a is None:
            a = {"key": key, "level": level, "target": target, "message": message,
                 "raised_at": time.time(), "mode": self.mode}
            if db.ONLINE:
                try:
                    a["id"] = db.query("INSERT INTO alerts (key, level, target_id, message, mode) VALUES (%s,%s,%s,%s,%s) RETURNING id",
                                       (key, level, target, message, self.mode))[0]["id"]
                except Exception as e:
                    print(f"[engine] alert save failed: {e}")
            self.alerts[key] = a
        else:
            a["message"], a["level"] = message, level

    def _clear_alert(self, key):
        a = self.alerts.pop(key, None)
        if a and a.get("id"):
            try:
                db.execute("UPDATE alerts SET cleared_at = now() WHERE id = %s", (a["id"],))
            except Exception:
                pass

    def _update_alerts(self, roads, lots, stops, cameras):
        L, S = self.rules["lots"], self.rules["shuttle"]
        for lot in lots:
            key = f"LOT_FULL:{lot['id']}"
            if lot["pct"] is None:
                continue
            if lot["pct"] >= L["full_alert_pct"]:
                level = "critical" if lot["pct"] >= L["critical_pct"] else "warning"
                self._raise(key, level, lot["id"], f"{lot['name']} is {lot['pct']:.0f}% full ({lot['free']} spaces left)")
            elif lot["pct"] < L["full_clear_pct"] and key in self.alerts:
                self._clear_alert(key)
            key = f"LOT_FILLING:{lot['id']}"
            mtf = lot["minutes_to_full"]
            if mtf is not None and mtf <= L["filling_alert_min"] and lot["pct"] < L["full_alert_pct"]:
                self._raise(key, "info", lot["id"], f"{lot['name']} predicted full in ~{mtf:.0f} min (+{lot['trend_per_min']:.1f} cars/min)")
            elif key in self.alerts and (mtf is None or mtf > L["filling_alert_min"] * 1.5 or lot["pct"] >= L["full_alert_pct"]):
                self._clear_alert(key)
        for road in roads:
            key = f"ROAD_CONGESTED:{road['id']}"
            if road["level"] == "heavy":
                self._raise(key, "warning", road["id"],
                            f"{road['name']}: heavy congestion ({road['in_view']:.0f} vehicles in view, only {road['flow_vpm']:.0f}/min getting through)")
            elif road["level"] == "clear" and key in self.alerts:
                self._clear_alert(key)
        for stop in stops:
            key = f"QUEUE_LONG:{stop['id']}"
            w = stop.get("est_wait_min")
            if w is None:
                continue
            if w >= S["long_wait_alert_min"]:
                self._raise(key, "warning", stop["id"], f"{stop['name']}: {stop['people']} people waiting, ~{w:.0f} min wait")
            elif w < S["long_wait_clear_min"] and key in self.alerts:
                self._clear_alert(key)
        for cam in cameras:
            key = f"CAMERA:{cam['id']}"
            if cam["status"] in ("offline", "frozen", "reconnecting"):
                self._raise(key, "warning" if cam["status"] != "offline" else "critical", cam["id"],
                            f"Camera {cam['id']} ({cam['name']}) is {cam['status'].upper()}")
            elif key in self.alerts:
                self._clear_alert(key)

    # -------------------------------------------------------- recommendations
    def _recommend(self, roads, lots, stops):
        L, S = self.rules["lots"], self.rules["shuttle"]
        recs = []
        road_by_gate = {r["gate_id"]: r for r in roads if r.get("gate_id")}
        gate_name = {g["id"]: g["name"] for g in self.venue["gates"]}
        free = {lot["id"]: lot["free"] for lot in lots if lot["free"] is not None}
        redirect_from = {}

        # 1. parking redirects
        for lot in lots:
            if lot["pct"] is None:
                continue
            filling_fast = lot["minutes_to_full"] is not None and lot["minutes_to_full"] <= 10
            if f"LOT_FULL:{lot['id']}" in self.alerts or filling_fast:
                try:
                    alt = db.nearest_lot_with_space(lot["id"], free, L["min_free_for_redirect"])
                except Exception as e:
                    print(f"[engine] nearest lot query failed: {e}")
                    alt = None
                if alt:
                    via = gate_name.get(alt["gate_id"], "the nearest gate")
                    why = f"{lot['pct']:.0f}% full" if not filling_fast or lot["pct"] >= L["full_alert_pct"] else f"full in ~{lot['minutes_to_full']:.0f} min"
                    msg = f"Redirect arriving vehicles from {lot['name']} ({why}) to {alt['name']}: {alt['free']} free, {alt['distance_m']} m away, via {via}."
                    gate_road = road_by_gate.get(alt["gate_id"])
                    if gate_road and gate_road["level"] == "heavy":
                        msg += f" Note: {via} is also congested, expect delays."
                    recs.append({"key": f"redirect:{lot['id']}", "kind": "redirect", "priority": 1, "target": lot["id"],
                                 "message": msg, "to_lot": alt["id"], "via_gate": alt["gate_id"]})
                    redirect_from[lot["id"]] = alt
                else:
                    recs.append({"key": f"redirect:{lot['id']}", "kind": "redirect", "priority": 1, "target": lot["id"],
                                 "message": f"{lot['name']} is nearly full and no other lot has {L['min_free_for_redirect']}+ free spaces. Open overflow parking or hold vehicles at the gates."})

        # 2. gate balancing
        heavy = [r for r in roads if r["level"] == "heavy" and r.get("gate_id")]
        for r in heavy:
            others = [o for o in roads if o.get("gate_id") and o["gate_id"] != r["gate_id"] and o["level"] in ("clear", "moderate")]
            if others:
                o = min(others, key=lambda x: LEVEL_ORDER[x["level"]])
                recs.append({"key": f"gate:{r['gate_id']}", "kind": "gate", "priority": 2, "target": r["id"],
                             "message": f"{gate_name[r['gate_id']]} is congested: guide new arrivals to {gate_name[o['gate_id']]} ({o['level']}). Add a marshal at {gate_name[r['gate_id']]}."})

        # 3. shuttles
        for st in stops:
            if st.get("people") is None:
                continue
            need = st["shuttles_needed"]
            if need > self.shuttles_active:
                extra = need - self.shuttles_active
                new_wait = st["people"] / self.service_rate(need)
                plural = "s" if extra > 1 else ""
                if st["arrivals_per_min"] > st["service_per_min"]:
                    why = (f"people arrive at {st['arrivals_per_min']:.1f}/min but {self.shuttles_active} shuttles carry only "
                           f"{st['service_per_min']:.1f}/min, so the queue ({st['people']} now) will keep growing")
                else:
                    why = f"{st['people']} waiting, ~{st['est_wait_min']:.0f} min wait now, ~{new_wait:.0f} min with {need} shuttles"
                recs.append({"key": f"shuttle:{st['id']}", "kind": "shuttle", "priority": 1 if (st["est_wait_min"] or 0) >= S["long_wait_alert_min"] else 2,
                             "target": st["id"], "extra": extra,
                             "message": f"Deploy {extra} extra shuttle{plural} to {st['name']}: {why}."})
            elif self.shuttles_active > 1 and need < self.shuttles_active and st["people"] < S["capacity"] / 4:
                recs.append({"key": f"shuttle:{st['id']}", "kind": "shuttle", "priority": 3, "target": st["id"],
                             "message": f"{st['name']} is quiet ({st['people']} waiting): one shuttle can be released to another route."})

        recs.sort(key=lambda r: r["priority"])
        self._store_recs(recs)

        # 4. driver guidance signs (one per gate)
        signs = []
        for g in self.venue["gates"]:
            lines = []
            for lot in [x for x in lots if x["gate_id"] == g["id"] and x["free"] is not None]:
                if lot["id"] in redirect_from:
                    alt = redirect_from[lot["id"]]
                    lines.append({"text": f"{short(lot['name'])} FULL", "style": "full"})
                    arrow = "→" if alt["gate_id"] != g["id"] else "↑"
                    lines.append({"text": f"{arrow} {short(alt['name'])}  {alt['free']} FREE", "style": "go"})
                else:
                    lines.append({"text": f"{short(lot['name'])}  {lot['free']} FREE", "style": "ok"})
            road = road_by_gate.get(g["id"])
            if road and road["level"] == "heavy":
                lines.append({"text": "SLOW TRAFFIC AHEAD", "style": "warn"})
            signs.append({"gate_id": g["id"], "gate": g["name"], "lines": lines})

        # 5. one-paragraph situation summary (like a radio message to the team)
        parts = []
        for lot in lots:
            if lot["pct"] is not None and lot["pct"] >= L["full_alert_pct"]:
                parts.append(f"{lot['name']} is {lot['pct']:.0f}% full")
        for r in heavy:
            parts.append(f"{gate_name[r['gate_id']]} is congested")
        actions = []
        for lid, alt in redirect_from.items():
            actions.append(f"Redirect vehicles to {alt['name']} via {gate_name.get(alt['gate_id'], 'the other gate')}")
        for st in stops:
            if st.get("people") is not None and st["shuttles_needed"] > self.shuttles_active:
                actions.append(f"{st['name']} queue is {st['people']} people with about {st['est_wait_min']:.0f} min wait. "
                               f"Deploy {st['shuttles_needed'] - self.shuttles_active} extra shuttle{'s' if st['shuttles_needed'] - self.shuttles_active > 1 else ''}")
        if parts or actions:
            summary = (" and ".join(parts) + ". " if parts else "") + ". ".join(actions) + ("." if actions else "")
        else:
            summary = "All clear: roads flowing, parking available, shuttle queue under control."
        return recs, signs, summary.strip()

    def _store_recs(self, recs):
        current = {}
        for r in recs:
            current[r["key"]] = r["message"]
            if self.last_recs.get(r["key"]) != r["message"]:
                try:
                    db.execute("INSERT INTO recommendations (kind, target_id, message, data, mode) VALUES (%s,%s,%s,%s::jsonb,%s)",
                               (r["kind"], r.get("target"), r["message"], _json(r), self.mode))
                except Exception as e:
                    print(f"[engine] recommendation save failed: {e}")
        self.last_recs = current

    # ---------------------------------------------------------------- charts
    def _save_metrics(self, roads, lots, stops):
        if time.time() - self.last_metrics_save < 5:
            return
        self.last_metrics_save = time.time()
        rows = []
        extra = {"sim_t": round(self.scenario.sim_minutes(), 2)} if self.mode == "scenario" else {}
        for r in roads:
            if r["flow_vpm"] is not None:
                rows.append((r["id"], self.mode, _json({"flow_vpm": r["flow_vpm"], "in_view": r["in_view"], "level": r["level"], **extra})))
        for lot in lots:
            if lot["pct"] is not None:
                rows.append((lot["id"], self.mode, _json({"pct": lot["pct"], "occupied": lot["occupied"], **extra})))
        for st in stops:
            if st.get("people") is not None:
                rows.append((st["id"], self.mode, _json({"people": st["people"], "est_wait_min": st["est_wait_min"], **extra})))
        try:
            db.executemany("INSERT INTO metrics (target_id, mode, data) VALUES (%s, %s, %s::jsonb)", rows)
        except Exception as e:
            print(f"[engine] metrics save failed: {e}")


def short(name):
    """'Lot C (overflow)' -> 'LOT C' for the small LED signs."""
    return name.split(" (")[0].upper()


_LEVEL_RANK = {"critical": 3, "warning": 2, "info": 1}


def _json(obj):
    import json
    return json.dumps(obj, default=float)
