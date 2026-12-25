// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Icon
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.goreecloud.dav.connect.Shown
import com.goreecloud.dav.connect.engine.Place
import com.goreecloud.dav.connect.engine.RemoteCollection.Kind
import com.goreecloud.dav.connect.engine.Stopped.Why
import com.goreecloud.dav.connect.many
import com.goreecloud.dav.connect.name
import io.ktor.http.Url

/** The top of a setup step. The ring closes as the setup moves on. */
@Composable
private fun StepTop(step: Int, onBack: (() -> Unit)?, picture: DrawScope.(Offset) -> Unit) {
    val p = look
    Hill(272.dp, draw = {
        val center = Offset(size.width / 2, 146.dp.toPx())
        bigRing(center, p.track, p.ring, step / 3f)
        picture(center)
    }) {
        if (onBack != null) BackButton(onBack, Modifier.statusBarsPadding().padding(start = 24.dp, top = 4.dp), p.onHero)
        // With very large text it would lie on the ring, and the ring says the same.
        val size = (14 / (LocalDensity.current.fontScale / 1.2f).coerceAtLeast(1f)).toInt()
        Words("Step $step of 3", size, size + 6, Modifier.align(Alignment.TopEnd).statusBarsPadding().padding(top = 14.dp, end = 24.dp), p.onHero, FontWeight.SemiBold)
    }
}

private val usual = listOf(0xFFD9480F, 0xFF2F7D4F, 0xFF3566B8, 0xFFA68A7B, 0xFF8A4BB0, 0xFFC2860A).map { Color(it) }

/** The calendar's own color, or a steady one of ours. */
fun Place.mark(all: List<Place>): Color = there.color?.let { Color(it).copy(alpha = 1f) } ?: usual[all.indexOfFirst { it.there.address == there.address }.coerceAtLeast(0) % usual.size]

@Composable
fun ChooseStep(places: List<Place>, chosen: Set<Url>, onChoose: (Url, Boolean) -> Unit, onNext: () -> Unit) {
    val behind = look.hero
    Sheet(
        top = { StepTop(1, null) { center -> asIcon(Offset(center.x + 0.5.dp.toPx(), center.y), 240.dp) { pageAndCard(behind) } } },
        bottom = {
            Words("You can change this any time.", 14, 20, Modifier.fillMaxWidth().padding(bottom = 14.dp), look.soft, align = TextAlign.Center)
            MainButton("Continue", onNext)
        }
    ) {
        Heading("What should be on this phone?")
        Gap(10)
        places.forEachIndexed { i, place ->
            val what = if (place.there.kind == Kind.EVENTS) "Calendar" else "Contacts"
            SwitchLine(place.name, if (place.there.mayWrite) what else "$what, you can only look", place.there.address in chosen, { onChoose(place.there.address, it) }, last = i == places.lastIndex) { Mark(place.mark(places)) }
        }
    }
}

enum class Permit { OPEN, ALLOWED, REFUSED }

