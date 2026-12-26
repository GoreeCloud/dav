// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect.engine

import at.bitfire.dav4jvm.Error
import at.bitfire.dav4jvm.ktor.exception.HttpException
import at.bitfire.dav4jvm.property.webdav.WebDAV
import at.bitfire.davdroid.resource.local.LocalResource
import at.bitfire.davdroid.resource.local.SyncState
import at.bitfire.davdroid.resource.remote.CollectionSyncItem
import at.bitfire.davdroid.resource.remote.WebDavCollection
import at.bitfire.davdroid.resource.remote.WebDavCollection.MultiGetItem
import at.bitfire.davdroid.sync.unwrapContext
import at.bitfire.davdroid.util.DavUtils.extractFileName
import io.ktor.http.URLBuilder
import io.ktor.http.Url
import io.ktor.http.appendPathSegments
import io.ktor.http.content.TextContent
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.firstOrNull
import kotlinx.coroutines.flow.toList
import kotlinx.coroutines.withContext

/**
 * Brings one calendar or address book of this phone and the server to the same state.
 *
 * First it sends what changed here, then it gets what changed there. A change is only sent for
 * the version it was made from. When the server has another one by then, the server's version
 * goes into the calendar, and both are kept in [conflicts] until the person decides. So nothing
 * that a person wrote is dropped in silence.
 *
 * Run only one sync of a collection at a time.
 */
