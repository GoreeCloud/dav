// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect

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
import com.goreecloud.dav.connect.ui.detailOf
import com.goreecloud.dav.connect.ui.lettersOf
import com.goreecloud.dav.connect.ui.reportOf
import com.goreecloud.dav.connect.ui.timingWords
import io.ktor.http.Url
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.util.Locale

@RunWith(RobolectricTestRunner::class)
class StateTest {
    private val zone = ZoneId.of("America/Chicago")
    private val now = Instant.parse("2026-12-25T21:00:00Z")
    private val login = DeviceLogin("https://dav.example.org", "anna", "made-up", "phone-0001", now.plusSeconds(9_000_000))

    @Before
    fun words() = Locale.setDefault(Locale.US)

    private fun place(name: String, kind: Kind = Kind.EVENTS, chosen: Boolean = true, synced: Instant? = now.minusSeconds(120), stopped: Why? = null, shared: Boolean = true) =
        Place(RemoteCollection(Url("https://dav.example.org/anna/$name/"), kind, name, null, true), chosen, shared, synced, stopped)
    private val family = place("Family")
    private val people = place("People", Kind.CONTACTS)
    private val fine = Shown(login, listOf(family, people), allowed = setOf(Kind.EVENTS, Kind.CONTACTS))
    private fun with(vararg places: Place) = fine.copy(places = places.toList())
    private val conflict = Conflict(family.there.address.toString(), "a.ics", Conflict.Kind.CHANGED_TWICE, event("Dentist", "20270112T100000"), event("Dentist", "20270112T113000"), "1", now)

    private fun event(title: String, start: String, more: String = "") =
        "BEGIN:VCALENDAR\r\nBEGIN:VTIMEZONE\r\nTZID:America/Chicago\r\nBEGIN:STANDARD\r\nDTSTART:19701101T020000\r\nEND:STANDARD\r\nEND:VTIMEZONE\r\nBEGIN:VEVENT\r\nSUMMARY:$title\r\n" +
                "DTSTART;TZID=America/Chicago:$start\r\nLOCATION:Main Street 4\\, left\r\n${more}BEGIN:VALARM\r\nDESCRIPTION:Alarm\r\nTRIGGER:-PT15M\r\nEND:VALARM\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"

    @Test
    fun `the sentence says what is wrong first`() {
        fun title(shown: Shown) = statusOf(shown, now).title
        assertEquals("Everything is up to date" to "Synced 2 minutes ago", statusOf(fine, now).let { it.title to it.detail })
        assertEquals("Synced 1 hour ago", statusOf(with(family.copy(synced = now.minusSeconds(4000)), people), now).detail)
        assertEquals("Not signed in", title(fine.copy(login = null)))
        assertEquals("Please sign in again", title(fine.copy(login = login.copy(until = now))))
        assertEquals("Please sign in again", title(with(family.copy(stopped = Why.SIGN_IN)).copy(conflicts = listOf(conflict))))
        assertEquals("1 thing needs you", title(fine.copy(conflicts = listOf(conflict), working = true)))
        assertEquals("2 things need you", title(fine.copy(conflicts = listOf(conflict, conflict))))
        assertEquals("Family: 40 of 120", statusOf(fine.copy(progress = Progress(family.there.address, 40, 120)), now).detail)
        assertEquals("Android blocks your calendar", title(with(family.copy(stopped = Why.PERMISSION)).copy(allowed = setOf(Kind.CONTACTS))))
        assertEquals("Android blocks your contacts", title(with(people.copy(stopped = Why.PERMISSION)).copy(allowed = setOf(Kind.EVENTS))))
        assertEquals("Nothing is switched on", title(with(family.copy(chosen = false))))
        assertEquals("Waiting for a connection" to "Last synced 2 minutes ago. It goes on by itself.", statusOf(with(family.copy(stopped = Why.OFFLINE), people), now).let { it.title to it.detail })
        assertEquals("Not everything came through", title(with(family.copy(stopped = Why.SERVER), people)))
        assertEquals("Ready to sync", title(with(family.copy(synced = null))))
        assertEquals("one that is no longer shared does not matter", "Everything is up to date", title(with(family, people.copy(shared = false, synced = null, stopped = Why.GONE))))
        assertEquals(Need.DECIDE, statusOf(fine.copy(conflicts = listOf(conflict)), now).need)
    }

