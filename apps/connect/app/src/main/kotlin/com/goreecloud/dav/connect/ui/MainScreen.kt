// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Icon
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.goreecloud.dav.connect.Day
import com.goreecloud.dav.connect.Need
import com.goreecloud.dav.connect.Question
import com.goreecloud.dav.connect.Shown
import com.goreecloud.dav.connect.Version
import com.goreecloud.dav.connect.Way
import com.goreecloud.dav.connect.engine.Choice
import com.goreecloud.dav.connect.engine.Conflict
import com.goreecloud.dav.connect.engine.Place
import com.goreecloud.dav.connect.engine.RemoteCollection.Kind
import com.goreecloud.dav.connect.engine.Stopped.Why
import com.goreecloud.dav.connect.dayName
import com.goreecloud.dav.connect.longDate
import com.goreecloud.dav.connect.many
import com.goreecloud.dav.connect.name
import com.goreecloud.dav.connect.statusOf
import com.goreecloud.dav.connect.timeOf
import io.ktor.http.Url
import java.time.Instant
import java.time.ZoneId

/** What the main screen says under the name of a calendar. */
fun detailOf(place: Place, shown: Shown): String = when {
    !place.shared -> "No longer shared with you. Only here"
    !place.chosen -> "Not on this phone"
    place.stopped == Why.NOT_ALLOWED -> "The server says no"
    place.stopped == Why.PERMISSION -> "Not allowed on this phone"
    !place.there.mayWrite -> "You can only look"
    place.there.by != null -> "Shared by ${place.there.by}"
    place.there.kind == Kind.CONTACTS && shown.counts[place.there.address] != null -> many(shown.counts.getValue(place.there.address), Kind.CONTACTS)
    place.there.othersWrite -> "Everyone can change it"
    else -> "You can change it"
}

/** The main screen says first whether all is well. A switch decides what is on this phone. */
@Composable
fun MainScreen(shown: Shown, now: Instant, around: PaddingValues, onSync: () -> Unit, onSwitch: (Place, Boolean) -> Unit, onNeed: (Need) -> Unit, spots: Spots = remember { Spots() }) {
    val status = statusOf(shown, now)
    Column(Modifier.fillMaxSize().background(look.page).verticalScroll(rememberScrollState())) {
        Box(Modifier.fillMaxWidth().background(look.panel), Alignment.Center) {
            Row(
                Modifier.widthIn(max = 600.dp).fillMaxWidth().padding(top = around.calculateTopPadding()).heightIn(min = 150.dp).padding(24.dp, 8.dp, 16.dp, 12.dp),
                Arrangement.spacedBy(8.dp), Alignment.CenterVertically
            ) {
                Column(Modifier.weight(1f).then(if (status.need == Need.NOTHING || status.need == Need.CHOOSE) Modifier else Modifier.clickable(role = Role.Button) { onNeed(status.need) }).semantics { liveRegion = LiveRegionMode.Polite }) {
                    Heading(status.title, size = 27, line = 32)
                    Words(status.detail, 15, 21, Modifier.padding(top = 6.dp), if (status.need == Need.NOTHING) look.soft else look.warning, if (status.need == Need.NOTHING) FontWeight.Normal else FontWeight.SemiBold)
                }
                Box(Modifier.spot(spots, Spot.RING).clip(CircleShape).clickable(role = Role.Button, enabled = shown.login != null && !status.turning, onClickLabel = "Sync now", onClick = onSync).semantics { contentDescription = if (status.turning) "Syncing" else "Sync now" }) {
                    RingArt(124.dp, look.panel, turning = status.turning)
                }
            }
        }
        Column(Modifier.widthIn(max = 600.dp).align(Alignment.CenterHorizontally).fillMaxWidth().padding(horizontal = 24.dp)) {
            var first = true
            for (kind in listOf(Kind.EVENTS, Kind.CONTACTS)) {
                val some = shown.places.filter { it.there.kind == kind }
                if (some.isEmpty()) continue
                Words(if (kind == Kind.EVENTS) "Calendars" else "Contacts", 15, 20, Modifier.padding(top = if (first) 20.dp else 16.dp).semantics { heading() }, look.brand, FontWeight.SemiBold)
                some.forEachIndexed { i, place ->
                    SwitchLine(
                        place.name, detailOf(place, shown), place.chosen, { onSwitch(place, it) }, if (first && i == minOf(2, some.lastIndex)) Modifier.spot(spots, Spot.SWITCH) else Modifier,
                        last = i == some.lastIndex, min = 63.dp) { Mark(place.mark(shown.places)) }
                }
                first = false
            }
            Gap(20)
        }
        Box(Modifier.padding(bottom = around.calculateBottomPadding()))
    }
}

