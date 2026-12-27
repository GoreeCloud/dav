// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect.ui

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.PowerManager
import android.provider.CalendarContract
import android.provider.Settings
import android.widget.Toast
import androidx.activity.compose.BackHandler
import androidx.activity.compose.LocalActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.asPaddingValues
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Icon
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.testTagsAsResourceId
import androidx.compose.ui.unit.dp
import com.goreecloud.dav.connect.BuildConfig
import com.goreecloud.dav.connect.ConnectApp
import com.goreecloud.dav.connect.Need
import com.goreecloud.dav.connect.Shown
import com.goreecloud.dav.connect.daysOf
import com.goreecloud.dav.connect.engine.Background
import com.goreecloud.dav.connect.engine.Choice
import com.goreecloud.dav.connect.engine.Left
import com.goreecloud.dav.connect.engine.Outcome
import com.goreecloud.dav.connect.engine.Place
import com.goreecloud.dav.connect.engine.RemoteCollection.Kind
import com.goreecloud.dav.connect.name
import com.goreecloud.dav.connect.questionOf
import com.goreecloud.dav.connect.timeOf
import com.goreecloud.ui.material3.GoreeAiSettings
import com.goreecloud.ui.material3.GoreeDestination
import com.goreecloud.ui.material3.GoreeEdgeToEdgeNavigation
import com.goreecloud.ui.material3.GoreeFrostedGlass
import com.goreecloud.ui.material3.GoreeScreenshotMode
import com.goreecloud.ui.material3.GoreeScreenshotSettings
import com.goreecloud.ui.material3.GoreeSecretScreen
import io.ktor.http.Url
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.time.Instant
import java.time.ZoneId

const val SOURCE = "https://github.com/GoreeCloud/dav"

fun Context.show(address: String) = try {
    startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(address)))
} catch (_: ActivityNotFoundException) {
    Toast.makeText(this, "This phone has no browser", Toast.LENGTH_LONG).show()
}

private fun Context.ownSettings() =
    startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", packageName, null)))

private fun Context.worksWhileAsleep() = getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(packageName)

@SuppressLint("BatteryLife")    // Syncing on time is what this app is for, and only the person can allow it.
private fun Context.askToWorkWhileAsleep() = try {
    startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.fromParts("package", packageName, null)))
} catch (_: ActivityNotFoundException) {
    ownSettings()
}

@Composable
fun ConnectRoot(app: ConnectApp) {
    val shown by app.shown.collectAsState()
    val now by produceState(Instant.now()) { while (true) { value = Instant.now(); delay(20_000) } }
    Box(Modifier.fillMaxSize().background(look.page).semantics { testTagsAsResourceId = true }) {
        val all = shown ?: return@Box
        var setup by rememberSaveable(all.login == null) { mutableStateOf(all.login != null && !app.steps.setupDone) }
        if (all.login == null) SignedOut(app)
        else if (setup) Setup(app, all) { tour -> app.steps.setupDone = true; if (!tour) app.steps.tipsDone = true; setup = false }
        else Home(app, all, now) { setup = true }
    }
}

@Composable
private fun SignedOut(app: ConnectApp) {
    val context = LocalContext.current
    val state by app.signingIn.collectAsState()
    Box(Modifier.navigationBarsPadding().imePadding()) {
        SignInScreen(state, app.steps.server, { app.signIn(context, it) }, { address, user, word -> app.signIn(address, user, word) }, app::stopSigningIn,
            secret = { page -> GoreeSecretScreen(app.screenshots, page) })
    }
}

