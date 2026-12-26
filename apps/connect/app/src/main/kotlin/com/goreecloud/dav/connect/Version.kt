// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect

import com.goreecloud.dav.connect.engine.Conflict
import java.time.Instant
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.time.format.DateTimeParseException

/** What a person needs to see of one version of an event or contact, to choose between two. */
data class Version(val title: String, val day: LocalDate? = null, val time: Instant? = null, val place: String? = null, val more: List<String> = emptyList(), val changed: Instant? = null)

/** Reads only the few lines that are shown. Something odd is left out, never guessed. */
fun versionOf(text: String, zone: ZoneId): Version {
    // Long lines are folded: a line that starts with a space belongs to the one before.
    val lines = text.replace("\r\n", "\n").replace(Regex("\n[ \t]"), "").split('\n')
    val contact = lines.any { it.equals("BEGIN:VCARD", true) }
    val block = if (contact) lines else lines.drop(lines.indexOfFirst { it.equals("BEGIN:VEVENT", true) } + 1).takeWhile { !it.equals("END:VEVENT", true) }
    // An alarm inside the event has its own lines.
    var depth = 0
    val facts = block.mapNotNull { line ->
        if (line.startsWith("BEGIN:", true) && !line.equals("BEGIN:VCARD", true)) depth++
        val head = head(line)
        val fact = if (depth == 0 && head != null) Triple(head.substringBefore(';').substringAfter('.').uppercase(), head.substringAfter(';', ""), line.substring(head.length + 1)) else null
        if (line.startsWith("END:", true) && depth > 0) depth--
        fact
    }
    fun all(name: String) = facts.filter { it.first == name }
    fun words(name: String) = all(name).firstOrNull()?.third?.let(::plain)?.takeIf { it.isNotBlank() }
    val changed = (all("LAST-MODIFIED") + all("REV")).firstOrNull()?.third?.let { moment(it, "", zone)?.first }
    if (contact)
        return Version(words("FN") ?: "Someone without a name", more = (all("TEL") + all("EMAIL") + all("ADR")).map { plain(it.third).removePrefix("tel:").replace(';', ' ').trim() }.filter { it.isNotEmpty() }, changed = changed)
    val start = all("DTSTART").firstOrNull()?.let { moment(it.third, it.second, zone) }
    return Version(words("SUMMARY") ?: "Event without a name", start?.second, start?.first, words("LOCATION"), listOfNotNull(words("DESCRIPTION")), changed)
}

/** Everything before the colon that ends the name and its settings. A colon inside quotes does not count. */
private fun head(line: String): String? {
    var quoted = false
    line.forEachIndexed { i, c ->
        if (c == '"') quoted = !quoted
        if (c == ':' && !quoted) return line.substring(0, i)
    }
    return null
}

private fun plain(text: String) = text.replace(Regex("\\\\(.)")) { if (it.groupValues[1].equals("n", true)) "\n" else it.groupValues[1] }

private val DAY = DateTimeFormatter.ofPattern("yyyyMMdd")
private val TIME = DateTimeFormatter.ofPattern("yyyyMMdd'T'HHmmss")

/** The moment, null for a whole day, and the day where this phone is. */
private fun moment(text: String, settings: String, zone: ZoneId): Pair<Instant?, LocalDate>? = try {
    val value = text.trim().replace("-", "").replace(":", "")
    if ('T' !in value) null to LocalDate.parse(value, DAY)
    else {
        val local = LocalDateTime.parse(value.removeSuffix("Z").take(15), TIME)
        val named = settings.split(';').firstOrNull { it.startsWith("TZID=", true) }?.substringAfter('=')?.trim('"')
        val where = when {
            value.endsWith("Z") -> ZoneOffset.UTC
            named != null -> try { ZoneId.of(named) } catch (_: java.time.DateTimeException) { null }
            else -> zone
        }
        where?.let { local.atZone(it).toInstant() }?.let { it to it.atZone(zone).toLocalDate() }
    }
} catch (_: DateTimeParseException) {
    null
}

/** The question that a conflict asks, and the words on its buttons. */
data class Question(val title: String, val text: String, val mine: Version?, val theirs: Version?, val keepMine: String, val keepTheirs: String, val both: Boolean, val other: String)

/** The end that makes the name of a device unique helps nobody who reads it. */
fun deviceWords(name: String) = name.replace(Regex("(?<=.)-[0-9a-f]{4}$"), "").replace('-', ' ')

fun questionOf(conflict: Conflict, place: String, zone: ZoneId, time: (Instant) -> String): Question {
    val mine = conflict.mine?.let { versionOf(it, zone) }
    val theirs = conflict.theirs?.let { versionOf(it, zone) }
    val name = (theirs ?: mine)?.title ?: "Something"
    val device = conflict.who?.device?.let(::deviceWords)
    val person = conflict.who?.name.takeIf { device == null }
    val other = device ?: person ?: "Other device"
    return when (conflict.kind) {
        Conflict.Kind.CHANGED_TWICE -> {
            val times = mine?.time != null && theirs?.time != null && mine.time != theirs.time && mine.day == theirs.day
            Question(
                "$name was changed twice", "On this phone and ${if (person != null) "by $person" else "on ${device ?: "another device"}"}, before they could sync. Nothing is lost. Which one is right?", mine, theirs,
                if (times) "Keep ${time(mine!!.time!!)}" else "Keep the one from this phone", if (times) "Keep ${time(theirs!!.time!!)}" else "Keep the other one", true, other)
        }
        Conflict.Kind.DELETED_HERE -> Question(
            "$name was deleted here", "But ${person ?: if (device != null) "you" else "someone"} changed it${if (person != null) "" else " on ${device ?: "another device"}"} before that arrived. So it is back for now. What is right?", null, theirs,
            "Delete it everywhere", "Keep it", false, other)
        Conflict.Kind.DELETED_THERE -> Question(
            "$name was deleted ${if (person != null) "by $person" else if (device != null) "on $device" else "elsewhere"}", "But it was changed on this phone before that arrived. What is right?", mine, null, "Keep it", "Leave it deleted", false, other)
        Conflict.Kind.NOT_ALLOWED -> Question(
            "$name could not be saved", "In “$place” you can only look. What you wrote is kept here, so you can put it somewhere else.", mine, null, "", "I no longer need it", false, other)
    }
}
