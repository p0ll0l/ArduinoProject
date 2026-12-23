BEGIN;

-- Колонки и ключ совпадают с receiver/collect.py.
CREATE TABLE IF NOT EXISTS arduino_readings (
    device_id text NOT NULL,
    record_id text NOT NULL,
    measured_at timestamp,
    received_at timestamptz NOT NULL DEFAULT now(),
    temperature_c numeric,
    humidity_pct numeric,
    light_raw smallint NOT NULL,
    co_raw smallint NOT NULL,
    payload text NOT NULL,
    PRIMARY KEY (device_id, record_id)
);

CREATE INDEX IF NOT EXISTS arduino_readings_measured_idx
    ON arduino_readings (device_id, measured_at) WHERE measured_at IS NOT NULL;
CREATE INDEX IF NOT EXISTS arduino_readings_received_idx
    ON arduino_readings (device_id, received_at);

COMMIT;
