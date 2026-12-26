// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect.engine

import android.content.Context
import android.os.Build
import io.ktor.client.HttpClient
import io.ktor.http.Url
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import java.io.IOException
import java.net.URI
import java.util.logging.Level
import java.util.logging.Logger

/** Keeps the login. [Vault] does it on a real phone. */
interface Secrets {
    fun read(name: String): String?
    fun write(name: String, secret: String?)
}

/** How far the sync of one calendar or address book is. [of] is 0 while that is not known. */
data class Progress(val address: Url, val done: Int = 0, val of: Int = 0)

/** Whether something could be taken away. */
enum class Left {
    DONE,

    /** There are changes that the server does not have yet, or conflicts to decide. Nothing was taken away. */
    UNSENT,

    /** The server could not be told. Nothing was taken away. */
    OFFLINE,

    /** Android does not let this app look into the calendar or contacts. Nothing was taken away. */
    PERMISSION
}

/**
 * DAV Connect without its screens: who is signed in, what is chosen, and syncing it.
 *
 * Everything that changes something runs one after another, so no two syncs meet.
 */
class Connect(
    private val phone: Phone,
    private val secrets: Secrets,
    private val places: Places,
    private val conflicts: Conflicts,
    private val withdraw: (DeviceLogin) -> Unit,
    private val open: (DeviceLogin) -> HttpClient = { connect(Url(it.server), it.user, it.password) },
    private val find: suspend (HttpClient, Url) -> List<RemoteCollection> = ::discover
) {
    init {
        // The reused parts write addresses, and with them names, to the phone's log. Nobody needs that here.
        Logger.getLogger("").level = Level.OFF
    }

    val login: DeviceLogin? get() = secrets.read(LOGIN)?.let(DeviceLogin::of)

    fun places(): List<Place> = places.all()
    fun history(): List<Run> = places.history()
    suspend fun conflicts(): List<Conflict> = conflicts.open()

    /** How many events or contacts are on this phone, for everything that is switched on. */
    fun counts(): Map<Url, Int> = places.all().filter { it.chosen && phone.allowed(it.there.kind) }.associate { it.there.address to phone.count(it.there) }

    fun allowed(kind: RemoteCollection.Kind) = phone.allowed(kind)

    /**
     * Starts with a new login, or goes on with a new password for the same person.
     *
     * @throws IllegalStateException when someone else is signed in. They have to sign out first
     */
    suspend fun signedIn(new: DeviceLogin) = alone {
        val old = login
        if (old != null && (old.server != new.server || old.user != new.user)) {
            quietly { withdraw(new) }
            error("someone else is signed in")
        }
        secrets.write(LOGIN, new.toJson())
        phone.join(new.user)
        if (old != null && old.password != new.password)
            quietly { withdraw(old) }
    }

    /** Asks the server what there is, without syncing it. */
    suspend fun look(): Stopped? = alone { login?.let { me -> open(me).use { look(it, me) } } }

    /** The next sync brings it to this phone. */
    suspend fun turnOn(address: Url) = alone { places.choose(address, true) }

    /**
     * Takes a calendar or address book off this phone. The server keeps it. First it sends what is not there yet.
     *
     * @param evenUnsent    the person knows that unsent changes are lost
     */
    suspend fun turnOff(address: Url, evenUnsent: Boolean = false): Left = alone {
        val place = places.all().single { it.there.address == address }
        if (place.chosen) {
            if (!phone.allowed(place.there.kind))
                return@alone Left.PERMISSION
            if (!evenUnsent && !allSent(listOf(place)))
                return@alone Left.UNSENT
            phone.remove(place.there)
        }
        places.choose(address, false)
        Left.DONE
    }

    /**
     * Withdraws the password of this phone and takes everything off it. The server keeps everything.
     *
     * @param evenUnsent    the person knows that unsent changes are lost, and that the password may still work
     *                      when the server cannot be told
     */
    suspend fun signOut(evenUnsent: Boolean = false): Left = alone {
        val me = login ?: return@alone Left.DONE
        if (!evenUnsent) {
            val chosen = places.all().filter { it.chosen }
            if (chosen.any { !phone.allowed(it.there.kind) })
                return@alone Left.PERMISSION
            if (!allSent(chosen) || conflicts.open().isNotEmpty())
                return@alone Left.UNSENT
        }
        try {
            withdraw(me)
        } catch (_: IOException) {
            if (!evenUnsent)
                return@alone Left.OFFLINE
        }
        forget()
        Left.DONE
    }

    /**
     * Syncs everything that is chosen, or [only] one.
     *
     * @return why not everything got through, or null
     */
    suspend fun sync(only: Url? = null): Stopped? = syncAlone(only).also { whenDone?.invoke(it) }

    private suspend fun syncAlone(only: Url?): Stopped? = alone {
        val me = login ?: return@alone null
        if (!phone.joined()) {
            // The person removed the account in Android's own settings, and Android removed everything in it.
            quietly { withdraw(me) }
            forget()
            return@alone null
        }
        open(me).use { http ->
            look(http, me) ?: sync(http, places.all().filter { only == null || it.there.address == only })
        }
    }

    /** Carries out what the person decided. The next sync brings the result to this phone. */
    suspend fun decide(conflict: Conflict, choice: Choice): Outcome = alone {
        val place = places.all().single { it.there.address.toString() == conflict.collection }
        open(checkNotNull(login)).use { http -> conflicts.decide(conflict, choice, place.there.open(http), who(http, place.there)) }
    }

    private fun who(http: HttpClient, there: RemoteCollection): suspend (String) -> Someone? {
        val me = checkNotNull(login)
        return { file -> lastChange(http, Url(me.server), there.address, file, me.name) }
    }

    private suspend fun look(http: HttpClient, me: DeviceLogin): Stopped? = try {
        for (gone in places.found(find(http, Url(me.server))))
            // Maybe a mistake, so nothing is removed. But changes would go nowhere.
            if (phone.allowed(gone.there.kind))
                phone.freeze(gone.there)
        places.reached(true)
        null
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        if (Stopped.because(e).why == Stopped.Why.OFFLINE)
            places.reached(false)
        Stopped.because(e).also { why -> places.all().filter { it.chosen }.forEach { places.note(it.there.address, SyncReport(stopped = why)) } }
    }

    private suspend fun sync(http: HttpClient, some: List<Place>): Stopped? {
        var first: Stopped? = null
        for (place in some.filter { it.chosen && it.shared }) {
            val there = place.there
            now.value = Progress(there.address)
            val report = try {
                if (phone.allowed(there.kind))
                    phone.with(there) { CollectionSync(there.address, there.open(http), it, conflicts, who(http, there)) { done, of -> now.value = Progress(there.address, done, of) }.run() }
                else
                    SyncReport(stopped = Stopped(Stopped.Why.PERMISSION))
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                SyncReport(stopped = Stopped.because(e))
            } finally {
                now.value = null
            }
            places.note(there.address, report)
            first = first ?: report.stopped
            if (report.stopped?.why in CONCERNS_ALL)
                break
        }
        return first
    }

    /** Sends what is not on the server yet, and says whether all of it is there now. */
    private suspend fun allSent(some: List<Place>): Boolean {
        val unsent = some.filter { phone.unsent(it.there) > 0 }
        if (unsent.isEmpty())
            return true
        val me = login ?: return false
        open(me).use { sync(it, unsent) }
        return unsent.all { phone.unsent(it.there) == 0 }
    }

    private suspend fun forget() {
        phone.leave()       // first, because the next sync finishes this when the app is stopped right here
        places.forget()
        conflicts.forget()
        secrets.write(LOGIN, null)
    }

    /** Waits until nothing is running any more, also not a sync that was just stopped. */
    internal suspend fun rest() = alone { }

    private suspend fun <T> alone(block: suspend () -> T): T = one.withLock { withContext(Dispatchers.IO) { block() } }

    private fun quietly(block: () -> Unit) = try { block() } catch (_: IOException) { }

    companion object {
        private const val LOGIN = "login"
        private val CONCERNS_ALL = setOf(Stopped.Why.OFFLINE, Stopped.Why.SIGN_IN)
        private val one = Mutex()

        private val now = MutableStateFlow<Progress?>(null)

        /** What is being synced at this moment. */
        val syncing: StateFlow<Progress?> = now.asStateFlow()

        /** Called at the end of every sync, so that the app can show it. Not on the main thread. */
        @Volatile
        var whenDone: ((Stopped?) -> Unit)? = null

        @Volatile
        internal var here: Connect? = null

        /** The only one of this app. */
        fun of(context: Context): Connect = here ?: synchronized(this) {
            here ?: context.applicationContext.let {
                val signIn = SignIn(URI(it.packageName + ":/signed-in"))
                Connect(AndroidPhone(it), Vault(it), Places(it), StoredConflicts(it), signIn::signOut)
            }.also { here = it }
        }

        fun nameOfThisPhone() = deviceName(Build.MODEL.orEmpty())
    }
}
