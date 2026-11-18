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
    fun powerAndRelayAreExplicitInEverySample() {
        val r = MockClimateSource.sampleAt(0, battery = true, relay = true)
        assertTrue(r.battery!!)
        assertTrue(r.relay!!)
        assertNull(r.coRaw)
        assertNotNull(r.temperature)
        assertNotNull(r.humidity)
    }
}