    @Test
    fun `activity in plain words, day by day`() {
        val school = place("School")
        fun run(at: String, place: Place, sent: Counts = Counts(), received: Counts = Counts()) = Run(place.there.address, Instant.parse(at), sent, received, 0, 0)
        val shown = with(family, school, people).copy(history = listOf(
            run("2026-12-25T15:39:20Z", school, received = Counts(1)), run("2026-12-25T15:39:10Z", family, received = Counts(1, 1)),
            run("2026-12-25T15:12:00Z", people, sent = Counts(changed = 1)), run("2026-12-25T14:31:00Z", family, received = Counts(deleted = 1)),
            Run(null, Instant.parse("2026-12-24T20:20:00Z"), Counts(), Counts(), 0, 0, Duration.ofHours(3)),
            Run(Url("https://dav.example.org/anna/gone/"), Instant.parse("2026-12-20T20:20:00Z"), Counts(2), Counts(), 0, 0)))
        val space = "[\\s\\u202f]".toRegex()
        val days = daysOf(shown, now, zone).map { it.name to it.moments.map { m -> "${m.way} ${m.title} | ${m.detail}".replace(space, " ") } }
        assertEquals(listOf(
            "Today" to listOf("CAME 3 events came in | School, Family · 9:39 AM", "WENT 1 contact sent | People · 9:12 AM", "DELETED 1 event deleted | Family · 8:31 AM"),
            "Yesterday" to listOf("WAITED Waited for a connection | Offline for 3 hours · 2:20 PM"),
            "Sunday, December 20" to listOf("WENT 2 events sent | No longer here · 2:20 PM")), days)
        assertEquals("4 events and 1 contact today", todayOf(shown, now, zone))
        assertEquals("Nothing new today", todayOf(fine, now, zone))
    }

    @Test
    fun `what a version says`() {
        val dentist = versionOf(event("Dentist\\, new", "20270112T100000", "DESCRIPTION:Bring the\r\n  letter\\nand card\r\nLAST-MODIFIED:20261225T151200Z\r\n"), zone)
        assertEquals(Version("Dentist, new", LocalDate.of(2027, 1, 12), Instant.parse("2027-01-12T16:00:00Z"), "Main Street 4, left", listOf("Bring the letter\nand card"), Instant.parse("2026-12-25T15:12:00Z")), dentist)
        val day = versionOf("BEGIN:VEVENT\nSUMMARY:Holiday\nDTSTART;VALUE=DATE:20270101\nEND:VEVENT\n", zone)
        assertEquals(LocalDate.of(2027, 1, 1) to null, day.day to day.time)
        assertEquals("an unknown zone is not guessed", null to null, versionOf("BEGIN:VEVENT\nDTSTART;TZID=\"Some: where\":20270101T100000\nEND:VEVENT\n", zone).let { it.day to it.time })
        assertEquals("Event without a name", versionOf("BEGIN:VEVENT\nDTSTART:nonsense\nEND:VEVENT\n", zone).title)
        assertEquals("Event without a name", versionOf("", zone).title)
        assertEquals(Version("Aunt", more = listOf("555-0101", "aunt@example.org")), versionOf("BEGIN:VCARD\nVERSION:4.0\nFN:Aunt\nitem1.TEL;VALUE=uri:tel:555-0101\nEMAIL:aunt@example.org\nEND:VCARD\n", zone))
    }

