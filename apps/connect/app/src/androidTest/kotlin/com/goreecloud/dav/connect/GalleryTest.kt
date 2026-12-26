// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect

import android.content.Intent
import android.graphics.Bitmap
import android.view.ViewGroup
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.view.Gravity
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.Density
import androidx.test.platform.app.InstrumentationRegistry
import com.goreecloud.dav.connect.engine.Conflict
import com.goreecloud.dav.connect.engine.Counts
import com.goreecloud.dav.connect.engine.DeviceLogin
import com.goreecloud.dav.connect.engine.Place
import com.goreecloud.dav.connect.engine.Progress
import com.goreecloud.dav.connect.engine.RemoteCollection
import com.goreecloud.dav.connect.engine.RemoteCollection.Kind
import com.goreecloud.dav.connect.engine.Run
import com.goreecloud.dav.connect.engine.Someone
import com.goreecloud.dav.connect.engine.Stopped.Why
import com.goreecloud.dav.connect.ui.*
import com.goreecloud.dav.connect.widget.Widgets
import com.goreecloud.ui.material3.GoreeDestination
import com.goreecloud.ui.material3.GoreeEdgeToEdgeNavigation
import com.goreecloud.ui.material3.GoreeFrostedGlass
import com.goreecloud.ui.material3.GoreeScreenshotMode
import io.ktor.http.Url
import org.junit.Test
import java.io.File
import java.time.Duration
import java.time.Instant
import java.time.ZoneId

