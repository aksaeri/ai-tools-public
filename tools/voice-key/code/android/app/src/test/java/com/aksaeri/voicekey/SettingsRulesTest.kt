package com.aksaeri.voicekey

import org.junit.Assert.assertEquals
import org.junit.Test

/** Settings' connection card (v1.8): status and reason in plain words. */
class SettingsRulesTest {

    @Test fun connectedSaysWhenItLastAnswered() =
        assertEquals("Connected" to "Server answered 4 s ago",
            connectionSummary(Connectivity.Indicator.OK, null, secondsAgo = 4))

    @Test fun connectedJustNow() =
        assertEquals("Connected" to "Server answered just now",
            connectionSummary(Connectivity.Indicator.OK, null, secondsAgo = 0))

    @Test fun unreachableGivesTheReason() =
        assertEquals("Can't reach the server" to "Is the private network on? (timeout)",
            connectionSummary(Connectivity.Indicator.UNREACHABLE, "timeout", secondsAgo = 2))

    @Test fun unreachableWithoutDetail() =
        assertEquals("Can't reach the server" to "Is the private network on?",
            connectionSummary(Connectivity.Indicator.UNREACHABLE, null, secondsAgo = 2))

    @Test fun unknownIsChecking() =
        assertEquals("Checking…" to "",
            connectionSummary(Connectivity.Indicator.UNKNOWN, null, secondsAgo = null))
}