    @Test
    fun `what a conflict asks`() {
        fun ask(kind: Conflict.Kind, mine: String? = conflict.mine, theirs: String? = conflict.theirs) =
            questionOf(conflict.copy(kind = kind, mine = mine, theirs = theirs), "Work", zone) { it.atZone(zone).toLocalTime().toString() }
        ask(Conflict.Kind.CHANGED_TWICE).let {
            assertEquals(listOf("Dentist was changed twice", "Keep 10:00", "Keep 11:30"), listOf(it.title, it.keepMine, it.keepTheirs))
            assertTrue(it.both)
        }
        ask(Conflict.Kind.CHANGED_TWICE, theirs = event("Dentist", "20270112T100000", "DESCRIPTION:x\r\n")).let { assertEquals("Keep the one from this phone" to "Keep the other one", it.keepMine to it.keepTheirs) }
        ask(Conflict.Kind.DELETED_HERE, mine = null).let { assertEquals("Delete it everywhere" to "Keep it", it.keepMine to it.keepTheirs); assertNull(it.mine); assertFalse(it.both) }
        ask(Conflict.Kind.DELETED_THERE, theirs = null).let { assertEquals("Keep it" to "Leave it deleted", it.keepMine to it.keepTheirs) }
        ask(Conflict.Kind.NOT_ALLOWED, theirs = null).let { assertEquals("" to "Dentist could not be saved", it.keepMine to it.title); assertTrue("“Work”" in it.text) }
    }

    @Test
    fun `whose it is and who changed it`() {
        fun words(there: RemoteCollection, shown: Shown = fine) = detailOf(family.copy(there = there), shown)
        val own = family.there
        assertEquals(listOf("You can change it", "Everyone can change it", "Shared by Anna", "You can only look"),
            listOf(own, own.copy(othersWrite = true), own.copy(by = "Anna", othersWrite = true), own.copy(by = "Anna", mayWrite = false)).map { words(it) })
        val counted = fine.copy(counts = mapOf(people.there.address to 3))
        assertEquals(listOf("3 contacts", "Shared by Ben"), listOf(people.there, people.there.copy(by = "Ben")).map { words(it, counted) })

        fun ask(kind: Conflict.Kind, who: Someone?) = questionOf(conflict.copy(kind = kind, who = who), "Work", zone) { "" }
        val anna = Someone("Anna")
        val mine = Someone("Alex", "Pixel-9-0a4f")
        assertEquals(listOf("Other device", "Anna", "Pixel 9"), listOf(null, anna, mine).map { ask(Conflict.Kind.CHANGED_TWICE, it).other })
        assertEquals(listOf("On this phone and on another device,", "On this phone and by Anna,", "On this phone and on Pixel 9,"), listOf(null, anna, mine).map { ask(Conflict.Kind.CHANGED_TWICE, it).text.substringBefore(" before") })
        assertEquals(listOf("But someone changed it on another device", "But Anna changed it", "But you changed it on Pixel 9"), listOf(null, anna, mine).map { ask(Conflict.Kind.DELETED_HERE, it).text.substringBefore(" before") })
        assertEquals(listOf("Dentist was deleted elsewhere", "Dentist was deleted by Anna", "Dentist was deleted on Pixel 9"), listOf(null, anna, mine).map { ask(Conflict.Kind.DELETED_THERE, it).title })
        assertEquals(listOf("phone", "DE2117", "Pixel 9 Pro"), listOf("phone", "DE2117-0a4a", "Pixel-9-Pro-00ff").map(::deviceWords))
    }

    @Test
    fun `small words`() {
        assertEquals(listOf("When something changes, and every hour", "Once a day", "When something changes here", "Only when you tap the ring"),
            listOf(timingWords(true, 60), timingWords(false, 1440), timingWords(true, 0), timingWords(false, 0)))
        assertEquals(listOf("AM", "A", "JS", ""), listOf("Alex Morgan", "anna", "jean-luc.smith", "").map(::lettersOf))
        assertEquals("What happened:\nIt stopped\n\nAbout the app:\n1.0", reportOf(" It stopped ", " ", "", "1.0"))
        assertEquals("What happened:\nIt stopped", reportOf("It stopped", "", "", null))
        assertEquals(listOf("Just now", "2 min ago", "3 h ago", "2 d ago"), listOf(0L, 2, 180, 3000).map { briefly(now.minusSeconds(it * 60), now) })
    }
}
