// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect.engine

/** The lines of an iCalendar or vCard text, with folded lines put together again. */
private fun lines(text: String) = text.replace("\r\n", "\n").replace(Regex("\n[ \t]"), "").split('\n').filter { it.isNotBlank() }

/** Says when or by what program a text was written, but nothing about the event or person. */
private val STAMPS = setOf("DTSTAMP", "REV", "PRODID", "LAST-MODIFIED", "X-RADICALE-NAME")

/** Where [end] is, but not inside quotes. The length when it is not there. */
private fun find(end: Char, line: String): Int {
    var quoted = false
    line.forEachIndexed { i, c -> if (c == '"') quoted = !quoted else if (c == end && !quoted) return i }
    return line.length
}

/**
 * Whether two texts say the same. A server writes a text again in its own way. So the order of lines
 * and settings does not count, nor needless backslashes, nor how a time zone is described (only its name).
 */
fun sameContent(one: String, other: String): Boolean = facts(one) == facts(other)

/** Each part, such as an alarm, is one fact. So a line that moves to another part is a difference. */
private class Part(val name: String) {
    val facts = mutableListOf<String>()
    override fun toString() = name + facts.sorted()
}

private fun facts(text: String): String {
    val open = ArrayDeque(listOf(Part("")))
    for (line in lines(text)) {
        val colon = find(':', line)
        val name = line.substring(0, colon).substringBefore(';').uppercase()
        val value = line.drop(colon + 1)
        when (name) {
            "BEGIN" -> open.addLast(Part(value.uppercase()))
            "END" -> if (open.size > 1) open.removeLast().let { if (it.name != "VTIMEZONE") open.last().facts += "$it" }
            in STAMPS -> Unit
            else -> open.last().facts += name + settings(line.substring(name.length, colon)) + ":" + plain(name, value)
        }
    }
    while (open.size > 1)
        open.removeLast().let { open.last().facts += "$it" }
    return open.single().toString()
}

private fun plain(name: String, value: String) = when (name) {
    "RRULE", "EXRULE" -> value.split(';').sorted().joinToString(";")
    else -> value.replace(Regex("""\\([,;:])"""), "$1")
}

/** `TYPE=home,cell` and `type=CELL;type=HOME` are the same. */
private fun settings(text: String): List<String> {
    fun split(all: String, at: Char): List<String> {
        val end = find(at, all)
        return listOf(all.substring(0, end)) + if (end < all.length) split(all.substring(end + 1), at) else emptyList()
    }
    return split(text.removePrefix(";"), ';').filter { it.isNotEmpty() }.flatMap { one ->
        val name = one.substringBefore('=').uppercase()
        split(one.substringAfter('=', ""), ',').map { "$name=" + it.replace("\"", "").let { v -> if (name == "TYPE") v.uppercase() else v } }
    }.sorted()
}

/** The same event or contact as a new one. Every occurrence of an event has the UID, so all are changed. */
fun withNewUid(text: String, uid: String): String =
    lines(text).joinToString("") { line ->
        val name = line.substring(0, find(':', line)).substringBefore(';')
        fold(if (name.equals("UID", ignoreCase = true)) "UID:$uid" else line)
    }

/** No line may be longer than 75 bytes. */
private fun fold(line: String): String {
    val out = StringBuilder()
    var bytes = 0
    var i = 0
    while (i < line.length) {
        val c = line.codePointAt(i)
        val size = String(Character.toChars(c)).toByteArray().size
        if (bytes + size > 75) {
            out.append("\r\n ")
            bytes = 1
        }
        out.appendCodePoint(c)
        bytes += size
        i += Character.charCount(c)
    }
    return out.append("\r\n").toString()
}
