"""
Demo scenario: "morning rush at the venue".

Why this exists: the camera clips are only 14-60 seconds long and loop, so a
parking lot never really fills up and a queue never grows for 15 minutes.
To show the forecasting, the alerts and the recommendations honestly, the
dashboard can switch to this SIMULATED scenario. It is clearly labelled as
simulated in the dashboard. The live cameras keep running alongside it.

The timeline is 30 simulated minutes. With speed 5 it plays in 6 real minutes.
Values between the key points are interpolated (straight lines).
The shuttle queue is not scripted: it is simulated from arrivals minus
boarding, so deploying an extra shuttle really makes it shrink.
"""
import time

import numpy as np

KEY_MIN = [0, 5, 10, 15, 20, 25, 30]          # simulated minutes
LOT_PCT = {
    "LOT-A": [70, 80, 88, 94, 98, 99, 99],
    "LOT-B": [40, 45, 52, 60, 68, 74, 78],
}
ROADS = {   # (vehicles in view, vehicles per minute through the count line)
    "ROAD-G1":  [(5, 18), (9, 22), (13, 18), (16, 12), (17, 10), (15, 14), (12, 18)],
    "ROAD-G2":  [(4, 12), (5, 14), (6, 15), (8, 16), (9, 17), (8, 16), (7, 15)],
    "ROAD-HWY": [(8, 30), (12, 35), (16, 32), (18, 28), (17, 26), (15, 30), (12, 32)],
}
STOP_ARRIVALS = {"STOP-1": [3, 5, 7, 8, 7, 5, 3]}   # people joining the queue per minute
START_QUEUE = 6


def interp(points, t):
    return float(np.interp(t, KEY_MIN, points))


class Scenario:
    def __init__(self):
        self.started = None
        self.speed = 5.0
        self.queue = {}
        self.last_t = 0.0

    def start(self, speed):
        self.started, self.speed, self.last_t = time.time(), float(speed), 0.0
        self.queue = {s: float(START_QUEUE) for s in STOP_ARRIVALS}

    def sim_minutes(self):
        if self.started is None:
            return 0.0
        return min((time.time() - self.started) * self.speed / 60.0, KEY_MIN[-1])

    def values(self, capacities, service_rate_per_min):
        """Current simulated values. service_rate_per_min[stop] = people the shuttles can carry per minute."""
        t = self.sim_minutes()
        dt = max(0.0, t - self.last_t)
        self.last_t = t
        lots = {lot: {"occupied": round(capacities[lot] * interp(pcts, t) / 100), "capacity": capacities[lot]}
                for lot, pcts in LOT_PCT.items() if lot in capacities}
        roads = {}
        for road, pts in ROADS.items():
            roads[road] = {"in_view_avg": round(interp([p[0] for p in pts], t), 1),
                           "flow_vpm": round(interp([p[1] for p in pts], t), 1)}
        stops = {}
        for stop, arr in STOP_ARRIVALS.items():
            lam = interp(arr, t)
            mu = service_rate_per_min.get(stop, 0)
            # queue grows with arrivals and shrinks with boarding (never below zero)
            self.queue[stop] = max(0.0, self.queue[stop] + (lam - mu) * dt)
            stops[stop] = {"people": int(round(self.queue[stop])), "arrivals_per_min": round(lam, 1)}
        return {"t_min": round(t, 2), "done": t >= KEY_MIN[-1], "lots": lots, "roads": roads, "stops": stops}
