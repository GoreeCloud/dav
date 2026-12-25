// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect.engine

import android.accounts.Account
import android.content.ContentValues
import android.provider.CalendarContract.Calendars
import android.provider.CalendarContract.Events
import android.provider.ContactsContract.Groups
import android.provider.ContactsContract.RawContacts
import androidx.core.content.contentValuesOf
import at.bitfire.dav4jvm.ktor.DavAddressBook
import at.bitfire.dav4jvm.ktor.DavCalendar
import at.bitfire.davdroid.resource.local.LocalAddress
import at.bitfire.davdroid.resource.local.LocalAddressBook
import at.bitfire.davdroid.resource.local.LocalCalendar
import at.bitfire.davdroid.resource.local.LocalCollection
import at.bitfire.davdroid.resource.local.LocalContact
import at.bitfire.davdroid.resource.local.LocalEvent
import at.bitfire.davdroid.resource.local.LocalGroup
import at.bitfire.davdroid.resource.local.LocalResource
import at.bitfire.davdroid.resource.remote.WebDavCollection.Capabilities
import at.bitfire.davdroid.resource.remote.WebDavCollection.MultiGetItem
import at.bitfire.davdroid.sync.groups.VCard4Strategy
import at.bitfire.davdroid.util.DavUtils
import at.bitfire.synctools.exception.InvalidResourceException
import at.bitfire.synctools.icalendar.CalendarUidSplitter
import at.bitfire.synctools.icalendar.ICalendarGenerator
import at.bitfire.synctools.icalendar.ICalendarParser
import at.bitfire.synctools.mapping.calendar.AndroidEventBuilder
import at.bitfire.synctools.mapping.calendar.AndroidEventHandler
import at.bitfire.synctools.mapping.calendar.DefaultProdIdGenerator
import at.bitfire.synctools.mapping.calendar.SequenceUpdater
import at.bitfire.synctools.mapping.contacts.ContactReader
import at.bitfire.synctools.mapping.contacts.ContactWriter
import at.bitfire.synctools.storage.LocalStorageClient
import at.bitfire.synctools.storage.calendar.AndroidCalendarProvider
import at.bitfire.synctools.storage.calendar.EventsContract
import at.bitfire.synctools.storage.contacts.AddressContract.GroupColumns
import at.bitfire.synctools.storage.contacts.AddressContract.RawContactColumns
import at.bitfire.synctools.vcard.VCardParser
import ezvcard.VCardVersion
import io.ktor.http.content.TextContent
import net.fortuna.ical4j.model.Component
import net.fortuna.ical4j.model.component.VEvent
import java.io.FileNotFoundException
import java.io.StringReader
import java.io.StringWriter
import java.util.Optional

/** What a sync needs to know about one kind of item, such as events. */
interface Items<T : LocalResource> {
    val local: LocalCollection<T>

    suspend fun prepare() {}

    /** The order in which changes are sent. */
    fun inOrder(changed: List<T>): List<T> = changed

    suspend fun outgoing(item: T, abilities: Capabilities): Outgoing

    /** Whether the person changed the item again after [out] was read. */
    suspend fun changedSince(item: T, out: Outgoing): Boolean

    /** Whether the item has a change that the server does not have yet. */
    suspend fun changedHere(item: T): Boolean

    /**
     * Notes what the server now has. The item only counts as sent when it is still what [out] says.
     * Otherwise the newer change would never reach the server.
     */
    suspend fun sent(item: T, out: Outgoing, fileName: String, eTag: String?, scheduleTag: String?)

    /**
     * Writes the server's version over [item], or as a new one.
     *
     * @return false when it is of a kind that this app does not sync
     * @throws UnreadableItem when it cannot be read
     */
    suspend fun save(fileName: String, theirs: MultiGetItem, item: T?): Boolean

    /** How many items the server did not list, when it listed everything. */
    suspend fun notListed(): Int

    suspend fun finish() {}
}

private const val PRODUCT = "-//GoreeCloud//DAV Connect//EN"

