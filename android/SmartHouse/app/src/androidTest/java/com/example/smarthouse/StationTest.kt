package com.example.smarthouse

import android.content.Context
import android.content.ContextWrapper
import android.content.SharedPreferences
import android.util.Base64
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import java.io.IOException
import java.io.InputStream
import java.time.Instant
import java.time.ZoneOffset
import java.util.UUID
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.PBEKeySpec
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class StationTest {
    private val device = InstrumentationRegistry.getInstrumentation().targetContext
    private val tag = "test-" + UUID.randomUUID()
    private val isolated =
        object : ContextWrapper(device) {
            override fun getSharedPreferences(name: String, mode: Int): SharedPreferences =
                device.getSharedPreferences(tag + name, mode)
        }
    private lateinit var history: History
    private lateinit var auth: Session
    private val now = 1_800_000_000_000L

    @Before
    fun setup() {
        history = History(device, tag)
        auth = Session(isolated)
    }

    @After
    fun cleanup() {
        history.close()
        device.deleteDatabase(tag)
        device.deleteSharedPreferences(tag + "local_account")
    }

    private val source = "arduino:one"
    private var nextId = 0

    private fun sample(at: Long, t: Double?, h: Double?, deviceId: String = source) {
        val reading = Reading(at, t, h, 620, 310)
        history.saveArduino(
            deviceId,
            ArduinoPacket("1-${++nextId}", "reading", reading),
        )
    }

    @Test
    fun accountPersistsAndLogoutRevokes() {
        assertFalse(auth.active())
        auth.enter("Житель", "password-987!", true)
        assertTrue(Session(isolated).active())
        auth.logout()
        assertFalse(auth.active())
        assertTrue(runCatching { auth.enter("Житель", "wrong", false) }.isFailure)
        assertFalse(auth.active())
        auth.enter("Житель", "password-987!", false)
        assertTrue(auth.active())
    }

    @Test
    fun eachProfileKeepsItsOwnCredentialsAndSession() {
        assertTrue(runCatching { auth.enter("Я", "12345678", true) }.isFailure)
        assertTrue(runCatching { auth.enter("Гость", "abc", true) }.isFailure)
        val first = auth.enter("Житель", "pass12345", true)
        assertTrue(runCatching { auth.enter(" ЖИТЕЛЬ ", "pass56789", true) }.isFailure)
        auth.logout()
        assertEquals("Житель", auth.owner)
        val second = auth.enter("Другой", "pass56789", true)
        assertNotEquals(first.databaseName, second.databaseName)
        assertNotEquals(first.preferencesName, second.preferencesName)
        assertEquals(second, Session(isolated).activeProfile())
        auth.logout()
        assertTrue(runCatching { auth.enter("Другой", "pass12345", false) }.isFailure)
        assertEquals(first, auth.enter("житель", "pass12345", false))
        assertEquals(first, Session(isolated).activeProfile())
    }

    @Test
    fun existingProfileKeepsItsPasswordAndOriginalStorage() {
        val password = "existing-pass-2026"
        val salt = ByteArray(18) { it.toByte() }
        val spec = PBEKeySpec(password.toCharArray(), salt, 210_000, 256)
        val digest =
            try {
                SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).encoded
            } finally {
                spec.clearPassword()
            }
        val flags = Base64.URL_SAFE or Base64.NO_WRAP or Base64.NO_PADDING
        isolated
            .getSharedPreferences("local_account", Context.MODE_PRIVATE)
            .edit()
            .putString("owner", "Первый")
            .putString("salt", Base64.encodeToString(salt, flags))
            .putString("hash", Base64.encodeToString(digest, flags))
            .commit()

        val original = auth.enter("Первый", password, false)
        assertEquals("climate.db", original.databaseName)
        assertEquals("station", original.preferencesName)
        assertTrue(runCatching { auth.enter("ПЕРВЫЙ", "different-password", true) }.isFailure)
        auth.logout()
        auth.enter("Второй", "new-password-2026", true)
        auth.logout()
        assertEquals(original, auth.enter("Первый", password, false))
    }

    @Test
    fun expiredAlteredAndRevokedTokensAreRejected() {
        auth.enter("Admin", "password-987!", true)
        val p = isolated.getSharedPreferences("local_account", Context.MODE_PRIVATE)
        val original = p.getString("jwt", null)!!
        val parts = original.split(".")
        assertEquals(3, parts.size)
        assertFalse(auth.active(System.currentTimeMillis() / 1000 + 86401))
        val wrong = if (parts[2][0] == 'a') 'b' else 'a'
        p.edit()
            .putString("jwt", parts[0] + "." + parts[1] + "." + wrong + parts[2].drop(1))
            .commit()
        assertFalse(auth.active())
        p.edit().putString("jwt", original).commit()
        assertTrue(auth.active())
        auth.logout()
        p.edit().putString("jwt", original).commit()
        assertFalse(auth.active())
    }

    @Test
    fun dailyStatsUseRawSamplesAndIncludeBothEndpoints() {
        history.assignRoom(source, DEFAULT_ROOM.id, Long.MIN_VALUE)
        val other = history.addRoom("Зал")
        history.assignRoom("arduino:two", other.id, Long.MIN_VALUE)
        sample(now - DAY - 1, 90.0, 10.0)
        sample(now - DAY, 10.0, 20.0)
        sample(now - HOUR / 2, 20.0, 30.0)
        sample(now, 30.0, null)
        sample(now + 1, 100.0, 90.0)
        sample(now - 100, 100.0, 99.0, "arduino:two")
        val s = history.summary(DEFAULT_ROOM.id, Metric.TEMP, Period.DAY_VIEW, now)
        assertEquals(3L, s.count)
        assertEquals(20.0, s.average!!, 0.00001)
        assertEquals(10.0, s.minimum!!, 0.0)
        assertEquals(30.0, s.maximum!!, 0.0)
        assertEquals(24, s.buckets.size)
        assertEquals(25.0, s.buckets.last()!!, 0.0)
        assertEquals(2L, history.summary(DEFAULT_ROOM.id, Metric.HUM, Period.DAY_VIEW, now).count)
    }

    @Test
    fun weekIncludesPreviousDaysAndIgnoresMissingValues() {
        history.assignRoom(source, DEFAULT_ROOM.id, Long.MIN_VALUE)
        sample(now - 7 * DAY - 1, 99.0, 20.0)
        sample(now - 7 * DAY, 14.0, 32.0)
        sample(now - 2 * DAY, 18.0, 50.0)
        sample(now, null, 61.0)
        val week = history.summary(DEFAULT_ROOM.id, Metric.HUM, Period.WEEK_VIEW, now)
        assertEquals(28, week.buckets.size)
        assertTrue(week.buckets.any { it == null })
        assertEquals(3L, week.count)
        assertEquals(143.0 / 3, week.average!!, 0.000001)
        val day = history.summary(DEFAULT_ROOM.id, Metric.TEMP, Period.DAY_VIEW, now)
        assertEquals(0L, day.count)
        assertNull(day.average)
    }

    @Test
    fun receivedAnalogReadingsAppearInDayAndWeekHistoryByRoom() {
        val bedroom = history.addRoom("Спальня")
        val cutoff = Instant.parse("2026-11-17T20:30:00Z").toEpochMilli()
        history.assignRoom(source, DEFAULT_ROOM.id, cutoff - 7 * DAY)
        history.assignRoom(source, bedroom.id, cutoff)
        val early = "DATA:12-1;T:NA;H:NA;L:0;CO:1023;DT:2026-11-16 20:30:00"
        val late = "DATA:12-2;T:21.0;H:50.0;L:1023;CO:0;DT:2026-11-17 20:30:00"
        val end = cutoff + HOUR

        ArduinoProtocol.receive(
            "$late\n$early\n$late\n".byteInputStream(),
            ZoneOffset.UTC,
            { end },
            save = { history.saveArduino(source, it) },
            send = {},
            onSaved = {},
        )

        assertEquals(1023, history.latest(bedroom.id)?.light)
        assertEquals(0, history.latest(bedroom.id)?.coRaw)
        val bedroomDay = history.summary(bedroom.id, Metric.LIGHT, Period.DAY_VIEW, end)
        assertEquals(1L, bedroomDay.count)
        assertEquals(1023.0, bedroomDay.average)
        assertEquals(0L, history.summary(DEFAULT_ROOM.id, Metric.LIGHT, Period.DAY_VIEW, end).count)
        val livingRoomWeek = history.summary(DEFAULT_ROOM.id, Metric.CO, Period.WEEK_VIEW, end)
        assertEquals(1L, livingRoomWeek.count)
        assertEquals(1023.0, livingRoomWeek.average)
    }

    @Test
    fun importsMicroSdBeforeShowingALiveSampleAndKeepsRoomHistory() {
        val bedroom = history.addRoom("Спальня")
        val moveTime = Instant.parse("2026-12-11T20:00:05Z").toEpochMilli()
        history.assignRoom(source, DEFAULT_ROOM.id, moveTime - HOUR)
        history.assignRoom(source, bedroom.id, moveTime)
        val archived = "DATA:12-1;T:22.0;H:45.0;L:212;CO:317;DT:2026-12-11 20:00:00"
        val live = "DATA:12-2;T:23.0;H:47.0;L:230;CO:332;DT:2026-12-11 20:00:10"
        val readings = mutableListOf<RoomReading>()
        val commands = mutableListOf<String>()
        val archive = ArduinoArchiveSync(
            now = { 0L },
            onBegin = {},
            onEnd = { count, reason ->
                assertNull(reason)
                assertEquals(1, count)
                assertEquals(212, history.latest(DEFAULT_ROOM.id)?.light)
                assertTrue(readings.isEmpty())
                commands += ArduinoProtocol.READY
            },
        )
        ArduinoProtocol.receive(
            "SD BEGIN\n$archived\nSD END\n$archived\n$live\n".byteInputStream(),
            ZoneOffset.UTC, { moveTime + 10_000 },
            save = { history.saveArduino(source, it) },
            send = commands::add,
            onSaved = readings::add,
            archive = archive,
        )
        assertEquals(listOf("READY\n", "ACK:12-1\n", "ACK:12-2\n"), commands)
        assertEquals(bedroom.id, readings.single().roomId)
        assertEquals(332, history.latest(bedroom.id)?.coRaw)
        assertEquals(1L, history.summary(DEFAULT_ROOM.id, Metric.CO, Period.DAY_VIEW, moveTime + 10_000).count)
    }

    @Test
    fun emptyHistoryHasNoGeneratedSamples() {
        assertEquals(listOf(DEFAULT_ROOM), history.rooms())
        assertNull(history.latest(DEFAULT_ROOM.id))
        assertEquals(0L, history.summary(DEFAULT_ROOM.id, Metric.TEMP, Period.WEEK_VIEW, now).count)
    }

    @Test
    fun moveKeepsCommittedAndLateOlderReadingsInThePreviousRoom() {
        val bedroom = history.addRoom("Спальня")
        history.assignRoom(source, DEFAULT_ROOM.id, now - HOUR)
        sample(now - 3_000, 24.0, 40.0)
        // Simulate a post-move frame committed before the room transaction reached SQLite.
        sample(now + 1_000, 22.0, 50.0)
        history.assignRoom(source, bedroom.id, now)
        sample(now - 1_000, 25.0, 42.0)
        sample(now + 2_000, 21.0, 52.0)
        history.close()
        history = History(device, tag)
        assertEquals(bedroom.id, history.currentRoom(source))
        assertEquals(
            bedroom.id,
            history.assignRoom(source, DEFAULT_ROOM.id, now + 3_000, onlyIfNew = true),
        )
        assertEquals(25.0, history.latest(DEFAULT_ROOM.id)?.temperature)
        assertEquals(21.0, history.latest(bedroom.id)?.temperature)
        assertEquals(
            2L,
            history.summary(DEFAULT_ROOM.id, Metric.TEMP, Period.DAY_VIEW, now + 3_000).count,
        )
        assertEquals(
            2L,
            history.summary(bedroom.id, Metric.TEMP, Period.DAY_VIEW, now + 3_000).count,
        )
    }

    @Test
    fun latePacketsUseTheRoomAtCaptureTimeAcrossTwoMoves() {
        val bedroom = history.addRoom("Спальня")
        val hall = history.addRoom("Зал")
        val start = Instant.parse("2026-11-17T17:30:00Z").toEpochMilli()
        history.assignRoom(source, DEFAULT_ROOM.id, start)
        history.assignRoom(source, bedroom.id, start + 15_000)
        history.assignRoom(source, hall.id, start + 20_000)

        val livingRoomPacket = "DATA:12-1;T:21.0;H:45.0;L:620;CO:310;DT:2026-11-17 17:30:14"
        val bedroomPacket = "DATA:12-2;T:22.0;H:45.0;L:620;CO:310;DT:2026-11-17 17:30:15"
        val hallPacket = "DATA:12-3;T:23.0;H:45.0;L:620;CO:310;DT:2026-11-17 17:30:20"
        val wire =
            listOf(hallPacket, livingRoomPacket, bedroomPacket, livingRoomPacket)
                .joinToString(separator = "\n", postfix = "\n")
        val receivedAt = start + 30_000
        val acknowledgements = mutableListOf<String>()
        val publishedRooms = mutableListOf<Long>()
        ArduinoProtocol.receive(
            wire.byteInputStream(),
            ZoneOffset.UTC,
            { receivedAt },
            save = { history.saveArduino(source, it) },
            send = acknowledgements::add,
            onSaved = { publishedRooms.add(it.roomId) },
        )

        assertEquals(
            listOf("ACK:12-3\n", "ACK:12-1\n", "ACK:12-2\n", "ACK:12-1\n"),
            acknowledgements,
        )
        assertEquals(listOf(hall.id, DEFAULT_ROOM.id, bedroom.id), publishedRooms)
        for ((room, temperature) in listOf(DEFAULT_ROOM to 21.0, bedroom to 22.0, hall to 23.0)) {
            val summary = history.summary(room.id, Metric.TEMP, Period.DAY_VIEW, receivedAt)
            assertEquals(1L, summary.count)
            assertEquals(temperature, summary.average)
        }
    }

    @Test
    fun readingsBeforeInitialAssignmentOrWithoutClockStayUnassigned() {
        history.assignRoom(source, DEFAULT_ROOM.id, now)
        sample(now - 1, 23.0, 55.0)
        val noClock =
            ArduinoPacket(
                "1-2",
                "T:22.0;DT:NO_RTC",
                Reading(now + 1, 22.0, null, 620, 310, hasDeviceTime = false),
            )
        assertEquals(ArduinoSave.New(UNASSIGNED_ROOM.id), history.saveArduino(source, noClock))
        val second = history.addRoom("  Зал  ")
        history.assignRoom(source, second.id, now + 1)
        assertEquals("Зал", second.name)
        assertTrue(runCatching { history.addRoom("зал") }.isFailure)
        assertEquals(
            2L,
            history.summary(UNASSIGNED_ROOM.id, Metric.TEMP, Period.DAY_VIEW, now + 2).count,
        )
        assertNull(history.latest(DEFAULT_ROOM.id))
        assertNull(history.latest(second.id))
        val latest = checkNotNull(history.latest(UNASSIGNED_ROOM.id))
        assertEquals(now + 1, latest.time)
        assertFalse(latest.hasDeviceTime)
    }

    @Test
    fun arduinoHistoryKeepsRecordsByDeviceAndIdEvenWhenTimesMatch() {
        val bedroom = history.addRoom("Спальня")
        history.assignRoom(source, DEFAULT_ROOM.id, Long.MIN_VALUE)
        history.assignRoom("arduino:two", bedroom.id, Long.MIN_VALUE)
        val reading = Reading(now, 24.5, null, 620, 310)
        val original = ArduinoPacket("12-7", "original", reading)
        assertEquals(ArduinoSave.New(DEFAULT_ROOM.id), history.saveArduino(source, original))
        history.close()
        history = History(device, tag)
        assertEquals(
            ArduinoSave.REPEAT,
            history.saveArduino(source, original.copy(reading = reading.copy(time = now + 500))),
        )
        assertEquals(
            ArduinoSave.CONFLICT,
            history.saveArduino(source, original.copy(payload = "different")),
        )
        assertEquals(
            ArduinoSave.New(DEFAULT_ROOM.id),
            history.saveArduino(source, original.copy(id = "12-8")),
        )
        assertEquals(ArduinoSave.New(bedroom.id), history.saveArduino("arduino:two", original))
        assertEquals(
            2L,
            history.summary(DEFAULT_ROOM.id, Metric.TEMP, Period.DAY_VIEW, now + 1000).count,
        )
        assertEquals(
            0L,
            history.summary(DEFAULT_ROOM.id, Metric.HUM, Period.DAY_VIEW, now + 1000).count,
        )
        assertEquals(
            1L,
            history.summary(bedroom.id, Metric.TEMP, Period.DAY_VIEW, now + 1000).count,
        )
        assertEquals(reading, history.latest(DEFAULT_ROOM.id))
    }

    @Test
    fun interruptedFrameIsOnlyStoredWhenRetransmittedInFull() {
        val source = "arduino:link-test"
        val frame = "DATA:12-7;T:24.5;H:45.2;L:620;CO:310;DT:NO_RTC"
        val truncated = frame.substringBefore(";CO:").byteInputStream()
        val linkFailure = IOException("Bluetooth input disconnected")
        val brokenInput = object : InputStream() {
            override fun read(): Int = error("Receiver should use buffered reads")

            override fun read(buffer: ByteArray): Int =
                truncated.read(buffer).also { if (it == -1) throw linkFailure }
        }
        val replies = mutableListOf<String>()
        val readings = mutableListOf<Reading>()
        val error = assertThrows(IOException::class.java) {
            receiveArduino(source, brokenInput, replies::add, readings::add)
        }
        assertSame(linkFailure, error)
        assertNull(history.latest(UNASSIGNED_ROOM.id))
        assertTrue(replies.isEmpty())
        assertTrue(readings.isEmpty())

        receiveArduino(source, (frame + "\n").byteInputStream(), replies::add, readings::add)
        assertEquals(listOf("ACK:12-7\n"), replies)
        assertEquals(listOf(Reading(now, 24.5, 45.2, 620, 310, hasDeviceTime = false)), readings)
        assertEquals(readings.single(), history.latest(UNASSIGNED_ROOM.id))
    }

    @Test
    fun frameStoredBeforeLostAckIsAcknowledgedWithoutDuplicateAfterReconnect() {
        val source = "arduino:link-test"
        val first = "DATA:12-7;T:24.5;H:45.2;L:620;CO:310;DT:NO_RTC\n"
        val next = first.replace("12-7", "12-8").replace("24.5", "25.5")
        val readings = mutableListOf<Reading>()
        val linkFailure = IOException("Bluetooth output disconnected")
        val error = assertThrows(IOException::class.java) {
            receiveArduino(source, first.byteInputStream(), { throw linkFailure }, readings::add)
        }
        assertSame(linkFailure, error)
        assertEquals(24.5, history.latest(UNASSIGNED_ROOM.id)?.temperature)
        assertEquals(listOf(24.5), readings.map { it.temperature })
        readings.clear()

        history.close()
        history = History(device, tag)
        val replies = mutableListOf<String>()
        receiveArduino(source, (first + next).byteInputStream(), replies::add, readings::add)
        assertEquals(listOf("ACK:12-7\n", "ACK:12-8\n"), replies)
        assertEquals(listOf(25.5), readings.map { it.temperature })
        val summary = history.summary(UNASSIGNED_ROOM.id, Metric.TEMP, Period.DAY_VIEW, now)
        assertEquals(2L, summary.count)
        assertEquals(25.0, summary.average)
    }

    private fun receiveArduino(
        source: String,
        input: InputStream,
        send: (String) -> Unit,
        onSaved: (Reading) -> Unit,
    ) = ArduinoProtocol.receive(
        input,
        ZoneOffset.UTC,
        { now },
        save = { history.saveArduino(source, it) },
        send = send,
        onSaved = { onSaved(it.reading) },
    )

    @Test
    fun upgradeShowsOldArduinoRecordsAndHidesFormerDemoHistory() {
        history.close()
        device.openOrCreateDatabase(tag, Context.MODE_PRIVATE, null).use {
            it.execSQL(
                """CREATE TABLE samples(source TEXT NOT NULL, at INTEGER NOT NULL,
                t REAL, h REAL, light INTEGER, co INTEGER, relay INTEGER, battery INTEGER,
                PRIMARY KEY(source, at)) WITHOUT ROWID"""
            )
            it.execSQL(
                "INSERT INTO samples(source, at, t, h) VALUES ('demo.v1', ?, 90.0, 50.0)",
                arrayOf(now),
            )
            it.execSQL(
                """CREATE TABLE arduino_samples(source TEXT NOT NULL, record_id TEXT NOT NULL,
                at INTEGER NOT NULL, t REAL, h REAL, light INTEGER NOT NULL, co INTEGER NOT NULL,
                payload TEXT NOT NULL, PRIMARY KEY(source, record_id))"""
            )
            it.execSQL(
                "INSERT INTO arduino_samples VALUES (?, '1-1', ?, 23.5, 50.0, 620, 310, 'T:23.5;DT:2026-11-20 10:00:00')",
                arrayOf(source, now),
            )
            it.execSQL(
                "INSERT INTO arduino_samples VALUES (?, '1-2', ?, 22.5, 50.0, 620, 310, 'T:22.5;DT:NO_RTC')",
                arrayOf(source, now),
            )
            it.version = 2
        }
        history = History(device, tag)
        assertEquals(23.5, history.latest(DEFAULT_ROOM.id)?.temperature)
        assertEquals(22.5, history.latest(UNASSIGNED_ROOM.id)?.temperature)
        assertTrue(checkNotNull(history.latest(DEFAULT_ROOM.id)).hasDeviceTime)
        assertFalse(checkNotNull(history.latest(UNASSIGNED_ROOM.id)).hasDeviceTime)
        assertEquals(1L, history.summary(DEFAULT_ROOM.id, Metric.TEMP, Period.DAY_VIEW, now).count)
        assertEquals(DEFAULT_ROOM.id, history.currentRoom(source))
    }
}