@Composable
fun AllowStep(calendar: Permit, contacts: Permit, notices: Permit, wants: Set<Kind>, onAsk: (Kind?) -> Unit, onSettings: () -> Unit, onBack: () -> Unit, onNext: () -> Unit) {
    val dark = look.page.red < 0.5f
    @Composable
    fun ask(name: String, why: String, permit: Permit, last: Boolean, kind: Kind?) = Line(
        name, if (permit == Permit.REFUSED) if (kind == Kind.EVENTS) "Not allowed. Your events cannot show on this phone." else if (kind == Kind.CONTACTS) "Not allowed. Your people cannot show on this phone." else "Not allowed. That is fine too." else why,
        last = last, min = 78.dp, soft = if (permit == Permit.REFUSED && kind != null) look.warning else look.soft) {
        when (permit) {
            Permit.ALLOWED -> Done()
            Permit.OPEN -> SmallButton("Allow", { onAsk(kind) }, Modifier.semantics { contentDescription = "Allow $name" })
            Permit.REFUSED -> SmallButton("Open settings", onSettings, Modifier.semantics { contentDescription = "Open settings to allow $name" })
        }
    }
    val given = listOf(calendar == Permit.ALLOWED && Kind.EVENTS in wants, contacts == Permit.ALLOWED && Kind.CONTACTS in wants)
    val missing = calendar != Permit.ALLOWED && Kind.EVENTS in wants || contacts != Permit.ALLOWED && Kind.CONTACTS in wants
    Sheet(
        top = {
            StepTop(2, onBack) { c ->
                val d = 1.dp.toPx()
                fun box(color: Color, x: Float, y: Float, w: Float, h: Float, r: Float) = drawRoundRect(color, Offset(c.x + (x - 195) * d, c.y + (y - 146) * d), Size(w * d, h * d), CornerRadius(r * d))
                box(if (dark) Color(0xFF8A4320) else Color(0xFF5B1E04), 161f, 92f, 68f, 112f, 15f)
                box(Color.White, 167f, 98f, 56f, 100f, 10f)
                box(Color(0xFFFF7A3D), 167f, 98f, 56f, 20f, 10f)
                box(Color(0xFFFF7A3D), 167f, 108f, 56f, 10f, 0f)
                drawPath(Path().apply { moveTo(c.x - 14 * d, c.y + 8 * d); lineTo(c.x - 4 * d, c.y + 18 * d); lineTo(c.x + 15 * d, c.y - 2 * d) }, Color(0xFF1F7A4C), style = Stroke(9 * d, cap = StrokeCap.Round, join = StrokeJoin.Round))
            }
        },
        bottom = { MainButton(if (!missing || given.none { it }) if (missing) "Continue without them" else "Continue" else if (given[1]) "Continue with contacts only" else "Continue with the calendar only", onNext) }
    ) {
        Heading("Let your calendar and people in")
        Softly("Android asks you once for each. This app changes only what you chose.", Modifier.padding(top = 8.dp, bottom = 6.dp))
        if (Kind.EVENTS in wants) ask("Calendar", "So your events show in every calendar app.", calendar, false, Kind.EVENTS)
        if (Kind.CONTACTS in wants) ask("Contacts", "So your people show when you call or write.", contacts, false, Kind.CONTACTS)
        ask("Notifications", "Optional. Only when something needs you.", notices, true, null)
    }
}

@Composable
fun KeepStep(rightAway: Boolean, onRightAway: (Boolean) -> Unit, every: String, onEvery: () -> Unit, awake: Boolean, onAwake: () -> Unit, onBack: () -> Unit, onNext: () -> Unit) = Sheet(
    top = {
        StepTop(3, onBack) { c ->
            val d = 1.dp.toPx()
            drawCircle(Color.White, 52 * d, c)
            drawCircle(Color(0xFFFF7A3D), 52 * d, c, style = Stroke(9 * d))
            drawPath(Path().apply { moveTo(c.x, c.y - 31 * d); lineTo(c.x, c.y); lineTo(c.x + 19 * d, c.y + 12 * d) }, Color(0xFF5B1E04), style = Stroke(9 * d, cap = StrokeCap.Round, join = StrokeJoin.Round))
        }
    },
    bottom = { MainButton("Finish", onNext) }
) {
    Heading("It keeps itself up to date")
    Softly("This is already set up well. Change it only if you want to.", Modifier.padding(top = 8.dp, bottom = 6.dp))
    SwitchLine("Send changes right away", "So the others see them.", rightAway, onRightAway, min = 78.dp)
    Line(every, "For what the others changed.", min = 68.dp, onClick = onEvery) { Go() }
    Line("Work while the phone sleeps", "Without this, changes may come late.", last = true, min = 78.dp) { if (awake) Done() else SmallButton("Allow", onAwake, Modifier.semantics { contentDescription = "Allow work while the phone sleeps" }) }
}

