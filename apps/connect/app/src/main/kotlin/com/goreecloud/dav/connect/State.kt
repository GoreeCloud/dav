// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect

import android.text.format.DateFormat
import com.goreecloud.dav.connect.engine.Conflict
import com.goreecloud.dav.connect.engine.Counts
import com.goreecloud.dav.connect.engine.DeviceLogin
import com.goreecloud.dav.connect.engine.Place
import com.goreecloud.dav.connect.engine.Progress
import com.goreecloud.dav.connect.engine.RemoteCollection.Kind
import com.goreecloud.dav.connect.engine.Run
import com.goreecloud.dav.connect.engine.Stopped.Why
import io.ktor.http.Url
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
import java.util.Locale

/** Everything that the screens and the widgets show. */
data class Shown(
    val login: DeviceLogin? = null,
    val places: List<Place> = emptyList(),
    val counts: Map<Url, Int> = emptyMap(),
    val history: List<Run> = emptyList(),
    val conflicts: List<Conflict> = emptyList(),
    val progress: Progress? = null,
    val working: Boolean = false,
    val allowed: Set<Kind> = emptySet()
) {
    val chosen get() = places.filter { it.chosen }
    val synced: Instant? get() = chosen.filter { it.shared }.mapNotNull { it.synced }.minOrNull()
}

enum class Need { NOTHING, DECIDE, SIGN_IN, PERMISSION, CHOOSE }

/** How things are, in one sentence. The first thing that is wrong counts, the worst one first. */
data class Status(val title: String, val detail: String, val short: String, val need: Need = Need.NOTHING, val turning: Boolean = false)

fun statusOf(shown: Shown, now: Instant): Status {
    val last = shown.synced?.let { "Last synced ${ago(it, now)}" } ?: "Not synced yet"
    val why = shown.chosen.filter { it.shared }.mapNotNull { it.stopped }.toSet()
    return when {
        shown.login == null -> Status("Not signed in", "Sign in to sync again", "Not signed in", Need.SIGN_IN)
        Why.SIGN_IN in why || shown.login.until <= now ->
            Status("Please sign in again", "This phone's password no longer works. Everything on this phone stays.", "Sign in again", Need.SIGN_IN)
        shown.conflicts.isNotEmpty() -> Status(
            if (shown.conflicts.size == 1) "1 thing needs you" else "${shown.conflicts.size} things need you", "Nothing is lost. Tap to decide.",
            if (shown.conflicts.size == 1) "1 thing needs you" else "${shown.conflicts.size} need you", Need.DECIDE)
        shown.working || shown.progress != null -> {
            val name = shown.places.find { it.there.address == shown.progress?.address }?.name
            val of = shown.progress?.takeIf { it.of > 0 }?.let { ": ${it.done} of ${it.of}" }.orEmpty()
            Status("Syncing", if (name == null) "Asking your server" else name + of, "Syncing", turning = true)
        }
        Why.PERMISSION in why || Why.PHONE in why && shown.chosen.any { it.there.kind !in shown.allowed } -> {
            val what = shown.chosen.map { it.there.kind }.filter { it !in shown.allowed }.toSet()
            val name = if (what.size > 1) "calendar and contacts" else if (Kind.CONTACTS in what) "contacts" else "calendar"
            Status("Android blocks your $name", "Allow it, then everything comes in.", "Not allowed", Need.PERMISSION)
        }
        shown.chosen.isEmpty() -> Status("Nothing is switched on", "Switch on what should be on this phone.", "Nothing chosen", Need.CHOOSE)
        Why.OFFLINE in why -> Status("Waiting for a connection", "$last. It goes on by itself.", "Waiting")
        why.isNotEmpty() -> Status("Not everything came through", "$last. The app tries again by itself.", "Trying again")
        shown.synced == null -> Status("Ready to sync", "It starts in a moment.", "Ready")
        else -> Status("Everything is up to date", "Synced ${ago(shown.synced!!, now)}", "Up to date")
    }
}

val Place.name get() = there.name ?: there.address.segments.lastOrNull { it.isNotEmpty() }.orEmpty()

fun ago(then: Instant, now: Instant): String {
    val minutes = Duration.between(then, now).toMinutes()
    return when {
        minutes < 1 -> "just now"
        minutes == 1L -> "1 minute ago"
        minutes < 60 -> "$minutes minutes ago"
        minutes < 120 -> "1 hour ago"
        minutes < 24 * 60 -> "${minutes / 60} hours ago"
        minutes < 48 * 60 -> "yesterday"
        else -> "${minutes / (24 * 60)} days ago"
    }
}

