// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect.engine

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class TextTest {
    private fun event(vararg lines: String) = (listOf("BEGIN:VEVENT") + lines + "END:VEVENT").joinToString("\r\n", postfix = "\r\n")

    @Test
    fun `a server may write a text in its own way`() {
        assertTrue(sameContent(
            event("SUMMARY:A long title that", "DTSTART;TZID=\"America/Chicago\";X-A=1:20270115T100000", "DTSTAMP:20261215T000000Z"),
            event("DTSTART;X-A=1;tzid=America/Chicago:20270115T100000", "SUMMARY:A long tit", " le that", "DTSTAMP:20261216T000000Z")
        ))
        assertTrue(sameContent(
            event("RRULE:FREQ=WEEKLY;COUNT=4", "DESCRIPTION:One\\, two; three\\nfour") + "BEGIN:VTIMEZONE\nTZID:America/Chicago\nEND:VTIMEZONE",
            event("RRULE:COUNT=4;FREQ=WEEKLY", "DESCRIPTION:One, two\\; three\\nfour")
        ))
        assertTrue(sameContent("TEL;TYPE=home,cell:1", "TEL;type=CELL;type=HOME:1"))
        assertFalse(sameContent("TEL;TYPE=home,cell:1", "TEL;TYPE=home:1"))
        assertTrue(sameContent("BEGIN:VCARD\nREV:1\nFN:Émilie\nEND:VCARD\n", "BEGIN:VCARD\r\nFN:Émilie\r\nREV:2\r\nEND:VCARD"))
    }

    @Test
    fun `every real difference counts`() {
        val one = event("SUMMARY:Dentist", "DTSTART;TZID=America/Chicago:20270115T100000")
        for (other in listOf(
            event("SUMMARY:dentist", "DTSTART;TZID=America/Chicago:20270115T100000"),
            event("SUMMARY:Dentist", "DTSTART;TZID=America/Denver:20270115T100000"),
            event("SUMMARY:Dentist", "DTSTART;TZID=America/Chicago:20270115T100000", "LOCATION:Main Street 4"),
            event("SUMMARY:Dentist"),
            event("SUMMARY:Dentist", "SUMMARY:Dentist", "DTSTART;TZID=America/Chicago:20270115T100000"),
        ))
            assertFalse(other, sameContent(one, other))
        // The same lines, but in the other alarm.
        fun alarms(first: String, second: String) = event(
            "BEGIN:VALARM", "TRIGGER:-PT5M", first, "END:VALARM", "BEGIN:VALARM", "TRIGGER:-PT9M", second, "END:VALARM")
        assertFalse(sameContent(alarms("ACTION:AUDIO", "ACTION:DISPLAY"), alarms("ACTION:DISPLAY", "ACTION:AUDIO")))
    }

    @Test
    fun `a new number replaces every old one and nothing else`() {
        val text = event("UID:old", "DESCRIPTION:UID:old stays", "ATTACH;UID=x:y") + event("uid;X-A=1:ol", " d", "RECURRENCE-ID:20270122T100000Z")
        assertEquals(
            event("UID:new", "DESCRIPTION:UID:old stays", "ATTACH;UID=x:y") + event("UID:new", "RECURRENCE-ID:20270122T100000Z"),
            withNewUid(text, "new")
        )
    }

    @Test
    fun `long lines are folded without breaking a letter`() {
        val text = event("UID:a", "SUMMARY:" + "é😀".repeat(60))
        val new = withNewUid(text, "a")
        assertTrue(new.split("\r\n").all { it.toByteArray().size <= 75 })
        assertTrue(sameContent(text, new))
        assertFalse('\uFFFD' in String(new.toByteArray()))
    }
}
