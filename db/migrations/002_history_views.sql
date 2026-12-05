BEGIN;

-- Графики измерений используют местное время DS3231.
-- Пакеты NO_RTC остаются в исходной таблице с отметкой времени приёма.
CREATE OR REPLACE VIEW arduino_readings_hourly AS
SELECT
    device_id,
    date_trunc('hour', measured_at) AS bucket_start,
    count(*) AS sample_count,
    count(temperature_c) AS temperature_count,
    avg(temperature_c) AS temperature_avg_c,
    count(humidity_pct) AS humidity_count,
    avg(humidity_pct) AS humidity_avg_pct,
    avg(light_raw) AS light_avg_raw,
    avg(co_raw) AS co_avg_raw
FROM arduino_readings
WHERE measured_at IS NOT NULL
GROUP BY device_id, date_trunc('hour', measured_at);

CREATE OR REPLACE VIEW arduino_readings_daily AS
SELECT
    device_id,
    measured_at::date AS bucket_start,
    count(*) AS sample_count,
    count(temperature_c) AS temperature_count,
    avg(temperature_c) AS temperature_avg_c,
    count(humidity_pct) AS humidity_count,
    avg(humidity_pct) AS humidity_avg_pct,
    avg(light_raw) AS light_avg_raw,
    avg(co_raw) AS co_avg_raw
FROM arduino_readings
WHERE measured_at IS NOT NULL
GROUP BY device_id, measured_at::date;

COMMIT;