/** The calendar on this phone for one on the server. Made when it is not there yet, else brought up to date. */
fun calendarFor(account: Account, client: LocalStorageClient, there: RemoteCollection): LocalCalendar {
    val calendars = AndroidCalendarProvider(account, client)
    val values = contentValuesOf(
        Calendars.CALENDAR_DISPLAY_NAME to (there.name ?: DavUtils.extractCollectionName(there.address)),
        Calendars.CALENDAR_ACCESS_LEVEL to if (there.mayWrite) Calendars.CAL_ACCESS_OWNER else Calendars.CAL_ACCESS_READ,
        Calendars.CAN_ORGANIZER_RESPOND to if (there.mayWrite) 1 else 0,
        Calendars.CALENDAR_COLOR to (there.color ?: ORANGE)
    )
    val address = there.address.toString()
    val here = calendars.findFirstCalendar("${AndroidCalendarProvider.COLUMN_CALENDAR_URL}=?", arrayOf(address))
    if (here != null) {
        here.update(values)
        return LocalCalendar(calendars.getCalendar(here.id)!!)
    }
    values.putAll(contentValuesOf(
        AndroidCalendarProvider.COLUMN_CALENDAR_URL to address,
        Calendars.ACCOUNT_NAME to account.name,
        Calendars.ACCOUNT_TYPE to account.type,
        Calendars.OWNER_ACCOUNT to account.name,
        Calendars.NAME to address,
        Calendars.VISIBLE to 1,
        Calendars.SYNC_EVENTS to 1
    ))
    return LocalCalendar(calendars.createAndGetCalendar(values))
}

private const val ORANGE = 0xFFF28C28.toInt()

class EventItems(override val local: LocalCalendar) : Items<LocalEvent> {
    private val calendar = local.androidCalendar
    private val recurring = local.recurringCalendar

    override suspend fun prepare() {
        // A change to one occurrence is a change to the whole event.
        recurring.processDeletedExceptions()
        recurring.processDirtyExceptions()
        calendar.deleteDirtyEventsWithoutInstances()
    }

    override suspend fun outgoing(item: LocalEvent, abilities: Capabilities): Outgoing {
        val event = item.androidEvent
        val sequence = SequenceUpdater().increaseSequence(event.main)
        val mapped = AndroidEventHandler(calendar.account.name, DefaultProdIdGenerator(PRODUCT)).mapToVEvents(event)
        if (mapped.generatedUid)
            item.updateUid(mapped.uid)
        val text = StringWriter().also { ICalendarGenerator().write(mapped.associatedEvents, it) }.toString()
        return Outgoing(DavUtils.fileNameFromUid(mapped.uid, "ics"), TextContent(text, DavCalendar.MIME_ICALENDAR_UTF8), sequence)
    }

    override suspend fun changedSince(item: LocalEvent, out: Outgoing): Boolean {
        val now = recurring.getById(item.id)?.let { LocalEvent(recurring, it) } ?: return true
        return !sameContent(outgoing(now, Capabilities()).text, out.text)
    }

    override suspend fun changedHere(item: LocalEvent): Boolean {
        val id = item.id.toString()
        return calendar.countEvents(
            "(${Events._ID}=? OR ${Events.ORIGINAL_ID}=?) AND (${Events.DIRTY}=1 OR ${Events.DELETED}=1)", arrayOf(id, id)
        ) > 0
    }

    override suspend fun sent(item: LocalEvent, out: Outgoing, fileName: String, eTag: String?, scheduleTag: String?) {
        val changed = changedSince(item, out)
        out.sequence?.let { item.updateSequence(it) }
        if (changed)
            calendar.updateEventRow(item.id, contentValuesOf(
                Events._SYNC_ID to fileName,
                EventsContract.COLUMN_ETAG to eTag,
                EventsContract.COLUMN_SCHEDULE_TAG to scheduleTag
            ))
        else
            item.clearDirty(Optional.of(fileName), eTag, scheduleTag)
    }

    override suspend fun save(fileName: String, theirs: MultiGetItem, item: LocalEvent?): Boolean {
        val event = try {
            val found = CalendarUidSplitter<VEvent>().associateByUid(ICalendarParser().parse(StringReader(theirs.content)), Component.VEVENT)
            AndroidEventBuilder(calendar, fileName, theirs.eTag, theirs.scheduleTag, LocalResource.FLAG_REMOTELY_PRESENT)
                .build(found.values.singleOrNull() ?: return false)
        } catch (e: InvalidResourceException) {
            throw UnreadableItem(e)
        }
        if (item != null)
            item.update(event)
        else
            local.add(event)
        return true
    }