class CollectionSync<T : LocalResource>(
    private val address: Url,
    private val remote: WebDavCollection,
    private val items: Items<T>,
    private val conflicts: Conflicts,
    private val who: suspend (file: String) -> Someone? = { null },
    private val progress: (done: Int, of: Int) -> Unit = { _, _ -> }
) {
    private val local = items.local
    private lateinit var report: SyncReport
    private lateinit var abilities: WebDavCollection.Capabilities

    /** Items that this run sent. The server lists them as changed, but they are not news. */
    private val sentNow = mutableSetOf<String>()

    /** Never throws because of the server, the network or an item: [SyncReport.stopped] says why it ended early. */
    suspend fun run(): SyncReport = withContext(Dispatchers.IO) {
        report = SyncReport()
        sentNow.clear()
        try {
            items.prepare()
            val (state, abilities) = remote.queryCapabilities()
            this@CollectionSync.abilities = abilities
            check(abilities.canCollectionSync) { "This server cannot tell what changed" }
            if (local.readOnly)
                undoLocalChanges()
            else {
                sendDeletions()
                sendChanges()
            }
            getChanges(state)
            items.finish()
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            report.stopped = Stopped.because(e.unwrapContext().cause)
        }
        report
    }

    // What changed here

    private suspend fun sendDeletions() {
        for (item in local.findDeleted().toList()) {
            val name = item.fileName
            if (name == null) {     // the server never knew it
                item.deleteLocal()
                continue
            }
            try {
                if (!item.hasVersion())
                    noticeDeletedHere(item, name)
                else {
                    remote.deleteMember(name, item.eTag.takeIf { item.scheduleTag == null }, item.scheduleTag)
                    item.deleteLocal()
                    report.sent.deleted++
                }
            } catch (e: HttpException) {
                when (e.statusCode) {
                    in GONE -> item.deleteLocal()
                    412 -> noticeDeletedHere(item, name)
                    in REFUSED -> report.problems += Problem(name, e.statusCode)
                    else -> throw e
                }
            }
        }
    }

    /** Deleted here, but changed there after we last saw it: it comes back, and the person decides. */
    private suspend fun noticeDeletedHere(item: T, name: String) {
        val theirs = remote.get(name, abilities)
        if (theirs != null) {
            notice(Conflict.Kind.DELETED_HERE, name, mine = null, theirs)
            item.resetDeleted()
            save(theirs, item)
        } else
            item.deleteLocal()
    }

    private suspend fun sendChanges() {
        for (item in items.inOrder(local.findDirty().toList())) {
            val out = items.outgoing(item, abilities)
            val name = item.fileName ?: out.fileName
            try {
                val result = when {
                    item.fileName == null -> remote.createMember(name, out.content)
                    // Without a known version we would overwrite blindly.
                    !item.hasVersion() -> null
                    else -> remote.updateMember(name, out.content, item.eTag.takeIf { item.scheduleTag == null }, item.scheduleTag)
                }
                if (result == null)
                    noticeChangedTwice(item, name, out)
                else
                    arrived(item, name, out, result.eTag, result.scheduleTag)
            } catch (e: HttpException) {
                when {
                    e.statusCode == 412 -> noticeChangedTwice(item, name, out)     // also when it is no longer there
                    // It stays marked as changed, so that every sync tries again.
                    e.statusCode in REFUSED -> report.problems += Problem(name, e.statusCode)
                    else -> throw e
                }
            }
        }
    }

    private suspend fun arrived(item: T, name: String, out: Outgoing, eTag: String?, scheduleTag: String?) {
        val new = item.fileName == null
        items.sent(item, out, name, eTag, scheduleTag)
        if (new) report.sent.added++ else report.sent.changed++
        sentNow += name
    }

    private suspend fun noticeChangedTwice(item: T, name: String, out: Outgoing) {
        val theirs = remote.get(name, abilities)
        when {
            // Our own upload arrived earlier, but its answer got lost.
            theirs != null && sameContent(out.text, theirs.content) -> arrived(item, name, out, theirs.eTag, theirs.scheduleTag)
            // The person is still writing. The next sync looks again.
            items.changedSince(item, out) -> Unit
            theirs != null -> {
                notice(Conflict.Kind.CHANGED_TWICE, name, out.text, theirs)
                save(theirs, item)
            }
            else -> {
                notice(Conflict.Kind.DELETED_THERE, name, out.text, null)
                item.deleteLocal()
            }
        }
    }

    /** This person may only read here. What they wrote is kept for them, but not in the calendar. */
    private suspend fun undoLocalChanges() {
        for (item in local.findDeleted().toList()) {
            item.resetDeleted()
            undo(item)
        }
        for (item in local.findDirty().toList()) {
            val out = items.outgoing(item, abilities)
            notice(Conflict.Kind.NOT_ALLOWED, item.fileName ?: out.fileName, out.text, null)
            undo(item)
        }
    }

    private suspend fun undo(item: T) {
        val theirs = item.fileName?.let { remote.get(it, abilities) }
        if (theirs != null)
            save(theirs, item)
        else
            item.deleteLocal()
    }

    private suspend fun notice(kind: Conflict.Kind, name: String, mine: String?, theirs: MultiGetItem?) {
        // First kept, only then replaced in the calendar.
        conflicts.notice(Conflict(address.toString(), name, kind, mine, theirs?.content, theirs?.eTag,
            who = if (kind == Conflict.Kind.NOT_ALLOWED) null else who(name)))
        report.conflicts++
    }

    // What changed there

    private suspend fun getChanges(now: SyncState?) {
        var known = local.lastSyncState?.takeIf { it.type == SyncState.Type.SYNC_TOKEN }
        // [now] is from before anything was sent. A group only learns its new version from the list.
        if (sentNow.isEmpty() && known != null && known.initialSync != true && known.value == now?.value)
            return
        var complete = known == null || known.initialSync == true
        if (known == null)
            local.markNotDirty(0)

        while (true) {
            val page = try {
                remote.listChanges(known).toList()
            } catch (e: HttpException) {
                if (known == null || !e.errors.contains(Error(WebDAV.ValidSyncToken)))
                    throw e
                // The server no longer knows what we saw last, so compare everything.
                known = null
                complete = true
                local.markNotDirty(0)
                continue
            }
            receive(page)
            val state = page.firstNotNullOfOrNull { (it as? CollectionSyncItem.SyncToken)?.token?.token }
            val more = CollectionSyncItem.FurtherChanges in page
            check(state != null && !(more && state == known?.value)) { "The server's list of changes does not end" }
            known = SyncState(SyncState.Type.SYNC_TOKEN, state, complete && more)
            if (!more && complete) {
                report.received.deleted += items.notListed()
                local.removeNotDirtyMarked(0)
            }
            local.lastSyncState = known
            if (!more)
                return
        }
    }

    private suspend fun receive(page: List<CollectionSyncItem>) {
        val wanted = mutableListOf<Url>()
        for (change in page)
            when (change) {
                is CollectionSyncItem.RemovedMember -> {
                    val item = local.findByName(extractFileName(change.href))
                    // Changed here in the meantime: the next sync notices it.
                    if (item != null && !items.changedHere(item)) {
                        item.deleteLocal()
                        report.received.deleted++
                    }
                }
                is CollectionSyncItem.ChangedMember -> {
                    val (href, eTag) = change.memberState
                    val item = local.findByName(change.memberState.fileName)
                    item?.updateFlags(LocalResource.FLAG_REMOTELY_PRESENT)
                    if (item == null || eTag == null || item.eTag != eTag)
                        wanted += href
                }
                else -> Unit
            }
        var done = 0
        for (some in wanted.chunked(AT_ONCE)) {
            progress(done, wanted.size)
            for (theirs in remote.multiget(some, abilities).toList()) {
                val name = extractFileName(theirs.url)
                val item = local.findByName(name)
                if (item != null && items.changedHere(item))
                    continue
                if (save(theirs, item) && name !in sentNow)
                    if (item == null) report.received.added++ else report.received.changed++
            }
            done += some.size
        }
    }

    /** @return whether it is now on this phone */
    private suspend fun save(theirs: MultiGetItem, item: T?): Boolean {
        val name = extractFileName(theirs.url)
        return try {
            items.save(name, theirs, item)
        } catch (_: UnreadableItem) {
            report.problems += Problem(name, null)
            false
        }
    }

    private fun LocalResource.hasVersion() = eTag != null || scheduleTag != null

    private companion object {
        const val AT_ONCE = 20

        /** Answers that are about this one item. Everything else ends the sync. */
        val REFUSED = setOf(400, 403, 405, 409, 413, 415, 422, 507)
    }
}

internal val GONE = setOf(404, 410)

/** The server's current version of one item, or null when there is none. */
internal suspend fun WebDavCollection.get(name: String, abilities: WebDavCollection.Capabilities): MultiGetItem? =
    multiget(listOf(URLBuilder(davCollection.location).appendPathSegments(name, encodeSlash = true).build()), abilities).firstOrNull()

/** An item as it goes to the server. */
class Outgoing(val fileName: String, val content: TextContent, val sequence: Int? = null) {
    val text get() = content.text
}

class UnreadableItem(cause: Throwable? = null) : Exception(cause)

data class Counts(var added: Int = 0, var changed: Int = 0, var deleted: Int = 0)

/** One item that did not get through. [answer] is the server's, or null when this phone cannot read it. */
data class Problem(val fileName: String, val answer: Int?)

data class SyncReport(
    val sent: Counts = Counts(),
    val received: Counts = Counts(),
    val problems: MutableList<Problem> = mutableListOf(),
    var conflicts: Int = 0,
    var stopped: Stopped? = null
)
