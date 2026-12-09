package com.example.smarthouse

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import java.util.Locale

class History(context: Context, database: String = "climate.db") :
    SQLiteOpenHelper(context, database, null, 3) {

    override fun onConfigure(db: SQLiteDatabase) {
        // The firmware can retire the SD record as soon as it receives an ACK.
        db.execSQL("PRAGMA synchronous=FULL")
    }

    override fun onCreate(db: SQLiteDatabase) {
        createArduinoTable(db)
        addRooms(db)
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {
        if (oldVersion < 2) createArduinoTable(db)
        if (oldVersion < 3) addRooms(db)
    }

    private fun createArduinoTable(db: SQLiteDatabase) {
        db.execSQL(
            """CREATE TABLE arduino_samples(source TEXT NOT NULL, record_id TEXT NOT NULL,
            at INTEGER NOT NULL, t REAL, h REAL, light INTEGER NOT NULL, co INTEGER NOT NULL,
            payload TEXT NOT NULL, PRIMARY KEY(source, record_id))"""
        )
    }

    private fun addRooms(db: SQLiteDatabase) {
        db.execSQL(
            "CREATE TABLE rooms(id INTEGER PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE)"
        )
        db.execSQL(
            "INSERT INTO rooms(id, name, name_key) VALUES (?, ?, ?)",
            arrayOf(DEFAULT_ROOM.id, DEFAULT_ROOM.name, roomKey(DEFAULT_ROOM.name)),
        )
        db.execSQL(
            """CREATE TABLE room_assignments(source TEXT NOT NULL, from_time INTEGER NOT NULL,
            room_id INTEGER NOT NULL, PRIMARY KEY(source, from_time))"""
        )
        db.execSQL("ALTER TABLE arduino_samples ADD COLUMN room_id INTEGER NOT NULL DEFAULT 0")
        db.execSQL("CREATE INDEX arduino_samples_room_time ON arduino_samples(room_id, at)")
        // Use the living room as the upgrade default for real readings from the old layout.
        db.execSQL(
            "UPDATE arduino_samples SET room_id=? WHERE payload NOT LIKE '%;DT:NO_RTC'",
            arrayOf(DEFAULT_ROOM.id),
        )
        db.execSQL(
            "INSERT INTO room_assignments SELECT DISTINCT source, ?, ? FROM arduino_samples",
            arrayOf(Long.MIN_VALUE, DEFAULT_ROOM.id),
        )
    }

    internal fun rooms(): List<Room> =
        readableDatabase.rawQuery("SELECT id,name FROM rooms ORDER BY id", null).use { rows ->
            buildList { while (rows.moveToNext()) add(Room(rows.getLong(0), rows.getString(1))) }
        }

    internal fun addRoom(name: String): Room {
        val trimmed = name.trim()
        val key = roomKey(trimmed)
        require(trimmed.length in 1..40) {
            "Название комнаты должно содержать от 1 до 40 символов."
        }
        require(key != roomKey(UNASSIGNED_ROOM.name)) { "Это название уже используется." }
        val values =
            ContentValues().apply {
                put("name", trimmed)
                put("name_key", key)
            }
        val id =
            writableDatabase.insertWithOnConflict(
                "rooms",
                null,
                values,
                SQLiteDatabase.CONFLICT_IGNORE,
            )
        require(id != -1L) { "Комната с таким названием уже есть." }
        return Room(id, trimmed)
    }

    private fun roomKey(name: String) = name.trim().lowercase(Locale.ROOT)

    internal fun currentRoom(source: String): Long? =
        roomAt(readableDatabase, source, Long.MAX_VALUE)

    private fun roomAt(db: SQLiteDatabase, source: String, time: Long): Long? =
        db.rawQuery(
                "SELECT room_id FROM room_assignments WHERE source=? AND from_time<=? ORDER BY from_time DESC LIMIT 1",
                arrayOf(source, time.toString()),
            )
            .use { rows -> if (rows.moveToFirst()) rows.getLong(0) else null }

    internal fun assignRoom(
        source: String,
        roomId: Long,
        from: Long,
        onlyIfNew: Boolean = false,
    ): Long {
        require(roomId != UNASSIGNED_ROOM.id)
        val db = writableDatabase
        db.beginTransaction()
        try {
            val current = roomAt(db, source, Long.MAX_VALUE)
            val assigned = if (onlyIfNew && current != null) current else roomId
            if (current != assigned) {
                db.execSQL(
                    "INSERT OR REPLACE INTO room_assignments(source, from_time, room_id) VALUES (?, ?, ?)",
                    arrayOf(source, from, assigned),
                )
                // A frame can arrive while the move is waiting for the database writer.
                db.execSQL(
                    "UPDATE arduino_samples SET room_id=? WHERE source=? AND at>=? AND payload NOT LIKE '%;DT:NO_RTC'",
                    arrayOf(assigned, source, from),
                )
            }
            db.setTransactionSuccessful()
            return assigned
        } finally {
            db.endTransaction()
        }
    }

    internal fun saveArduino(source: String, packet: ArduinoPacket): ArduinoSave {
        val reading = packet.reading
        val db = writableDatabase
        db.beginTransaction()
        try {
            val roomId =
                if (packet.hasDeviceTime) roomAt(db, source, reading.time) ?: UNASSIGNED_ROOM.id
                else UNASSIGNED_ROOM.id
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
                    put("room_id", roomId)
                }
            val stored =
                if (
                    db.insertWithOnConflict(
                        "arduino_samples",
                        null,
                        values,
                        SQLiteDatabase.CONFLICT_IGNORE,
                    ) != -1L
                ) {
                    ArduinoSave.New(roomId)
                } else
                    db.rawQuery(
                            "SELECT payload FROM arduino_samples WHERE source=? AND record_id=?",
                            arrayOf(source, packet.id),
                        )
                        .use { rows ->
                            if (rows.moveToFirst() && rows.getString(0) == packet.payload)
                                ArduinoSave.REPEAT
                            else ArduinoSave.CONFLICT
                        }
            db.setTransactionSuccessful()
            return stored
        } finally {
            db.endTransaction()
        }
    }

    internal fun latest(roomId: Long): Reading? =
        readableDatabase
            .rawQuery(
                "SELECT at,t,h,light,co,payload FROM arduino_samples WHERE room_id=? ORDER BY at DESC, rowid DESC LIMIT 1",
                arrayOf(roomId.toString()),
            )
            .use { rows ->
                if (!rows.moveToFirst()) return@use null
                Reading(
                    rows.getLong(0),
                    if (rows.isNull(1)) null else rows.getDouble(1),
                    if (rows.isNull(2)) null else rows.getDouble(2),
                    rows.getInt(3),
                    rows.getInt(4),
                    hasDeviceTime = !rows.getString(5).endsWith(";DT:NO_RTC"),
                )
            }

    fun summary(roomId: Long, metric: Metric, period: Period, now: Long): Summary {
        val start = now - period.duration
        val field = metric.column
        val sql =
            """SELECT min((at - ?) / ?, CAST(? AS INTEGER)), min($field), sum($field), max($field), count($field)
            FROM arduino_samples WHERE room_id=? AND at>=? AND at<=? AND $field IS NOT NULL GROUP BY 1 ORDER BY 1"""
        val args =
            arrayOf(
                start.toString(),
                (period.duration / period.bins).toString(),
                (period.bins - 1).toString(),
                roomId.toString(),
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
