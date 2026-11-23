package com.aksaeri.voicekey

import android.media.AudioDeviceInfo
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * The pure rules behind [SettingsActivity]'s microphone picker: which device
 * types are worth offering, and how a device is labelled. Motivated by a
 * Phone X Pro report where an unfiltered list showed six entries, five of
 * them "Phone X Pro" with only a parenthetical to tell them apart.
 */
class MicPickerTest {

    // -------------------------------------------------------- device filter

    @Test fun externalDeviceTypesPass() {
        assertTrue(isExternalMicType(AudioDeviceInfo.TYPE_WIRED_HEADSET))
        assertTrue(isExternalMicType(AudioDeviceInfo.TYPE_WIRED_HEADPHONES))
        assertTrue(isExternalMicType(AudioDeviceInfo.TYPE_BLUETOOTH_SCO))
        assertTrue(isExternalMicType(AudioDeviceInfo.TYPE_BLE_HEADSET))
        assertTrue(isExternalMicType(AudioDeviceInfo.TYPE_USB_DEVICE))
        assertTrue(isExternalMicType(AudioDeviceInfo.TYPE_USB_HEADSET))
        assertTrue(isExternalMicType(AudioDeviceInfo.TYPE_USB_ACCESSORY))
    }

    @Test fun builtinMicIsExcluded() {
        // The type that was never actually distinguishable on real hardware
        // — a phone reports several of these (bottom/top/back).
        assertFalse(isExternalMicType(AudioDeviceInfo.TYPE_BUILTIN_MIC))
    }

    @Test fun internalPlumbingTypesAreExcluded() {
        // The types the phone report's unlabelled "(device)" entries almost
        // certainly were — never real microphone choices.
        assertFalse(isExternalMicType(AudioDeviceInfo.TYPE_TELEPHONY))
        assertFalse(isExternalMicType(AudioDeviceInfo.TYPE_REMOTE_SUBMIX))
        assertFalse(isExternalMicType(AudioDeviceInfo.TYPE_BUS))
        assertFalse(isExternalMicType(AudioDeviceInfo.TYPE_FM_TUNER))
    }

    @Test fun unknownTypeIsExcluded() {
        assertFalse(isExternalMicType(-1))
        assertFalse(isExternalMicType(9999))
    }

    // --------------------------------------------------------------- labels

    @Test fun typeLabelsAreHumanReadable() {
        assertEquals("wired headset", micTypeLabel(AudioDeviceInfo.TYPE_WIRED_HEADSET))
        assertEquals("Bluetooth", micTypeLabel(AudioDeviceInfo.TYPE_BLUETOOTH_SCO))
        assertEquals("USB headset", micTypeLabel(AudioDeviceInfo.TYPE_USB_HEADSET))
    }

    @Test fun productNameMatchingTheModelIsSuppressed() {
        // The Phone X Pro bug: productName mirrors the phone model and
        // says nothing extra, so it must not be appended.
        assertEquals(
            "wired headset",
            micDeviceLabel(AudioDeviceInfo.TYPE_WIRED_HEADSET, "Phone X Pro", "Phone X Pro"),
        )
    }

    @Test fun genuineProductNameIsAppended() {
        assertEquals(
            "Bluetooth — Acme Wireless Headphones",
            micDeviceLabel(AudioDeviceInfo.TYPE_BLUETOOTH_SCO, "Acme Wireless Headphones", "Phone X Pro"),
        )
    }

    @Test fun blankOrNullProductNameIsSuppressed() {
        assertEquals("USB headset", micDeviceLabel(AudioDeviceInfo.TYPE_USB_HEADSET, "", "Phone X Pro"))
        assertEquals("USB headset", micDeviceLabel(AudioDeviceInfo.TYPE_USB_HEADSET, "   ", "Phone X Pro"))
        assertEquals("USB headset", micDeviceLabel(AudioDeviceInfo.TYPE_USB_HEADSET, null, "Phone X Pro"))
    }

    @Test fun productNameIsTrimmedBeforeComparison() {
        assertEquals(
            "wired headset",
            micDeviceLabel(AudioDeviceInfo.TYPE_WIRED_HEADSET, "  Phone X Pro  ", "Phone X Pro"),
        )
    }
}