/** For the small widget. */
fun briefly(then: Instant, now: Instant): String {
    val minutes = Duration.between(then, now).toMinutes()
    return when {
        minutes < 1 -> "Just now"
        minutes < 60 -> "$minutes min ago"
        minutes < 24 * 60 -> "${minutes / 60} h ago"
        else -> "${minutes / (24 * 60)} d ago"
    }
}

fun many(number: Int, kind: Kind) = if (kind == Kind.EVENTS) if (number == 1) "1 event" else "$number events" else if (number == 1) "1 contact" else "$number contacts"

// Activity

enum class Way { CAME, WENT, DELETED, WAITED }
data class Moment(val way: Way, val title: String, val detail: String)
data class Day(val name: String, val moments: List<Moment>)

fun timeOf(at: Instant, zone: ZoneId): String = DateTimeFormatter.ofLocalizedTime(FormatStyle.SHORT).format(at.atZone(zone))

fun dayName(day: LocalDate, today: LocalDate): String = when (day) {
    today -> "Today"
    today.minusDays(1) -> "Yesterday"
    else -> longDate(day)
}

fun longDate(day: LocalDate): String =
    DateTimeFormatter.ofPattern(DateFormat.getBestDateTimePattern(Locale.getDefault(), "EEEEMMMMd")).format(day)

/** What came and went, day by day. What happened in the same minute is one line. */
fun daysOf(shown: Shown, now: Instant, zone: ZoneId): List<Day> {
    class Part(val at: Instant, val way: Way, val kind: Kind?, var number: Int, val names: MutableList<String>, val waited: Duration? = null)

    val places = shown.places.associateBy { it.there.address }
    val parts = mutableListOf<Part>()
    fun add(run: Run, way: Way, number: Int) {
        if (number == 0) return
        val place = places[run.address]
        val kind = place?.there?.kind ?: Kind.EVENTS
        val name = place?.name ?: "No longer here"
        val same = parts.lastOrNull { it.way == way && it.kind == kind && Duration.between(run.at, it.at).seconds < 60 }
        if (same == null) parts += Part(run.at, way, kind, number, mutableListOf(name))
        else {
            same.number += number
            if (name !in same.names) same.names += name
        }
    }
    fun Counts.changes() = added + changed
    for (run in shown.history) {
        run.waited?.let { parts += Part(run.at, Way.WAITED, null, 0, mutableListOf(), it) }
        add(run, Way.CAME, run.received.changes())
        add(run, Way.WENT, run.sent.changes())
        add(run, Way.DELETED, run.sent.deleted + run.received.deleted)
    }
    val today = now.atZone(zone).toLocalDate()
    return parts.groupBy { it.at.atZone(zone).toLocalDate() }.map { (day, all) ->
        Day(dayName(day, today), all.map { part ->
            val time = timeOf(part.at, zone)
            val waited = part.waited
            if (waited != null)
                Moment(Way.WAITED, "Waited for a connection", "Offline for ${long(waited)} · $time")
            else Moment(
                part.way,
                many(part.number, part.kind!!) + when (part.way) { Way.CAME -> " came in"; Way.WENT -> " sent"; else -> " deleted" },
                part.names.joinToString() + " · $time")
        })
    }
}

private fun long(time: Duration): String = when {
    time.toMinutes() < 120 -> "${time.toMinutes()} minutes"
    time.toHours() < 48 -> "${time.toHours()} hours"
    else -> "${time.toDays()} days"
}

/** For the wide widget: what happened today. */
fun todayOf(shown: Shown, now: Instant, zone: ZoneId): String {
    val today = now.atZone(zone).toLocalDate()
    val kinds = shown.places.associate { it.there.address to it.there.kind }
    val sums = shown.history.filter { it.at.atZone(zone).toLocalDate() == today && it.address != null }
        .groupingBy { kinds[it.address] ?: Kind.EVENTS }
        .fold(0) { sum, run -> sum + run.sent.run { added + changed + deleted } + run.received.run { added + changed + deleted } }
        .filterValues { it > 0 }
    if (sums.isEmpty()) return "Nothing new today"
    return listOf(Kind.EVENTS, Kind.CONTACTS).mapNotNull { kind -> sums[kind]?.let { many(it, kind) } }.joinToString(" and ") + " today"
}
