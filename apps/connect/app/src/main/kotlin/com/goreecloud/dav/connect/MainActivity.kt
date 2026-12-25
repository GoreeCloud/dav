// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect

import android.app.Activity
import android.content.Intent
import android.os.Bundle
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import com.goreecloud.dav.connect.ui.ConnectRoot
import com.goreecloud.dav.connect.ui.ConnectTheme

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        if (savedInstanceState == null) finishSignIn(intent)
        val still = Settings.Global.getFloat(contentResolver, Settings.Global.ANIMATOR_DURATION_SCALE, 1f) == 0f
        setContent { ConnectTheme(still = still) { ConnectRoot(connectApp) } }
    }

    override fun onResume() {
        super.onResume()
        // Something may have been allowed or taken away in Android's settings.
        connectApp.refresh()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        finishSignIn(intent)
    }

    private fun finishSignIn(intent: Intent) {
        if (intent.action == SIGNED_IN) intent.data?.let(connectApp::signedIn)
    }

    companion object {
        const val SIGNED_IN = "signed-in"
    }
}

/** The browser comes back here. Brings the app to the front and closes the browser tab above it. */
class SignInReturnActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        startActivity(Intent(this, MainActivity::class.java).setAction(MainActivity.SIGNED_IN).setData(intent.data)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP))
        finish()
    }
}
