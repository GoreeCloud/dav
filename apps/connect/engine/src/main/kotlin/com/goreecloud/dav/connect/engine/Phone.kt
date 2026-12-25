// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect.engine

import android.Manifest
import android.accounts.Account
import android.accounts.AccountManager
import android.content.ContentResolver
import android.content.Context
import android.content.pm.PackageManager
import android.os.Bundle
import android.provider.CalendarContract
import android.provider.ContactsContract
import androidx.core.content.contentValuesOf
import at.bitfire.davdroid.resource.local.LocalAddressBook
import at.bitfire.davdroid.util.DavUtils
import at.bitfire.synctools.storage.LocalStorageClient
import at.bitfire.synctools.storage.LocalStorageException
import at.bitfire.synctools.storage.calendar.AndroidCalendarProvider
import at.bitfire.synctools.vcard.GroupMethod

/** The calendars and contacts of this phone. */
interface Phone {
    /** Whether Android lets this app read and write them. */
    fun allowed(kind: RemoteCollection.Kind): Boolean

    /** Makes the account that holds everything. Android shows it in its settings. */
    fun join(user: String)

    fun joined(): Boolean

    /** Removes the accounts, and with them everything in them. */
    fun leave()

    /** Opens the one that belongs to [there]. Makes it when it is not here yet. */
    suspend fun <R> with(there: RemoteCollection, block: suspend (Items<*>) -> R): R

    /** How many events or contacts are here. */
    fun count(there: RemoteCollection): Int

    /** How many changes the server does not have yet. */
    fun unsent(there: RemoteCollection): Int

    /** From now on the person can only read it. */
    suspend fun freeze(there: RemoteCollection)

    fun remove(there: RemoteCollection)
}

/**
 * Android keeps calendars and contacts per account. All calendars are in one account. Every address book
 * needs one of its own, because Android has no other way to tell them apart.
 */
class AndroidPhone(private val context: Context) : Phone {
    private val accounts = AccountManager.get(context)
    private val mainType = context.getString(R.string.connect_account_type)
    private val bookType = context.getString(R.string.connect_book_type)

    private fun main() = accounts.getAccountsByType(mainType).firstOrNull()

    override fun allowed(kind: RemoteCollection.Kind) = when (kind) {
        RemoteCollection.Kind.EVENTS -> listOf(Manifest.permission.READ_CALENDAR, Manifest.permission.WRITE_CALENDAR)
        RemoteCollection.Kind.CONTACTS -> listOf(Manifest.permission.READ_CONTACTS, Manifest.permission.WRITE_CONTACTS)
    }.all { context.checkSelfPermission(it) == PackageManager.PERMISSION_GRANTED }

    override fun join(user: String) {
        if (main() == null)
            make(Account(user, mainType), CalendarContract.AUTHORITY)
    }

    override fun joined() = main() != null

    override fun leave() {
        for (account in accounts.getAccountsByType(bookType) + accounts.getAccountsByType(mainType))
            accounts.removeAccountExplicitly(account)
    }

    private fun make(account: Account, authority: String, data: Bundle? = null) {
        if (!accounts.addAccountExplicitly(account, null, data))
            throw LocalStorageException("Android did not make the account")
        // Then Android tells this app when the person changes something.
        ContentResolver.setIsSyncable(account, authority, 1)
        ContentResolver.setSyncAutomatically(account, authority, true)
    }

    private inline fun <R> client(authority: String, block: (LocalStorageClient) -> R): R =
        LocalStorageClient(context.contentResolver.acquireContentProviderClient(authority) ?: throw LocalStorageException("$authority is not there"))
            .use(block)

    override suspend fun <R> with(there: RemoteCollection, block: suspend (Items<*>) -> R): R = when (there.kind) {
        RemoteCollection.Kind.EVENTS -> client(CalendarContract.AUTHORITY) {
            block(EventItems(calendarFor(main() ?: throw LocalStorageException("no account"), it, there)))
        }
        RemoteCollection.Kind.CONTACTS -> client(ContactsContract.AUTHORITY) {
            val book = book(it, account(there) ?: makeBook(it, there))
            if (book.readOnly == there.mayWrite)
                book.readOnly = !there.mayWrite
            block(ContactItems(book)).also {
                if (!there.mayWrite)
                    book.readOnly = true        // also for the contacts that just came
            }
        }
    }

    private fun account(there: RemoteCollection) =
        accounts.getAccountsByType(bookType).firstOrNull { accounts.getUserData(it, ADDRESS) == there.address.toString() }

    private fun book(client: LocalStorageClient, account: Account) = LocalAddressBook(context, account, client, GroupMethod.GROUP_VCARDS)

    private fun makeBook(client: LocalStorageClient, there: RemoteCollection): Account {
        val name = there.name ?: DavUtils.extractCollectionName(there.address)
        val taken = accounts.getAccountsByType(bookType).map { it.name }
        val free = generateSequence(1) { it + 1 }.map { if (it == 1) name else "$name $it" }.first { it !in taken }
        val account = Account(free, bookType)
        make(account, ContactsContract.AUTHORITY, Bundle().apply { putString(ADDRESS, there.address.toString()) })
        // Without this, contacts that are in no group stay hidden.
        book(client, account).settings = contentValuesOf(
            ContactsContract.Settings.SHOULD_SYNC to 1, ContactsContract.Settings.UNGROUPED_VISIBLE to 1)
        return account
    }

    override fun count(there: RemoteCollection): Int = when (there.kind) {
        RemoteCollection.Kind.EVENTS -> client(CalendarContract.AUTHORITY) { client ->
            calendar(client, there)?.countEvents("${CalendarContract.Events.ORIGINAL_ID} IS NULL AND ${CalendarContract.Events.DELETED}=0", null) ?: 0
        }
        RemoteCollection.Kind.CONTACTS -> client(ContactsContract.AUTHORITY) { client ->
            account(there)?.let { book(client, it) }?.ab?.countRawContacts("${ContactsContract.RawContacts.DELETED}=0", null) ?: 0
        }
    }

    override fun unsent(there: RemoteCollection): Int = when (there.kind) {
        RemoteCollection.Kind.EVENTS -> client(CalendarContract.AUTHORITY) { client ->
            calendar(client, there)?.countEvents("${CalendarContract.Events.DIRTY}=1 OR ${CalendarContract.Events.DELETED}=1", null) ?: 0
        }
        RemoteCollection.Kind.CONTACTS -> client(ContactsContract.AUTHORITY) { client ->
            account(there)?.let { book(client, it) }?.run { countModified() + countDeleted() } ?: 0
        }
    }

    private fun calendar(client: LocalStorageClient, there: RemoteCollection) = main()?.let {
        AndroidCalendarProvider(it, client).findFirstCalendar("${AndroidCalendarProvider.COLUMN_CALENDAR_URL}=?", arrayOf(there.address.toString()))
    }

    override suspend fun freeze(there: RemoteCollection) {
        val here = when (there.kind) {
            RemoteCollection.Kind.EVENTS -> client(CalendarContract.AUTHORITY) { calendar(it, there) != null }
            RemoteCollection.Kind.CONTACTS -> account(there) != null
        }
        if (here)
            with(there.copy(mayWrite = false)) { }
    }

    override fun remove(there: RemoteCollection) {
        when (there.kind) {
            RemoteCollection.Kind.EVENTS -> client(CalendarContract.AUTHORITY) { calendar(it, there)?.delete() }
            RemoteCollection.Kind.CONTACTS -> account(there)?.let { accounts.removeAccountExplicitly(it) }
        }
    }

    private companion object {
        const val ADDRESS = "address"
    }
}