/** From signing in to a phone where everything is. Each step can be left and picked up again. */
@Composable
private fun Setup(app: ConnectApp, shown: Shown, onDone: (Boolean) -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var step by rememberSaveable { mutableIntStateOf(0) }
    var chosen by remember { mutableStateOf<Set<Url>?>(null) }
    var busy by remember { mutableStateOf(false) }
    val places = shown.places.filter { it.shared }
    // The first time everything is on. Later it stays as it is.
    val current = chosen ?: if (places.any { it.chosen }) places.filter { it.chosen }.map { it.there.address }.toSet() else places.map { it.there.address }.toSet()
    BackHandler(step in 1..2) { step-- }
    // The first sync has its color down to the edge.
    Box(if (step == 3 && places.isNotEmpty()) Modifier else Modifier.navigationBarsPadding()) {
        when {
            places.isEmpty() -> NothingYetScreen(shown.login!!.server.removePrefix("https://"), { scope.launch { busy = true; try { app.look() } finally { busy = false } } }, { scope.launch { app.signOut(true) } }, busy)
            step == 0 -> ChooseStep(places, current, { address, on -> chosen = if (on) current + address else current - address }) {
                scope.launch { app.choose(current); step = 1 }
            }
            step == 1 -> {
                val permits = rememberPermits(app)
                AllowStep(
                    permits.of(Kind.EVENTS), permits.of(Kind.CONTACTS), permits.of(null), shown.chosen.map { it.there.kind }.toSet(),
                    permits.ask, context::ownSettings, { step = 0 }) { step = 2 }
            }
            step == 2 -> {
                val timing = rememberTiming(app)
                var picking by remember { mutableStateOf(false) }
                KeepStep(timing.rightAway, timing::onRightAway, "Look " + rhythm(timing.minutes).replaceFirstChar(Char::lowercase), { picking = true }, timing.awake, timing.askAwake, { step = 1 }) {
                    Background.start(app)
                    // Goes on in the background when the person leaves the app.
                    Background.soon(app, 60_000)
                    app.syncNow()
                    // All questions are answered. If the app ends now, it does not ask them again.
                    app.steps.setupDone = true
                    step = 3
                }
                if (picking) AlertDialog({ picking = false }, { TextButton({ picking = false }) { Text("Done") } }, title = { Text("Look for what the others changed") }, text = {
                    androidx.compose.foundation.layout.Column { rhythms.forEachIndexed { i, (often, name) -> ChoiceLine(name, "", timing.minutes == often, { timing.onMinutes(often) }, i == rhythms.lastIndex) } }
                })
            }
            step == 3 -> {
                FirstSyncScreen(shown, { app.syncNow() }) { onDone(true) }
                val finished = !shown.working && shown.progress == null && shown.chosen.none { it.synced == null && it.stopped == null }
                val stuck = shown.chosen.any { it.synced == null && it.stopped != null && it.stopped != com.goreecloud.dav.connect.engine.Stopped.Why.PERMISSION }
                LaunchedEffect(finished, stuck) { if (finished && !stuck) { delay(700); step = 4 } }
            }
            else -> ReadyScreen(shown, { onDone(true) }) {
                onDone(false)
                try {
                    context.startActivity(Intent(Intent.ACTION_VIEW, CalendarContract.CONTENT_URI.buildUpon().appendPath("time").appendPath("${System.currentTimeMillis()}").build()))
                } catch (_: ActivityNotFoundException) {
                    Toast.makeText(context, "This phone has no calendar app yet", Toast.LENGTH_LONG).show()
                }
            }
        }
    }
}

private class Permits(val of: (Kind?) -> Permit, val ask: (Kind?) -> Unit)

@Composable
private fun rememberPermits(app: ConnectApp): Permits {
    val activity = LocalActivity.current
    val shown by app.shown.collectAsState()
    var asked by rememberSaveable { mutableStateOf(emptyList<String>()) }
    var again by remember { mutableIntStateOf(0) }
    val launcher = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { asked = asked + it.keys; again++; app.refresh() }
    fun names(kind: Kind?) = when (kind) {
        Kind.EVENTS -> arrayOf(Manifest.permission.READ_CALENDAR, Manifest.permission.WRITE_CALENDAR)
        Kind.CONTACTS -> arrayOf(Manifest.permission.READ_CONTACTS, Manifest.permission.WRITE_CONTACTS)
        null -> if (Build.VERSION.SDK_INT >= 33) arrayOf(Manifest.permission.POST_NOTIFICATIONS) else emptyArray()
    }
    // After a second refusal Android does not ask any more. Then only its settings help.
    fun final(kind: Kind?) = names(kind).any { it in asked && activity?.shouldShowRequestPermissionRationale(it) != true }
    return remember(shown?.allowed, again, asked) {
        Permits({ kind ->
            if (if (kind == null) app.notices.allowed else kind in shown?.allowed.orEmpty()) Permit.ALLOWED else if (final(kind)) Permit.REFUSED else Permit.OPEN
        }, { kind -> launcher.launch(names(kind)) })
    }
}

private class TimingState(private val app: ConnectApp, awake: Boolean, val askAwake: () -> Unit) {
    var rightAway by mutableStateOf(app.timing.rightAway)
        private set
    var minutes by mutableIntStateOf(app.timing.everyMinutes)
        private set
    var awake by mutableStateOf(awake)
    fun onRightAway(yes: Boolean) { rightAway = yes; app.timing.rightAway = yes; Background.start(app) }
    fun onMinutes(often: Int) { minutes = often; app.timing.everyMinutes = often; Background.start(app) }
}

@Composable
private fun rememberTiming(app: ConnectApp): TimingState {
    val context = LocalContext.current
    val state = remember { TimingState(app, context.worksWhileAsleep()) { context.askToWorkWhileAsleep() } }
    // Android's own question lies above the app, so look again when it is gone.
    LaunchedEffect(state) { while (true) { state.awake = context.worksWhileAsleep(); delay(1_000) } }
    return state
}

private const val SYNC = "sync"
private const val ACTIVITY = "activity"
private const val SETTINGS = "settings"

