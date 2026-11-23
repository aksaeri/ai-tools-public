package com.aksaeri.voicekey

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ConnectivityCacheTest {

    @Test fun emptyCacheMisses() {
        val cache = ConnectivityCache(30_000L) { 0L }
        assertNull(cache.get())
    }

    @Test fun freshEntryHits() {
        var clock = 0L
        val cache = ConnectivityCache(30_000L) { clock }
        cache.put(Connectivity.Indicator.OK, null)
        clock = 29_999L
        assertEquals(Connectivity.Indicator.OK to null, cache.get())
    }

    @Test fun entryAtExactTtlBoundaryStillHits() {
        var clock = 0L
        val cache = ConnectivityCache(30_000L) { clock }
        cache.put(Connectivity.Indicator.UNREACHABLE, "timeout")
        clock = 30_000L
        assertEquals(Connectivity.Indicator.UNREACHABLE to "timeout", cache.get())
    }

    @Test fun entryPastTtlMisses() {
        var clock = 0L
        val cache = ConnectivityCache(30_000L) { clock }
        cache.put(Connectivity.Indicator.OK, null)
        clock = 30_001L
        assertNull(cache.get())
    }

    @Test fun repeatedGetsDoNotConsumeOrResetTheEntry() {
        val cache = ConnectivityCache(30_000L) { 0L }
        cache.put(Connectivity.Indicator.OK, null)
        assertEquals(Connectivity.Indicator.OK to null, cache.get())
        assertEquals(Connectivity.Indicator.OK to null, cache.get())
    }

    @Test fun newerResultReplacesOlderAndRestartsTheTtl() {
        var clock = 0L
        val cache = ConnectivityCache(30_000L) { clock }
        cache.put(Connectivity.Indicator.UNREACHABLE, "first failure")
        clock = 10_000L
        cache.put(Connectivity.Indicator.OK, null)
        // 30s after the *new* store (10_000), not the original one (0).
        clock = 39_999L
        assertEquals(Connectivity.Indicator.OK to null, cache.get())
        clock = 40_001L
        assertNull(cache.get())
    }

    // A red dot must clear soon after the network returns (the user,
    // 2026-10-04: Tailscale back, outline still red), so a failure is
    // trusted for less time than a success.
    @Test fun failureExpiresAtItsShorterTtl() {
        var clock = 0L
        val cache = ConnectivityCache(30_000L, failureTtlMs = 5_000L) { clock }
        cache.put(Connectivity.Indicator.UNREACHABLE, "timeout")
        clock = 5_000L
        assertEquals(Connectivity.Indicator.UNREACHABLE to "timeout", cache.get())
        clock = 5_001L
        assertNull(cache.get())
    }

    @Test fun successKeepsTheFullTtlWhenFailuresAreShorter() {
        var clock = 0L
        val cache = ConnectivityCache(30_000L, failureTtlMs = 5_000L) { clock }
        cache.put(Connectivity.Indicator.OK, null)
        clock = 30_000L
        assertEquals(Connectivity.Indicator.OK to null, cache.get())
    }
}
