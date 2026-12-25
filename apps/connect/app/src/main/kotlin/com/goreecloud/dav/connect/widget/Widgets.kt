// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect.widget

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.view.View
import android.widget.RemoteViews
import com.goreecloud.dav.connect.MainActivity
import com.goreecloud.dav.connect.Need
import com.goreecloud.dav.connect.R
import com.goreecloud.dav.connect.Shown
import com.goreecloud.dav.connect.briefly
import com.goreecloud.dav.connect.connectApp
import com.goreecloud.dav.connect.engine.Background
import com.goreecloud.dav.connect.statusOf
import com.goreecloud.dav.connect.todayOf
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import java.time.Instant
import java.time.ZoneId

/** Two widgets: the state at a glance, and the same with a button. Neither shows a name of an event, a person or a calendar. */
object Widgets {
    fun draw(context: Context) {
        val manager = AppWidgetManager.getInstance(context) ?: return
        val shown = context.connectApp.shown.value ?: return
        manager.getAppWidgetIds(ComponentName(context, StateWidget::class.java)).forEach { manager.updateAppWidget(it, small(context, shown, Instant.now())) }
        manager.getAppWidgetIds(ComponentName(context, SyncWidget::class.java)).forEach { manager.updateAppWidget(it, wide(context, shown, Instant.now(), ZoneId.systemDefault())) }
    }

    private fun opening(context: Context) = PendingIntent.getActivity(
        context, 1, Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP), PendingIntent.FLAG_IMMUTABLE)

    fun small(context: Context, shown: Shown, now: Instant) = RemoteViews(context.packageName, R.layout.widget_state).apply {
        val status = statusOf(shown, now)
        setTextViewText(R.id.title, status.short)
        val detail = when {
            shown.login == null -> "Tap to open"
            status.need == Need.DECIDE || status.need == Need.SIGN_IN || status.need == Need.PERMISSION -> "Tap to see"
            else -> shown.synced?.let { briefly(it, now) } ?: "Tap to open"
        }
        setTextViewText(R.id.detail, detail)
        setOnClickPendingIntent(android.R.id.background, opening(context))
    }

    fun wide(context: Context, shown: Shown, now: Instant, zone: ZoneId) = RemoteViews(context.packageName, R.layout.widget_sync).apply {
        val status = statusOf(shown, now)
        setTextViewText(R.id.title, status.short)
        val fine = status.need == Need.NOTHING
        setTextViewText(R.id.detail, when {
            shown.login == null -> "Open DAV Connect to sign in"
            !fine -> "Tap to see"
            status.short == "Up to date" || status.turning -> todayOf(shown, now, zone)
            else -> shown.synced?.let { "Last synced ${briefly(it, now).replaceFirstChar(Char::lowercase)}" } ?: "Starts in a moment"
        })
        // Where the person has to do something first, the button would promise too much.
        setViewVisibility(R.id.button, if (fine) View.VISIBLE else View.GONE)
        setContentDescription(R.id.button, if (status.turning) "Syncing" else "Sync now")
        setOnClickPendingIntent(R.id.button, PendingIntent.getBroadcast(context, 2, Intent(context, SyncWidget::class.java).setAction(SyncWidget.SYNC), PendingIntent.FLAG_IMMUTABLE))
        setOnClickPendingIntent(android.R.id.background, opening(context))
    }
}

/** Android asks when a widget is placed or changed, and every half hour, so that "2 min ago" stays true. */
abstract class ConnectWidget : AppWidgetProvider() {
    override fun onUpdate(context: Context, manager: AppWidgetManager, ids: IntArray) = later(context)
    override fun onAppWidgetOptionsChanged(context: Context, manager: AppWidgetManager, id: Int, options: Bundle) = later(context)

    private fun later(context: Context) {
        val pending = goAsync()
        context.connectApp.scope.launch(Dispatchers.IO) {
            try {
                context.connectApp.load()
                Widgets.draw(context)
            } finally {
                pending?.finish()
            }
        }
    }
}

class StateWidget : ConnectWidget()

class SyncWidget : ConnectWidget() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action == SYNC) Background.soon(context, 0) else super.onReceive(context, intent)
    }

    companion object {
        const val SYNC = "sync"
    }
}
