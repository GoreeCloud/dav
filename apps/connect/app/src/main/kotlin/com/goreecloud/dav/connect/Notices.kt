// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import com.goreecloud.dav.connect.engine.Stopped

/** Speaks up only when the person has to do something. Never says what an event or contact is called. */
class Notices(private val context: Context) {
    private val manager = context.getSystemService(NotificationManager::class.java)
    private val kept = context.getSharedPreferences("notices", Context.MODE_PRIVATE)

    val allowed get() = Build.VERSION.SDK_INT < 33 || context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED

    /** Once for each new reason, not after every sync. */
    fun after(stopped: Stopped?, conflicts: Int) {
        val reason = if (stopped?.why == Stopped.Why.SIGN_IN) "sign in" else if (conflicts > 0) "decide $conflicts" else ""
        val before = kept.getString("told", "").orEmpty()
        if (reason == before) return
        kept.edit().putString("told", reason).apply()
        // Fewer open questions than before is no news.
        val fewer = reason.startsWith("decide") && before.startsWith("decide") && conflicts < (before.substringAfter(' ').toIntOrNull() ?: 0)
        if (reason.isEmpty()) return manager.cancel(ID)
        if (fewer || !allowed) return
        val (title, text) =
            if (reason == "sign in") "Please sign in again" to "Your calendar and contacts stay on this phone until then."
            else (if (conflicts == 1) "1 thing needs you" else "$conflicts things need you") to "Something was changed on two devices. Nothing is lost."
        manager.createNotificationChannel(NotificationChannel(CHANNEL, "When something needs you", NotificationManager.IMPORTANCE_DEFAULT))
        manager.notify(ID, Notification.Builder(context, CHANNEL)
            .setSmallIcon(R.drawable.connect_status).setColor(context.getColor(R.color.brand))
            .setContentTitle(title).setContentText(text).setStyle(Notification.BigTextStyle().bigText(text))
            .setVisibility(Notification.VISIBILITY_PRIVATE).setAutoCancel(true)
            .setContentIntent(PendingIntent.getActivity(context, 0, Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP),
                PendingIntent.FLAG_IMMUTABLE)).build())
    }

    private companion object {
        const val ID = 1
        const val CHANNEL = "needs-you"
    }
}