    override suspend fun notListed() = calendar.countEvents(
        "ifnull(${Events.DIRTY},0)=0 AND ${Events.ORIGINAL_ID} IS NULL AND ${EventsContract.COLUMN_FLAGS}=0", null)
}

class ContactItems(override val local: LocalAddressBook) : Items<LocalAddress> {
    private val book = local.ab
    private val groups = VCard4Strategy(local)

    override suspend fun prepare() = groups.beforeUploadDirty()

    /** A group names its members by their UID, and a new contact only gets one when it is sent. */
    override fun inOrder(changed: List<LocalAddress>) = changed.sortedBy { it is LocalGroup }

    override suspend fun outgoing(item: LocalAddress, abilities: Capabilities): Outgoing {
        val contact = when (item) {
            is LocalContact -> item.androidContact.getContact()
            is LocalGroup -> item.androidGroup.getContact()
            else -> error("unknown kind of contact")
        }
        val (uid, made) = DavUtils.generateUidIfNecessary(contact.uid)
        if (made) {
            contact.uid = uid
            item.updateUid(uid)
        }
        val (version, type) =
            if (abilities.supportsVCard4) VCardVersion.V4_0 to DavAddressBook.MIME_VCARD4
            else VCardVersion.V3_0 to DavAddressBook.MIME_VCARD3_UTF8
        val text = StringWriter().also { ContactWriter(contact, version, PRODUCT).writeVCard(it) }.toString()
        return Outgoing(DavUtils.fileNameFromUid(uid, "vcf"), TextContent(text, type))
    }

    override suspend fun changedSince(item: LocalAddress, out: Outgoing): Boolean {
        val now = try {
            val id = item.id!!
            if (item is LocalGroup) local.findGroupById(id) else local.findContactById(id)
        } catch (_: FileNotFoundException) {
            return true
        }
        val abilities = Capabilities(supportsVCard4 = out.content.contentType == DavAddressBook.MIME_VCARD4)
        return !sameContent(outgoing(now, abilities).text, out.text)
    }

    override suspend fun changedHere(item: LocalAddress): Boolean {
        val id = arrayOf(item.id.toString())
        return if (item is LocalGroup)
            book.countGroups("${Groups._ID}=? AND (${Groups.DIRTY}=1 OR ${Groups.DELETED}=1)", id) > 0
        else
            book.countRawContacts("${RawContacts._ID}=? AND (${RawContacts.DIRTY}=1 OR ${RawContacts.DELETED}=1)", id) > 0
    }

    override suspend fun sent(item: LocalAddress, out: Outgoing, fileName: String, eTag: String?, scheduleTag: String?) {
        if (!changedSince(item, out))
            return item.clearDirty(Optional.of(fileName), eTag, null)
        val values = ContentValues()
        if (item is LocalGroup) {
            values.put(GroupColumns.FILENAME, fileName)
            values.put(GroupColumns.ETAG, eTag)
            item.androidGroup.update(values)
        } else if (item is LocalContact) {
            values.put(RawContactColumns.FILENAME, fileName)
            values.put(RawContactColumns.ETAG, eTag)
            item.androidContact.update(values)
        }
    }

    override suspend fun save(fileName: String, theirs: MultiGetItem, item: LocalAddress?): Boolean {
        val card = VCardParser().parse(StringReader(theirs.content)) ?: throw UnreadableItem()
        // A picture that is only a link stays a link. Getting it would tell a stranger's server about this phone.
        val contact = ContactReader.fromVCard(card)
        val flag = LocalResource.FLAG_REMOTELY_PRESENT
        if (item != null && item is LocalGroup == contact.group)
            item.update(contact, fileName, theirs.eTag, null, flag)
        else {
            item?.deleteLocal()     // a person became a group, or the other way round
            if (contact.group)
                local.addGroup(contact, fileName, theirs.eTag, flag)
            else
                local.addContact(contact, fileName, theirs.eTag, flag)
        }
        return true
    }

    override suspend fun notListed() =
        book.countRawContacts("${RawContacts.DIRTY}=0 AND ${RawContactColumns.FLAGS}=0", null) +
                book.countGroups("${Groups.DIRTY}=0 AND ${GroupColumns.FLAGS}=0", null)

    override suspend fun finish() = groups.postProcess()
}
