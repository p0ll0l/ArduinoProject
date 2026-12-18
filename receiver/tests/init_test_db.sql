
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

INSERT INTO arduino_readings
    (device_id, record_id, measured_at, temperature_c,
     humidity_pct, light_raw, co_raw, payload)
VALUES
    (
        'test-nano', '1-1', '2026-12-01 10:00:00',
        23.4, 48.2, 620, 310,
        'T:23.4;H:48.2;L:620;CO:310;DT:2026-12-01 10:00:00'
    ),
    (
        'test-nano', '1-2', '2026-12-01 10:00:10',
        24.1, 49.0, 615, 309,
        'T:24.1;H:49.0;L:615;CO:309;DT:2026-12-01 10:00:10'
    ),
    (
        'test-nano', '1-3', NULL,
        NULL, NULL, 0, 1023,
        'T:NA;H:NA;L:0;CO:1023;DT:NO_RTC'
    ),
    (
        'test-nano', '1-4', '2026-12-01 10:00:30',
        -2.0, 55.5, 1023, 0,
        'T:-2.0;H:55.5;L:1023;CO:0;DT:2026-12-01 10:00:30'
    );

