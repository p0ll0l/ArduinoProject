package com.example.smarthouse

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper

class History(context: Context, database: String = "climate.db") :
    SQLiteOpenHelper(context, database, null, 2) {
    override fun onConfigure(db: SQLiteDatabase) {
        // The firmware can retire an SD record as soon as it receives an ACK.
        db.execSQL("PRAGMA synchronous=FULL")
    }

    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL(
            """CREATE TABLE samples(source TEXT NOT NULL, at INTEGER NOT NULL,
            t REAL, h REAL, light INTEGER, co INTEGER, relay INTEGER, battery INTEGER,
            PRIMARY KEY(source, at)) WITHOUT ROWID"""
        )
        createArduinoTable(db)
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {
        if (oldVersion < 2) createArduinoTable(db)
    }

    private fun createArduinoTable(db: SQLiteDatabase) {
        db.execSQL(
            """CREATE TABLE arduino_samples(source TEXT NOT NULL, record_id TEXT NOT NULL,
            at INTEGER NOT NULL, t REAL, h REAL, light INTEGER NOT NULL, co INTEGER NOT NULL,
            payload TEXT NOT NULL, PRIMARY KEY(source, record_id))"""
        )
        db.execSQL("CREATE INDEX arduino_samples_time ON arduino_samples(source, at)")
    }

    internal fun saveArduino(source: String, packet: ArduinoPacket): ArduinoSave {
        val reading = packet.reading
        val values =
            ContentValues().apply {
                put("source", source)
                put("record_id", packet.id)
                put("at", reading.time)
                put("t", reading.temperature)
                put("h", reading.humidity)
                put("light", reading.light)
                put("co", reading.coRaw)
                put("payload", packet.payload)
            }
        val db = writableDatabase
        if (
            db.insertWithOnConflict(
                "arduino_samples",
                null,
                values,
                SQLiteDatabase.CONFLICT_IGNORE,
            ) != -1L
        ) {
            return ArduinoSave.NEW
        }
        return db.rawQuery(
                "SELECT payload FROM arduino_samples WHERE source=? AND record_id=?",
                arrayOf(source, packet.id),
            )
            .use { rows ->
                if (rows.moveToFirst() && rows.getString(0) == packet.payload) ArduinoSave.REPEAT
                else ArduinoSave.CONFLICT
            }
    }

    internal fun latestArduino(source: String): Reading? =
        readableDatabase
            .rawQuery(
                "SELECT at,t,h,light,co FROM arduino_samples WHERE source=? ORDER BY at DESC, rowid DESC LIMIT 1",
                arrayOf(source),
            )
            .use { rows ->
                if (!rows.moveToFirst()) return@use null
                Reading(
                    rows.getLong(0),
                    if (rows.isNull(1)) null else rows.getDouble(1),
                    if (rows.isNull(2)) null else rows.getDouble(2),
                    rows.getInt(3),
                    rows.getInt(4),
                    relay = null,
                    battery = null,
                )
            }

    fun add(source: String, r: Reading) {
        writableDatabase.execSQL(
            "INSERT OR REPLACE INTO samples VALUES (?,?,?,?,?,?,?,?)",
            arrayOf<Any?>(
                source,
                r.time,
                r.temperature,
                r.humidity,
                r.light,
                r.coRaw,
                r.relay?.let { if (it) 1 else 0 },
                r.battery?.let { if (it) 1 else 0 },
            ),
        )
    }

    /** Fill the mock timeline on a quarter-hour grid. Real sources never enter this path. */
    fun prepareDemo(source: MockClimateSource, now: Long) {
        val db = writableDatabase
        val step = HOUR / 4
        val floor = now - 7 * DAY
        db.beginTransaction()
        try {
            val last =
                db.rawQuery(
                        "SELECT max(at) FROM samples WHERE source=? AND at<=?",
                        arrayOf(source.sourceId, now.toString()),
                    )
                    .use {
                        it.moveToFirst()
                        if (it.isNull(0)) null else it.getLong(0)
                    }
            var time = ((maxOf(floor, last ?: floor) / step) + 1) * step
            while (time < now) {
                add(source.sourceId, MockClimateSource.sampleAt(time))
                time += step
            }
            db.delete(
                "samples",
                "source=? AND at<?",
                arrayOf(source.sourceId, (floor - DAY).toString()),
            )
            db.setTransactionSuccessful()
        } finally {
            db.endTransaction()
        }
    }

    fun summary(source: String, metric: Metric, period: Period, now: Long): Summary {
        val start = now - period.duration
        val field = metric.column
        val table = if (source.startsWith("arduino:")) "arduino_samples" else "samples"
        val sql =
            """SELECT min((at - ?) / ?, CAST(? AS INTEGER)), min($field), sum($field), max($field), count($field)
            FROM $table WHERE source=? AND at>=? AND at<=? AND $field IS NOT NULL GROUP BY 1 ORDER BY 1"""
        val args =
            arrayOf(
                start.toString(),
                (period.duration / period.bins).toString(),
                (period.bins - 1).toString(),
                source,
                start.toString(),
                now.toString(),
            )
        val buckets = MutableList<Double?>(period.bins) { null }
        var count = 0L
        var sum = 0.0
        var min: Double? = null
        var max: Double? = null
        readableDatabase.rawQuery(sql, args).use { c ->
            while (c.moveToNext()) {
                val n = c.getLong(4)
                val subtotal = c.getDouble(2)
                buckets[c.getInt(0).coerceIn(buckets.indices)] = subtotal / n
                min = min?.let { minOf(it, c.getDouble(1)) } ?: c.getDouble(1)
                max = max?.let { maxOf(it, c.getDouble(3)) } ?: c.getDouble(3)
                sum += subtotal
                count += n
            }
        }
        return Summary(min, if (count == 0L) null else sum / count, max, count, start, now, buckets)
    }
}