/** Every screen and widget with made-up data, as pictures to compare with the approved drawings. No server needed. */
class GalleryTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val app = instrumentation.targetContext.applicationContext as ConnectApp
    private val zone = ZoneId.of("America/Chicago")
    private val now = Instant.parse("2026-12-25T15:41:00Z")

    private fun place(id: String, name: String, color: Long, kind: Kind = Kind.EVENTS, write: Boolean = true, chosen: Boolean = true, by: String? = null, others: Boolean = false) =
        Place(RemoteCollection(Url("https://dav.example.com/alex/$id/"), kind, name, color.toInt(), write, by, others), chosen, true, if (chosen) now.minusSeconds(120) else null)
    private val family = place("family", "Family", 0xFFD9480F, by = "Anna")
    private val school = place("school", "School", 0xFF2F7D4F, others = true)
    private val work = place("work", "Work shifts", 0xFF3566B8, write = false)
    private val old = place("old", "Old calendar", 0xFFA68A7B, chosen = false)
    private val people = place("people", "People", 0xFF8A4BB0, Kind.CONTACTS)
    private val doctors = place("doctors", "Doctors and school", 0xFFC2860A, Kind.CONTACTS, by = "Ben")
    private val login = DeviceLogin("https://dav.example.com", "alex", "made-up", "phone", Instant.parse("2027-12-25T15:00:00Z"), "Alex Morgan", "alex@example.org", "https://id.example.com/realms/family")
    private fun run(at: String, place: Place, sent: Counts = Counts(), received: Counts = Counts()) = Run(place.there.address, Instant.parse(at), sent, received, 0, 0)
    private val fine = Shown(
        login, listOf(family, school, work, old, people, doctors), mapOf(people.there.address to 214, doctors.there.address to 12),
        listOf(run("2026-12-25T15:39:20Z", school, received = Counts(1)), run("2026-12-25T15:39:10Z", family, received = Counts(1, 1)), run("2026-12-25T15:12:00Z", people, sent = Counts(1)),
            run("2026-12-25T14:31:00Z", family, received = Counts(deleted = 1)), run("2026-12-25T00:04:00Z", school, received = Counts(12)),
            Run(null, Instant.parse("2026-12-24T20:20:00Z"), Counts(), Counts(), 0, 0, Duration.ofHours(3)), run("2026-12-24T17:02:00Z", work, sent = Counts(2))),
        allowed = Kind.entries.toSet())

    private fun event(time: String, changed: String) = "BEGIN:VEVENT\nSUMMARY:Dentist\nDTSTART;TZID=America/Chicago:20270112T$time\nLOCATION:Main Street 4\nLAST-MODIFIED:$changed\nEND:VEVENT\n"
    private val conflict = Conflict(family.there.address.toString(), "a.ics", Conflict.Kind.CHANGED_TWICE, event("100000", "20261225T151200Z"), event("113000", "20261225T145500Z"), "1", now, who = Someone("Anna"))

    private lateinit var activity: MainActivity

    private fun picture(name: String, wait: Long = 500) {
        instrumentation.waitForIdleSync()
        Thread.sleep(wait)
        val folder = File(app.getExternalFilesDir(null), "pictures").apply { mkdirs() }
        File(folder, "$name.png").outputStream().use { instrumentation.uiAutomation.takeScreenshot().compress(Bitmap.CompressFormat.PNG, 100, it) }
    }

    private fun show(name: String, dark: Boolean = false, scale: Float = 1f, content: @Composable () -> Unit) {
        instrumentation.runOnMainSync {
            activity.setContent {
                val density = LocalDensity.current
                CompositionLocalProvider(LocalDensity provides Density(density.density, density.fontScale * scale)) {
                    ConnectTheme(dark, still = true) { Box(Modifier.fillMaxSize().background(look.page)) { content() } }
                }
            }
        }
        picture(name + if (dark) "-dark" else "")
    }

    @Composable
    private fun Framed(tab: String, spots: Spots = remember { Spots() }, content: @Composable (PaddingValues) -> Unit) = GoreeFrostedGlass(true) {
        GoreeEdgeToEdgeNavigation(listOf(
            GoreeDestination("sync", "Sync") { TabIcon(Icons.sync) }, GoreeDestination("activity", "Activity") { TabIcon(Icons.list, Modifier.spot(spots, Spot.ACTIVITY)) },
            GoreeDestination("settings", "Settings") { TabIcon(Icons.gear) }), tab, {}, content = content)
    }

    private val addresses = fine.places.filter { it.chosen }.map { it.there.address }.toSet()
    private fun nothing() {}

    @Test
    fun allScreens() {
        instrumentation.runOnMainSync { app.screenshots.choose(GoreeScreenshotMode.Always); app.screenshots.chooseForSecrets(GoreeScreenshotMode.Always) }
        activity = instrumentation.startActivitySync(Intent(app, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK)) as MainActivity
        val four = listOf(family, school, work, people)
        for (dark in listOf(false, true)) {
            show("01-sign-in", dark) { Box(Modifier.navigationBarsPadding()) { SignInScreen(SigningIn.Ready, "dav.example.com", {}, { _, _, _ -> }, ::nothing) } }
            show("02-choose", dark) { Box(Modifier.navigationBarsPadding()) { ChooseStep(four, addresses, { _, _ -> }, ::nothing) } }
            show("03-allow", dark) { Box(Modifier.navigationBarsPadding()) { AllowStep(Permit.ALLOWED, Permit.OPEN, Permit.OPEN, Kind.entries.toSet(), {}, ::nothing, ::nothing, ::nothing) } }
            show("04-keep", dark) { Box(Modifier.navigationBarsPadding()) { KeepStep(true, {}, "Look every hour", ::nothing, false, ::nothing, ::nothing, ::nothing) } }
            show("05-first-sync", dark) { Box { FirstSyncScreen(fine.copy(places = listOf(family, school.copy(synced = null), work.copy(synced = null), people.copy(synced = null)), progress = Progress(school.there.address, 40, 120), working = true), ::nothing, ::nothing) } }
            show("06-ready", dark) { Box(Modifier.navigationBarsPadding()) { ReadyScreen(fine.copy(places = four), ::nothing, ::nothing) } }
            show("07-main", dark) { Framed("sync") { MainScreen(fine, now, it, ::nothing, { _, _ -> }, {}) } }
            for (tip in 0..2) show("08-tip-${tip + 1}", dark) { val spots = remember { Spots() }; Framed("sync", spots) { MainScreen(fine, now, it, ::nothing, { _, _ -> }, {}, spots) }; TipOver(tip, spots, ::nothing, ::nothing) }
            show("09-conflict", dark) { Framed("sync") { ConflictScreen(1, conflict, questionOf(conflict, "Family", zone) { t -> timeOf(t, zone) }, zone, now, it, false, null, ::nothing, {}, ::nothing) } }
            show("10-activity", dark) { Framed("activity") { ActivityScreen(daysOf(fine, now, zone), it) } }
            show("11-settings", dark) { Framed("settings") { SettingsScreen(login, SettingsWords("When something changes, and every hour", "Off. This app has no AI features yet", "Allowed"), true, true, {}, it, {}, ::nothing, ::nothing) } }
            show("12-support", dark) { Framed("settings") { SupportScreen(it, ::nothing, ::nothing, ::nothing, {}, ::nothing, "0.1.0") } }
            show("13-timing", dark) { Framed("settings") { TimingScreen(true, {}, 60, {}, false, ::nothing, it, ::nothing) } }
            show("14-not-allowed", dark) { Box(Modifier.navigationBarsPadding()) { AllowStep(Permit.REFUSED, Permit.ALLOWED, Permit.OPEN, Kind.entries.toSet(), {}, ::nothing, ::nothing, ::nothing) } }
            show("15-nothing-yet", dark) { Box(Modifier.navigationBarsPadding()) { NothingYetScreen("dav.example.com", ::nothing, ::nothing, false) } }
            show("16-no-connection", dark) { Box { FirstSyncScreen(fine.copy(places = listOf(family, school.copy(synced = null, stopped = Why.OFFLINE))), ::nothing, ::nothing) } }
        }
        show("20-password") { Box(Modifier.navigationBarsPadding()) { SignInScreen(SigningIn.Failed(wordsFor(com.goreecloud.dav.connect.engine.SignInProblem.REFUSED)), "dav.example.com", {}, { _, _, _ -> }, ::nothing, startWithPassword = true) } }
        show("21-needs-you") { Framed("sync") { MainScreen(fine.copy(conflicts = listOf(conflict)), now, it, ::nothing, { _, _ -> }, {}) } }
        show("22-waiting") { Framed("sync") { MainScreen(fine.copy(places = fine.places.map { p -> p.copy(stopped = Why.OFFLINE.takeIf { p.chosen }) }), now, it, ::nothing, { _, _ -> }, {}) } }
        // An app that does not write down when it changed something: once with the time of the server, once without any.
        for ((name, at) in listOf("28-server-time" to now.minusSeconds(3000), "29-no-time" to null)) {
            val bare = conflict.copy(theirs = conflict.theirs!!.lines().filter { !it.startsWith("LAST-MODIFIED") }.joinToString("\n"), who = Someone("Anna", at = at))
            show(name) { Framed("sync") { ConflictScreen(1, bare, questionOf(bare, "Family", zone) { t -> timeOf(t, zone) }, zone, now, it, false, null, ::nothing, {}, ::nothing) } }
        }
        val deleted = conflict.copy(kind = Conflict.Kind.DELETED_THERE, theirs = null)
        show("23-deleted-there") { Framed("sync") { ConflictScreen(2, deleted, questionOf(deleted, "Family", zone) { t -> timeOf(t, zone) }, zone, now, it, false, null, ::nothing, {}, ::nothing) } }
        val refused = conflict.copy(kind = Conflict.Kind.NOT_ALLOWED, theirs = null)
        show("24-only-look") { Framed("sync") { ConflictScreen(1, refused, questionOf(refused, "Work shifts", zone) { t -> timeOf(t, zone) }, zone, now, it, false, null, ::nothing, {}, ::nothing) } }
        show("25-report") { Framed("settings") { ReportScreen("DAV Connect 0.1.0, Android 16, made-up phone", it, ::nothing, { _, _ -> }, {}) } }
        show("26-help") { Framed("settings") { HelpScreen(it, ::nothing) } }
        show("27-about") { Framed("settings") { AboutScreen("0.1.0", it, ::nothing, ::nothing) } }
        show("30-large-main", scale = 1.6f) { Framed("sync") { MainScreen(fine, now, it, ::nothing, { _, _ -> }, {}) } }
        show("30-large-conflict", scale = 1.6f) { Framed("sync") { ConflictScreen(1, conflict, questionOf(conflict, "Family", zone) { t -> timeOf(t, zone) }, zone, now, it, false, null, ::nothing, {}, ::nothing) } }
        show("30-large-settings", scale = 1.6f) { Framed("settings") { SettingsScreen(login, SettingsWords("When something changes, and every hour", "Off. This app has no AI features yet", "Allowed"), true, true, {}, it, {}, ::nothing, ::nothing) } }
        show("31-large-choose", scale = 1.6f) { Box(Modifier.navigationBarsPadding()) { ChooseStep(four, addresses, { _, _ -> }, ::nothing) } }
        show("32-large-tip", scale = 1.6f) { val spots = remember { Spots() }; Framed("sync", spots) { MainScreen(fine, now, it, ::nothing, { _, _ -> }, {}, spots) }; TipOver(1, spots, ::nothing, ::nothing) }
        widgets()
        instrumentation.runOnMainSync { app.screenshots.choose(GoreeScreenshotMode.Block); app.screenshots.chooseForSecrets(GoreeScreenshotMode.Block); activity.finish() }
    }

    private fun widgets() {
        val states = listOf(
            fine, fine.copy(working = true), fine.copy(conflicts = listOf(conflict)), fine.copy(login = null),
            fine.copy(places = fine.places.map { it.copy(stopped = Why.OFFLINE.takeIf { _ -> it.chosen }) }), fine.copy(places = listOf(family.copy(stopped = Why.SERVER))))
        for (dark in listOf(false, true)) {
            instrumentation.uiAutomation.executeShellCommand("cmd uimode night ${if (dark) "yes" else "no"}").close()
            Thread.sleep(1_500)
            // Android starts the screen again when night falls, so take the new one.
            instrumentation.runOnMainSync { activity.finish() }
            activity = instrumentation.startActivitySync(Intent(app, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK)) as MainActivity
            instrumentation.runOnMainSync {
                val night = android.content.res.Configuration(activity.resources.configuration).apply {
                    uiMode = (uiMode and android.content.res.Configuration.UI_MODE_NIGHT_MASK.inv()) or if (dark) android.content.res.Configuration.UI_MODE_NIGHT_YES else android.content.res.Configuration.UI_MODE_NIGHT_NO
                }
                val context = activity.createConfigurationContext(night)
                val dp = activity.resources.displayMetrics.density
                val board = LinearLayout(activity).apply { orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER; setBackgroundColor(if (dark) 0xFF151A20.toInt() else 0xFFC4D6D8.toInt()) }
                fun add(row: LinearLayout, views: android.widget.RemoteViews, w: Int, h: Int) {
                    val frame = FrameLayout(activity)
                    frame.addView(views.apply(context, frame), ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
                    row.addView(frame, LinearLayout.LayoutParams((w * dp).toInt(), (h * dp).toInt()).apply { setMargins((6 * dp).toInt(), (6 * dp).toInt(), (6 * dp).toInt(), (6 * dp).toInt()) })
                }
                for (pair in states.take(4).chunked(2)) board.addView(LinearLayout(activity).apply { gravity = Gravity.CENTER; pair.forEach { add(this, Widgets.small(activity, it, now), 157, 157) } })
                for (state in states) board.addView(LinearLayout(activity).apply { gravity = Gravity.CENTER; add(this, Widgets.wide(activity, state, now, zone), 331, 76) })
                activity.setContentView(board)
            }
            picture("40-widgets" + if (dark) "-dark" else "", 1_000)
        }
        instrumentation.uiAutomation.executeShellCommand("cmd uimode night no").close()
    }
}
