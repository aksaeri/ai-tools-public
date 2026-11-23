package com.aksaeri.voicekey

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * Updating from Settings (v1.8): the app reads dist/version.json from the
 * same server it dictates to, and installs a newer APK after Android asks.
 */
class UpdateRulesTest {

    @Test fun parsesVersionJson() = assertEquals(
        VersionInfo(9, "1.8", "ab12", 2452390),
        parseVersionInfo("""{"versionCode": 9, "versionName": "1.8", "sha256": "ab12", "size": 2452390}"""),
    )

    @Test fun parsesAcrossLinesAndKeyOrder() = assertEquals(
        VersionInfo(10, "1.9", "ff", 5),
        parseVersionInfo("{\n  \"sha256\": \"ff\",\n  \"size\": 5,\n  \"versionName\": \"1.9\",\n  \"versionCode\": 10\n}\n"),
    )

    @Test fun malformedIsNull() {
        assertNull(parseVersionInfo("<html>404</html>"))
        assertNull(parseVersionInfo("""{"versionCode": "nine", "versionName": "1.8", "sha256": "ab", "size": 1}"""))
        assertNull(parseVersionInfo("""{"versionName": "1.8"}"""))
        assertNull(parseVersionInfo(""))
    }

    @Test fun urlFromServerBase() {
        assertEquals("https://host.example/voice-key/version.json", versionJsonUrl("https://host.example/voice"))
        assertEquals("https://host.example/voice-key/voice-key.apk", apkUrl("https://host.example/voice/"))
        assertNull(versionJsonUrl("not a url"))
    }

    @Test fun newerOnlyWhenHigher() {
        assertTrue(isNewer(9, 8))
        assertFalse(isNewer(8, 8))
        assertFalse(isNewer(7, 8))
    }

    @Test fun verifyChecksSizeAndHash() {
        val info = VersionInfo(9, "1.8", "abc", 100)
        assertTrue(verifyDownload(100, "ABC", info))
        assertFalse(verifyDownload(99, "abc", info))
        assertFalse(verifyDownload(100, "abd", info))
    }
}
