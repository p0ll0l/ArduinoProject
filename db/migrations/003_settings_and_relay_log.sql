BEGIN;

CREATE TABLE IF NOT EXISTS desktop_settings (
    profile_name text PRIMARY KEY CHECK (btrim(profile_name) <> ''),
    device_id text NOT NULL CHECK (btrim(device_id) <> ''),
    serial_port text,
    temperature_high_c numeric,
    humidity_high_pct numeric CHECK (humidity_high_pct BETWEEN 0 AND 100),
    connection_timeout_seconds integer NOT NULL DEFAULT 20
        CHECK (connection_timeout_seconds > 0),
    notifications_enabled boolean NOT NULL DEFAULT false,
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- ID команды на линии короткий и может повториться. event_id идентифицирует запись журнала.
CREATE TABLE IF NOT EXISTS relay_command_log (
    event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    device_id text NOT NULL CHECK (btrim(device_id) <> ''),
    channel smallint NOT NULL CHECK (channel IN (1, 2)),
    wire_command_id integer NOT NULL CHECK (wire_command_id BETWEEN 1 AND 65535),
    request_frame text NOT NULL,
    response_frame text,
    result text NOT NULL CHECK (result IN ('pending', 'confirmed', 'rejected', 'timeout')),
    requested_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    CHECK (finished_at IS NULL OR finished_at >= requested_at),
    CHECK (
        (result = 'pending' AND finished_at IS NULL AND response_frame IS NULL) OR
        (result IN ('confirmed', 'rejected') AND finished_at IS NOT NULL AND response_frame IS NOT NULL) OR
        (result = 'timeout' AND finished_at IS NOT NULL AND response_frame IS NULL)
    )
);

CREATE INDEX IF NOT EXISTS relay_command_log_history_idx
    ON relay_command_log (device_id, channel, requested_at DESC);

COMMIT;
