package com.aksaeri.voicekey

import android.Manifest
import android.app.Activity
import android.os.Bundle

/** Transparent trampoline: a service (here the floating mic's accessibility
 *  service) cannot show the runtime-permission dialog, so DictationEngine
 *  launches this, which asks and immediately finishes. */
class PermissionActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), 1)
    }

    override fun onRequestPermissionsResult(
        requestCode: Int, permissions: Array<out String>, grantResults: IntArray,
    ) {
        finish()
    }
}
