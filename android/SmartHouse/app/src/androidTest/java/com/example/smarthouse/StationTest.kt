package com.example.smarthouse

import android.content.Context
import android.content.ContextWrapper
import android.content.SharedPreferences
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import java.io.IOException
import java.io.InputStream
import java.time.ZoneOffset
import java.util.UUID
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

    private fun sample(at: Long, t: Double?, h: Double?, source: String = "mock") {
        history.add(source, Reading(at, t, h, null, null, null, null))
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
    fun namesPasswordsAndSingleOwnerAreChecked() {
        assertTrue(runCatching { auth.enter("Я", "12345678", true) }.isFailure)
        assertTrue(runCatching { auth.enter("Гость", "abc", true) }.isFailure)
        auth.enter("Житель", "pass12345", true)
        assertTrue(runCatching { auth.enter("Другой", "pass56789", true) }.isFailure)
        auth.logout()
        assertTrue(runCatching { auth.enter("Другой", "pass12345", false) }.isFailure)
        assertEquals("Житель", auth.owner)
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
        sample(now - DAY - 1, 90.0, 10.0)
        sample(now - DAY, 10.0, 20.0)
        sample(now - HOUR / 2, 20.0, 30.0)
        sample(now, 30.0, null)
        sample(now + 1, 100.0, 90.0)
        sample(now - 100, 100.0, 99.0, "real")
        val s = history.summary("mock", Metric.TEMP, Period.DAY_VIEW, now)
        assertEquals(3L, s.count)
        assertEquals(20.0, s.average!!, 0.00001)
        assertEquals(10.0, s.minimum!!, 0.0)
        assertEquals(30.0, s.maximum!!, 0.0)
        assertEquals(24, s.buckets.size)
        assertEquals(25.0, s.buckets.last()!!, 0.0)
        assertEquals(2L, history.summary("mock", Metric.HUM, Period.DAY_VIEW, now).count)
    }

    @Test
    fun weekIncludesPreviousDaysAndIgnoresMissingValues() {
        sample(now - 7 * DAY - 1, 99.0, 20.0)
        sample(now - 7 * DAY, 14.0, 32.0)
        sample(now - 2 * DAY, 18.0, 50.0)
        sample(now, null, 61.0)
        val week = history.summary("mock", Metric.HUM, Period.WEEK_VIEW, now)
        assertEquals(28, week.buckets.size)
        assertTrue(week.buckets.any { it == null })
        assertEquals(3L, week.count)
        assertEquals(143.0 / 3, week.average!!, 0.000001)
        val day = history.summary("mock", Metric.TEMP, Period.DAY_VIEW, now)
        assertEquals(0L, day.count)
        assertNull(day.average)
    }

    @Test
    fun demoSeedIsIdempotentAndSurvivesReopen() {
        val mock = MockClimateSource(false, false)
        history.prepareDemo(mock, now)
        val before = history.summary(mock.sourceId, Metric.TEMP, Period.WEEK_VIEW, now)
        assertTrue(before.count >= 671)
        assertTrue(before.buckets.all { it != null })
        history.prepareDemo(mock, now)
        history.close()
        history = History(device, tag)
        assertEquals(before, history.summary(mock.sourceId, Metric.TEMP, Period.WEEK_VIEW, now))
        assertEquals(0L, history.summary("arduino", Metric.TEMP, Period.WEEK_VIEW, now).count)
    }

    @Test
    fun mockDeliversConfirmedRelayAndBatteryMode() {
        val received = mutableListOf<Reading>()
        InstrumentationRegistry.getInstrumentation().runOnMainSync {
            val mock = MockClimateSource(false, false)
            mock.start(received::add)
            mock.setRelay(true)
            mock.battery = true
            mock.refresh()
            mock.stop()
            mock.refresh()
        }
        assertEquals(3, received.size)
        assertFalse(received.first().relay!!)
        assertTrue(received[1].relay!!)
        assertTrue(received.last().battery!!)
        assertNull(received.last().coRaw)
    }

    @Test
    fun arduinoHistoryKeepsRecordsByDeviceAndIdEvenWhenTimesMatch() {
        val source = "arduino:one"
        val reading = Reading(now, 24.5, null, 620, 310, null, null)
        val original = ArduinoPacket("12-7", "original", reading)
        assertEquals(ArduinoSave.NEW, history.saveArduino(source, original))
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
        assertEquals(ArduinoSave.NEW, history.saveArduino(source, original.copy(id = "12-8")))
        assertEquals(ArduinoSave.NEW, history.saveArduino("arduino:two", original))
        assertEquals(2L, history.summary(source, Metric.TEMP, Period.DAY_VIEW, now + 1000).count)
        assertEquals(0L, history.summary(source, Metric.HUM, Period.DAY_VIEW, now + 1000).count)
        assertEquals(0L, history.summary("demo.v1", Metric.TEMP, Period.DAY_VIEW, now + 1000).count)
        assertEquals(reading, history.latestArduino(source))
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
        assertNull(history.latestArduino(source))
        assertTrue(replies.isEmpty())
        assertTrue(readings.isEmpty())

        receiveArduino(source, (frame + "\n").byteInputStream(), replies::add, readings::add)
        assertEquals(listOf("ACK:12-7\n"), replies)
        assertEquals(listOf(Reading(now, 24.5, 45.2, 620, 310, null, null)), readings)
        assertEquals(readings.single(), history.latestArduino(source))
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
        assertEquals(24.5, history.latestArduino(source)?.temperature)
        assertTrue(readings.isEmpty())

        history.close()
        history = History(device, tag)
        val replies = mutableListOf<String>()
        receiveArduino(source, (first + next).byteInputStream(), replies::add, readings::add)
        assertEquals(listOf("ACK:12-7\n", "ACK:12-8\n"), replies)
        assertEquals(listOf(25.5), readings.map { it.temperature })
        val summary = history.summary(source, Metric.TEMP, Period.DAY_VIEW, now)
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
        onSaved = onSaved,
    )

    @Test
    fun upgradesExistingDemoHistoryInPlace() {
        history.close()
        val legacy = device.openOrCreateDatabase(tag, Context.MODE_PRIVATE, null)
        legacy.use {
            it.execSQL(
                """CREATE TABLE samples(source TEXT NOT NULL, at INTEGER NOT NULL,
                t REAL, h REAL, light INTEGER, co INTEGER, relay INTEGER, battery INTEGER,
                PRIMARY KEY(source, at)) WITHOUT ROWID"""
            )
            it.execSQL(
                "INSERT INTO samples(source, at, t, h) VALUES ('demo.v1', ?, 23.5, 50.0)",
                arrayOf(now),
            )
            it.version = 1
        }
        history = History(device, tag)
        assertEquals(23.5, history.summary("demo.v1", Metric.TEMP, Period.DAY_VIEW, now).average)
        assertNull(history.latestArduino("arduino:one"))
    }
}