@Composable
private fun Home(app: ConnectApp, shown: Shown, now: Instant, onSetup: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val zone = remember { ZoneId.systemDefault() }
    val spots = remember { Spots() }
    var tab by rememberSaveable { mutableStateOf(SYNC) }
    var inside by rememberSaveable { mutableStateOf<Inside?>(null) }
    var deciding by rememberSaveable { mutableStateOf(false) }
    var problem by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    var tip by rememberSaveable { mutableIntStateOf(if (app.steps.tipsDone) -1 else 0) }
    var asks by remember { mutableStateOf<Ask?>(null) }
    var again by rememberSaveable { mutableStateOf(false) }
    val login = shown.login!!

    if (again) return Box(Modifier.navigationBarsPadding().imePadding()) {
        BackHandler { again = false; app.stopSigningIn() }
        val state by app.signingIn.collectAsState()
        var began by remember { mutableStateOf(false) }
        LaunchedEffect(state) { if (state is com.goreecloud.dav.connect.SigningIn.Working) began = true; if (began && state == com.goreecloud.dav.connect.SigningIn.Ready) again = false }
        SignInScreen(state, login.server.removePrefix("https://"), { app.signIn(context, it) }, { address, user, word -> app.signIn(address, user, word) }, app::stopSigningIn,
            secret = { page -> GoreeSecretScreen(app.screenshots, page) })
    }
    if (inside == Inside.AI) return Box {
        val ai by app.ai.collectAsState()
        ai?.let { GoreeAiSettings(it, app.screenshots, { inside = null }, Modifier.padding(WindowInsets.safeDrawing.asPaddingValues()), hasAiFeature = false) }
        BackHandler { inside = null }
    }
    BackHandler(tab != SYNC || inside != null || deciding) {
        when {
            inside in listOf(Inside.REPORT, Inside.HELP, Inside.ABOUT) -> inside = Inside.SUPPORT
            inside != null -> inside = null
            deciding -> deciding = false
            else -> tab = SYNC
        }
    }

    fun switch(place: Place, on: Boolean, evenUnsent: Boolean = false) {
        if (on) app.turnOn(place.there.address)
        else scope.launch {
            when (app.turnOff(place.there.address, evenUnsent)) {
                Left.DONE -> Unit
                Left.PERMISSION -> context.ownSettings()
                Left.UNSENT, Left.OFFLINE -> asks = Ask("Some changes are not on your server yet", "“${place.name}” has changes that could not be sent. If you remove it now, they are lost.", "Remove anyway") { switch(place, false, true) }
            }
        }
    }

    fun leave(evenUnsent: Boolean) {
        scope.launch {
            when (app.signOut(evenUnsent)) {
                Left.DONE -> Unit
                Left.PERMISSION -> context.ownSettings()
                Left.UNSENT -> asks = Ask("Something is not settled yet", "There are changes that your server does not have, or a question that waits for you. If you sign out now, they are lost.", "Sign out anyway") { leave(true) }
                Left.OFFLINE -> asks = Ask("Your server cannot be reached", "So it cannot withdraw this phone's password now. If you sign out anyway, ask the person who runs the server to remove this phone.", "Sign out anyway") { leave(true) }
            }
        }
    }

    GoreeFrostedGlass(app.glass.isOn) {
        GoreeEdgeToEdgeNavigation(
            listOf(
                GoreeDestination(SYNC, "Sync") { TabIcon(Icons.sync) },
                GoreeDestination(ACTIVITY, "Activity") { TabIcon(Icons.list, Modifier.spot(spots, Spot.ACTIVITY)) },
                GoreeDestination(SETTINGS, "Settings") { TabIcon(Icons.gear) }),
            tab, { tab = it; inside = null; deciding = false }
        ) { around ->
            val conflict = shown.conflicts.firstOrNull()
            when {
                tab == ACTIVITY -> ActivityScreen(remember(shown.history, shown.places, now) { daysOf(shown, now, zone) }, around)
                tab == SETTINGS -> Inner(app, shown, inside, around, { inside = it }, { leave(false) }, onAsk = { asks = it }, onTips = { inside = null; tab = SYNC; tip = 0 }, onSetup = onSetup)
                deciding && conflict != null -> {
                    val place = shown.places.find { it.there.address.toString() == conflict.collection }
                    val question = remember(conflict) { questionOf(conflict, place?.name.orEmpty(), zone) { timeOf(it, zone) } }
                    ConflictScreen(shown.conflicts.size, conflict, question, zone, now, around, busy, problem, { deciding = false }, { choice: Choice ->
                        scope.launch {
                            busy = true
                            problem = null
                            when (app.decide(conflict, choice)) {
                                Outcome.CHANGED_AGAIN -> problem = "It was changed once more in the meantime. Please look again."
                                null -> problem = "Your server cannot be reached. Nothing was decided yet."
                                Outcome.DONE -> if (app.shown.value?.conflicts.isNullOrEmpty()) deciding = false
                            }
                            busy = false
                        }
                    }) {
                        val text = question.mine?.let { listOfNotNull(it.title, it.place).plus(it.more).joinToString("\n") }.orEmpty()
                        context.startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, text), null))
                    }
                }
                else -> MainScreen(shown, now, around, { app.syncNow() }, ::switch, { need ->
                    when (need) {
                        Need.DECIDE -> { problem = null; deciding = true }
                        Need.SIGN_IN -> again = true
                        Need.PERMISSION -> context.ownSettings()
                        else -> Unit
                    }
                }, spots)
            }
        }
    }
    if (tip >= 0) {
        LaunchedEffect(Unit) { tab = SYNC; inside = null; deciding = false }
        fun stop() { tip = -1; app.steps.tipsDone = true }
        BackHandler { stop() }
        TipOver(tip, spots, { if (tip == lastTip) stop() else tip++ }, ::stop)
    }
    asks?.let { ask ->
        AlertDialog({ asks = null }, { TextButton({ asks = null; ask.onYes() }) { Text(ask.yes, color = look.warning) } }, dismissButton = { TextButton({ asks = null }) { Text("Keep it") } }, title = { Text(ask.title) }, text = { Text(ask.text) })
    }
}

