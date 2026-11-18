package com.example.smarthouse

import org.junit.Assert.*
import org.junit.Test

class MockSeriesTest {
    @Test
    fun deterministicSamplesStayWithinSensorBounds() {
        val anchor = 1_800_000_000_000L
        val week = (0..672).map { MockClimateSource.sampleAt(anchor + it * HOUR / 4) }
        assertEquals(week.first(), MockClimateSource.sampleAt(anchor))
        assertTrue(week.all { it.temperature!! in -40.0..80.0 && it.humidity!! in 0.0..100.0 })
        assertTrue(week.all { it.light!! in 0..1023 && it.coRaw!! in 0..1023 })
        assertTrue(week.map { it.temperature }.distinct().size > 20)
    }

    @Test
    fun togglingPowerAndRelayPreservesClimateAtTheSameTimestamp() {
        val time = 1_800_000_000_000L
        val mains = MockClimateSource.sampleAt(time)
        assertEquals(time, mains.time)
        assertEquals(false, mains.battery)
        assertEquals(false, mains.relay)
        assertNotNull(mains.temperature)
        assertNotNull(mains.humidity)
        assertNotNull(mains.coRaw)

        assertEquals(mains.copy(relay = true), MockClimateSource.sampleAt(time, relay = true))
        val battery = mains.copy(battery = true, coRaw = null)
        assertEquals(battery, MockClimateSource.sampleAt(time, battery = true))
        assertEquals(
            battery.copy(relay = true),
            MockClimateSource.sampleAt(time, battery = true, relay = true),
        )
    }
}