/** Everything comes in for the first time. It goes on when the person leaves. */
@Composable
fun FirstSyncScreen(shown: Shown, onAgain: () -> Unit, onSkip: () -> Unit) {
    val p = look
    val some = shown.chosen
    val now = shown.progress
    val offline = !shown.working && now == null && some.any { it.stopped == Why.OFFLINE || it.stopped == Why.SERVER }
    val finished = some.count { it.synced != null }
    val part = (finished + if (now != null && now.of > 0) now.done.toFloat() / now.of else 0f) / some.size.coerceAtLeast(1)
    val where = some.find { it.there.address == now?.address }?.name
    val far = if (now != null && now.of > 0) "$where: ${now.done} of ${now.of}. " else ""
    Box(Modifier.fillMaxSize().background(p.hero), Alignment.TopCenter) {
        Column(Modifier.widthIn(max = 600.dp).fillMaxSize().statusBarsPadding().navigationBarsPadding()) {
            Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(28.dp, 16.dp, 28.dp, 12.dp)) {
                RingArt(250.dp, p.hero, Modifier.align(Alignment.CenterHorizontally), turning = !offline)
                Heading(if (offline) "The server cannot be reached" else "Bringing everything here", Modifier.padding(top = 22.dp))
                Softly(
                    if (offline) (if (finished > 0) "$finished of ${some.size} are already here. " else "") + "The rest comes by itself as soon as there is a connection."
                    else far + "You can leave this screen, it goes on.", Modifier.padding(top = 8.dp), p.onHero)
                Box(Modifier.padding(top = 22.dp).fillMaxWidth().height(10.dp).clip(CircleShape).background(p.track).clearAndSetSemantics { contentDescription = "${(part * 100).toInt()} percent" }) {
                    Box(Modifier.fillMaxHeight().fillMaxWidth(part.coerceIn(0.02f, 1f)).background(p.ring, CircleShape))
                }
                Gap(14)
                if (!offline) some.forEachIndexed { i, place ->
                    val here = now?.address == place.there.address
                    val waits = place.stopped == Why.PERMISSION
                    Line(place.name, if (here) "Coming in" else if (waits) "Not allowed on this phone" else if (place.synced != null) "Done" else if (place.stopped != null) "Later" else "Next", last = i == some.lastIndex, min = 56.dp, line = p.track, soft = p.onHero) {
                        if (here) Icon(Icons.sync, null, Modifier.padding(end = 4.dp).size(26.dp), p.onHero) else if (place.synced != null) Done(describe = "Done")
                    }
                }
            }
            if (offline) Column(Modifier.padding(24.dp, 6.dp, 24.dp, 24.dp)) {
                MainButton("Try again", onAgain)
                QuietButton("Go on without it", onSkip, color = p.onHero)
            }
        }
    }
}

@Composable
fun ReadyScreen(shown: Shown, onTour: () -> Unit, onCalendar: () -> Unit) {
    val p = look
    val light = p.page.red > 0.5f
    Sheet(
        top = {
            Hill(440.dp, curve = 40.dp, draw = {
                scatter(if (light) Color.White else Color(0xFFFFD98A), if (light) 1f else .35f, Triple(.077f, 78, .55f), Triple(.856f, 96, .45f), Triple(.062f, 214, .35f), Triple(.887f, 236, .4f), Triple(.144f, 346, .45f), Triple(.8f, 356, .55f))
            }) { RingArt(300.dp, p.hero, Modifier.align(Alignment.TopCenter).padding(top = 62.dp)) }
        },
        bottom = {
            MainButton("Show me around", onTour)
            QuietButton("Open my calendar", onCalendar)
        }
    ) {
        Heading("Everything is here")
        val calendars = shown.chosen.count { it.there.kind == Kind.EVENTS && it.synced != null }
        val people = shown.chosen.filter { it.there.kind == Kind.CONTACTS }.sumOf { shown.counts[it.there.address] ?: 0 }
        val what = listOfNotNull(if (calendars == 1) "1 calendar" else if (calendars > 1) "$calendars calendars" else null, if (people > 0) many(people, Kind.CONTACTS) else null)
        Softly((if (what.isEmpty()) "" else what.joinToString(" and ") + ". ") + "You find them in the calendar and contacts apps you already use.", Modifier.padding(top = 8.dp))
    }
}

@Composable
fun NothingYetScreen(server: String, onAgain: () -> Unit, onOther: () -> Unit, busy: Boolean) {
    val p = look
    Sheet(
        top = {
            Hill(272.dp, draw = {
                val center = Offset(size.width / 2, 146.dp.toPx())
                bigRing(center, p.track, p.ring, 0f)
                asIcon(center, 240.dp) { pageAndCard(p.hero, 0.55f) }
            })
        },
        bottom = {
            MainButton(if (busy) "One moment…" else "Look again", onAgain, enabled = !busy)
            QuietButton("Sign in as someone else", onOther)
        }
    ) {
        Heading("Nothing is here for you yet")
        Softly("You are signed in. The person who runs $server has not given you a calendar or address book.", Modifier.padding(top = 8.dp))
        Softly("As soon as they do, it shows up here.", Modifier.padding(top = 14.dp))
    }
}