class Ask(val title: String, val text: String, val yes: String, val onYes: () -> Unit)

/** As wide as in the approved drawing, where the bar is at the bottom. */
@Composable
fun TabIcon(icon: androidx.compose.ui.graphics.vector.ImageVector, modifier: Modifier = Modifier) {
    val window = LocalConfiguration.current
    // The bar gives the place where somebody is its own color for words. Its icon is yellow.
    val here = LocalContentColor.current == look.onHere
    Box(if (window.screenWidthDp in 340..599) modifier.width(88.dp) else modifier, Alignment.Center) { Icon(icon, null, Modifier.size(22.dp), if (here) look.hereIcon else LocalContentColor.current) }
}

@Composable
private fun Inner(app: ConnectApp, shown: Shown, inside: Inside?, around: PaddingValues, onInside: (Inside?) -> Unit, onSignOut: () -> Unit, onAsk: (Ask) -> Unit, onTips: () -> Unit, onSetup: () -> Unit) {
    val context = LocalContext.current
    val timing = rememberTiming(app)
    val login = shown.login!!
    val version = BuildConfig.VERSION_NAME
    when (inside) {
        Inside.TIMING -> TimingScreen(timing.rightAway, timing::onRightAway, timing.minutes, timing::onMinutes, timing.awake, timing.askAwake, around) { onInside(null) }
        Inside.SCREENSHOTS -> Page(around, "Screenshots", { onInside(null) }) { GoreeScreenshotSettings(app.screenshots, Modifier.padding(top = 16.dp), hasSecretScreens = true) }
        Inside.SUPPORT -> SupportScreen(around, { onInside(null) }, onTips, onSetup, onInside, { context.show("$SOURCE/security/advisories/new") }, version)
        Inside.REPORT -> ReportScreen(
            "DAV Connect $version, Android ${Build.VERSION.RELEASE}, ${Build.MANUFACTURER} ${Build.MODEL}", around, { onInside(Inside.SUPPORT) },
            { title, text -> context.show("$SOURCE/issues/new?title=${Uri.encode("DAV Connect: $title")}&body=${Uri.encode(text)}") }) { text ->
            context.getSystemService(ClipboardManager::class.java).setPrimaryClip(ClipData.newPlainText("DAV Connect", text))
        }
        Inside.HELP -> HelpScreen(around) { onInside(Inside.SUPPORT) }
        Inside.ABOUT -> AboutScreen(version, around, { onInside(Inside.SUPPORT) }) { context.show(SOURCE) }
        else -> {
            val ai by app.ai.collectAsState()
            SettingsScreen(
                login, SettingsWords(
                    timingWords(timing.rightAway, timing.minutes),
                    if (ai?.state?.chosen != null) "Connected. This app has no AI features yet" else "Off. This app has no AI features yet",
                    when (app.screenshots.choices.app) { GoreeScreenshotMode.Block -> "Blocked"; GoreeScreenshotMode.UntilLeaving -> "Allowed until you leave"; GoreeScreenshotMode.Always -> "Allowed" }),
                app.glass.isOn, Build.VERSION.SDK_INT >= Build.VERSION_CODES.S, app.glass::choose, around, onInside, { login.issuer?.let { context.show("$it/account") } }) {
                onAsk(Ask("Sign out of this phone?", "Your calendars and contacts leave this phone. They stay on your server and on your other devices.", "Sign out", onSignOut))
            }
        }
    }
}
