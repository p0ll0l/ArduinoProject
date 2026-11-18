package com.example.smarthouse

import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper

class History(context: Context, database: String = "climate.db") :
    SQLiteOpenHelper(context, database, null, 1) {
    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL(
            """CREATE TABLE samples(source TEXT NOT NULL, at INTEGER NOT NULL,
            t REAL, h REAL, light INTEGER, co INTEGER, relay INTEGER, battery INTEGER,
            PRIMARY KEY(source, at)) WITHOUT ROWID"""
        )
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) = Unit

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
        val sql =
            """SELECT min((at - ?) / ?, CAST(? AS INTEGER)), min($field), sum($field), max($field), count($field)
            FROM samples WHERE source=? AND at>=? AND at<=? AND $field IS NOT NULL GROUP BY 1 ORDER BY 1"""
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