/** Two versions of one thing, side by side. Shows only what differs or helps to choose. */
@Composable
fun ConflictScreen(number: Int, conflict: Conflict, question: Question, zone: ZoneId, now: Instant, around: PaddingValues, busy: Boolean, problem: String?, onBack: () -> Unit, onDecide: (Choice) -> Unit, onShare: () -> Unit) {
    var mine by remember(conflict.id, conflict.theirETag) { mutableStateOf(true) }
    Column(Modifier.fillMaxSize().background(look.page).verticalScroll(rememberScrollState()).padding(around), horizontalAlignment = Alignment.CenterHorizontally) {
        Column(Modifier.widthIn(max = 600.dp).fillMaxWidth().padding(horizontal = 24.dp)) {
            BackButton(onBack)
            Words(if (number == 1) "1 thing needs you" else "$number things need you", 16, 22, color = look.warning, weight = FontWeight.SemiBold)
            Heading(question.title, Modifier.padding(top = 6.dp, bottom = 10.dp), 30, 36)
            Softly(question.text)
            val one = question.mine
            val other = question.theirs
            if (one != null && other != null) {
                if (one.day != null && one.day == other.day) Words(longDate(one.day), 17, 23, Modifier.padding(top = 26.dp, bottom = 10.dp), weight = FontWeight.SemiBold) else Gap(24)
                Row(Modifier.fillMaxWidth().selectableGroup(), Arrangement.spacedBy(6.dp)) {
                    Side("This phone", one, other, conflict.noticed, zone, now, mine, Modifier.weight(1f)) { mine = true }
                    Side(question.other, other, one, conflict.who?.at, zone, now, !mine, Modifier.weight(1f)) { mine = false }
                }
                Gap(26)
                MainButton(if (mine) question.keepMine else question.keepTheirs, { onDecide(if (mine) Choice.MINE else Choice.THEIRS) }, enabled = !busy)
                if (question.both) QuietButton(if (conflict.fileName.endsWith(".vcf")) "Keep both as two contacts" else "Keep both as two events", { onDecide(Choice.BOTH) })
            } else {
                val only = one ?: other
                if (only != null) Side(if (one != null) "This phone" else question.other, only, null, if (one == null) conflict.who?.at else null, zone, now, true, Modifier.padding(top = 24.dp).fillMaxWidth(), null)
                Gap(26)
                if (question.keepMine.isNotEmpty()) {
                    // What keeps something comes first, what deletes it second.
                    val keeps = if (one != null) Choice.MINE else Choice.THEIRS
                    MainButton(if (keeps == Choice.MINE) question.keepMine else question.keepTheirs, { onDecide(keeps) }, enabled = !busy)
                    QuietButton(if (keeps == Choice.MINE) question.keepTheirs else question.keepMine, { onDecide(if (keeps == Choice.MINE) Choice.THEIRS else Choice.MINE) })
                } else {
                    MainButton("Share it", onShare, enabled = !busy)
                    QuietButton(question.keepTheirs, { onDecide(Choice.THEIRS) })
                }
            }
            if (problem != null) Words(problem, 15, 21, Modifier.fillMaxWidth().padding(top = 8.dp).semantics { liveRegion = LiveRegionMode.Polite }, look.warning, FontWeight.Medium, TextAlign.Center)
            Words("What you do not keep stays in the history for a year.", 14, 20, Modifier.fillMaxWidth().padding(top = 10.dp, bottom = 20.dp), look.soft, align = TextAlign.Center)
        }
    }
}

@Composable
private fun Side(who: String, version: Version, other: Version?, known: Instant?, zone: ZoneId, now: Instant, chosen: Boolean, modifier: Modifier, onChoose: (() -> Unit)?) {
    val shape = RoundedCornerShape(22.dp)
    Column(
        modifier.clip(shape).background(if (chosen) look.tint else look.page)
            .then(if (onChoose != null) Modifier.selectable(chosen, role = Role.RadioButton, onClick = onChoose) else Modifier).padding(18.dp, 16.dp, 14.dp, 18.dp)
    ) {
        Words(who, 15, 20, color = if (chosen) look.onTint else look.brand, weight = FontWeight.SemiBold)
        val today = now.atZone(zone).toLocalDate()
        val at = version.changed ?: known
        // Without a time the line stays, so that both versions stand at the same height.
        if (at != null) Words("${dayName(at.atZone(zone).toLocalDate(), today)}, ${timeOf(at, zone)}", 14, 19, color = look.soft)
        else if (other != null) Words("", 14, 19)
        Gap(12)
        if (other != null && version.title != other.title || other == null) Words(version.title, 19, 25, weight = FontWeight.Bold)
        if (version.day != null && (other == null || version.day != other.day)) Words(longDate(version.day), 16, 22, weight = FontWeight.Medium)
        if (version.time != null) Words(timeOf(version.time, zone), 27, 34, weight = FontWeight.Bold, tight = true)
        else if (version.day != null) Words("All day", 22, 28, weight = FontWeight.Bold)
        version.place?.let { Words(it, 15, 21, Modifier.padding(top = 4.dp), weight = FontWeight.Medium) }
        for (more in version.more.filter { other == null || version.day == null || it !in other.more }) Words(more.take(200), 15, 21, Modifier.padding(top = 4.dp))
        if (other != null && version.copy(changed = null) == other.copy(changed = null)) Words("Looks the same here. The difference is in the details.", 14, 19, Modifier.padding(top = 6.dp), look.soft)
    }
}

@Composable
fun ActivityScreen(days: List<Day>, around: PaddingValues) =
    Column(Modifier.fillMaxSize().background(look.page).verticalScroll(rememberScrollState()).padding(around), horizontalAlignment = Alignment.CenterHorizontally) {
        Column(Modifier.widthIn(max = 600.dp).fillMaxWidth().padding(24.dp, 20.dp)) {
            Heading("Activity", size = 32, line = 38)
            if (days.isEmpty()) Softly("Nothing came or went yet. As soon as something changes, you see it here for a month.", Modifier.padding(top = 12.dp))
            for (day in days) {
                Words(day.name, 15, 20, Modifier.padding(top = 22.dp).semantics { heading() }, look.brand, FontWeight.SemiBold)
                day.moments.forEachIndexed { i, moment ->
                    Line(moment.title, moment.detail, last = i == day.moments.lastIndex, min = 63.dp, start = {
                        Icon(when (moment.way) { Way.CAME -> Icons.came; Way.WENT -> Icons.went; Way.DELETED -> Icons.bin; Way.WAITED -> Icons.clock }, null, tint = look.brand)
                    })
                }
            }
        }
    }
