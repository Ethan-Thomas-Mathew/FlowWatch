-- FlowWatch database (PostgreSQL + PostGIS)
-- Map geometries use SRID 4326 (latitude/longitude, same as OpenStreetMap).
-- Parking slot shapes are stored in camera-image pixels (SRID 0).

CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE IF NOT EXISTS gates (
    id    text PRIMARY KEY,
    name  text NOT NULL,
    geom  geometry(Point, 4326) NOT NULL
);

CREATE TABLE IF NOT EXISTS cameras (
    id          text PRIMARY KEY,
    name        text NOT NULL,
    type        text NOT NULL,          -- traffic | parking | queue
    target_id   text NOT NULL,          -- road / lot / stop it watches
    stream_url  text,
    geom        geometry(Point, 4326)
);

CREATE TABLE IF NOT EXISTS roads (
    id       text PRIMARY KEY,
    name     text NOT NULL,
    gate_id  text REFERENCES gates(id),
    geom     geometry(LineString, 4326) NOT NULL
);

CREATE TABLE IF NOT EXISTS lots (
    id               text PRIMARY KEY,
    name             text NOT NULL,
    gate_id          text REFERENCES gates(id),
    capacity         int  NOT NULL,
    manual_occupied  int,               -- for lots without a camera
    geom             geometry(Polygon, 4326) NOT NULL
);
CREATE INDEX IF NOT EXISTS lots_geom_idx ON lots USING gist (geom);

CREATE TABLE IF NOT EXISTS parking_slots (
    lot_id      text REFERENCES lots(id),
    slot_no     int,
    camera_id   text REFERENCES cameras(id),
    image_poly  geometry(Polygon, 0),   -- slot outline in the camera picture (pixels)
    occupied    boolean NOT NULL DEFAULT false,
    updated_at  timestamptz,
    PRIMARY KEY (lot_id, slot_no)
);

CREATE TABLE IF NOT EXISTS shuttle_stops (
    id    text PRIMARY KEY,
    name  text NOT NULL,
    geom  geometry(Point, 4326) NOT NULL
);

-- raw camera events (small JSON numbers only, never video)
CREATE TABLE IF NOT EXISTS observations (
    id         bigserial PRIMARY KEY,
    ts         timestamptz NOT NULL DEFAULT now(),
    camera_id  text,
    target_id  text,
    kind       text,
    data       jsonb
);
CREATE INDEX IF NOT EXISTS observations_target_ts ON observations (target_id, ts DESC);

-- 5-second summaries made by the decision engine (used for the charts)
CREATE TABLE IF NOT EXISTS metrics (
    ts         timestamptz NOT NULL DEFAULT now(),
    target_id  text NOT NULL,
    mode       text NOT NULL,           -- live | scenario
    data       jsonb
);
CREATE INDEX IF NOT EXISTS metrics_target_ts ON metrics (target_id, ts DESC);

CREATE TABLE IF NOT EXISTS alerts (
    id          bigserial PRIMARY KEY,
    key         text NOT NULL,          -- e.g. LOT_FULL:LOT-A
    level       text NOT NULL,          -- info | warning | critical
    target_id   text,
    message     text NOT NULL,
    mode        text NOT NULL,
    raised_at   timestamptz NOT NULL DEFAULT now(),
    cleared_at  timestamptz
);

CREATE TABLE IF NOT EXISTS recommendations (
    id         bigserial PRIMARY KEY,
    ts         timestamptz NOT NULL DEFAULT now(),
    kind       text NOT NULL,           -- redirect | shuttle | gate | summary
    target_id  text,
    message    text NOT NULL,
    data       jsonb,
    mode       text NOT NULL
);
