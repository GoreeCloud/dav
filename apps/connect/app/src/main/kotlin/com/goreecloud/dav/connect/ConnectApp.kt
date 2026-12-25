// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect

import android.app.Application
import android.content.ActivityNotFoundException
import android.content.Context
import android.net.Uri
import androidx.browser.customtabs.CustomTabsIntent
import com.goreecloud.dav.connect.engine.Background
import com.goreecloud.dav.connect.engine.Choice
import com.goreecloud.dav.connect.engine.Conflict
import com.goreecloud.dav.connect.engine.Connect
import com.goreecloud.dav.connect.engine.DeviceLogin
import com.goreecloud.dav.connect.engine.Left
import com.goreecloud.dav.connect.engine.Outcome
import com.goreecloud.dav.connect.engine.PendingSignIn
import com.goreecloud.dav.connect.engine.RemoteCollection.Kind
import com.goreecloud.dav.connect.engine.SignIn
import com.goreecloud.dav.connect.engine.SignInException
import com.goreecloud.dav.connect.engine.SignInProblem
import com.goreecloud.dav.connect.engine.Stopped
import com.goreecloud.dav.connect.engine.Timing
import com.goreecloud.dav.connect.engine.Vault
import com.goreecloud.dav.connect.engine.serverAddress
import com.goreecloud.dav.connect.widget.Widgets
import com.goreecloud.ui.material3.GoreeAi
import com.goreecloud.ui.material3.GoreeAiProvider
import com.goreecloud.ui.material3.GoreeFrostedGlassChoice
import com.goreecloud.ui.material3.GoreeScreenshots
import io.ktor.http.Url
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.IOException
import java.net.URI

/** What this phone remembers about the first start and the tips. */
class Steps(context: Context) {
    private val kept = context.getSharedPreferences("steps", Context.MODE_PRIVATE)
    var setupDone: Boolean
        get() = kept.getBoolean("setup", false)
        set(yes) = kept.edit().putBoolean("setup", yes).apply()
    var tipsDone: Boolean
        get() = kept.getBoolean("tips", false)
        set(yes) = kept.edit().putBoolean("tips", yes).apply()
    var server: String
        get() = kept.getString("server", null).orEmpty()
        set(address) = kept.edit().putString("server", address).apply()
}

sealed interface SigningIn {
    data object Ready : SigningIn
    data object Working : SigningIn
    data object InBrowser : SigningIn
    data class Failed(val words: String) : SigningIn
}

class ConnectApp : Application() {
    val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    val connect by lazy { Connect.of(this) }
    val steps by lazy { Steps(this) }
    val timing by lazy { Timing(this) }
    val glass by lazy { GoreeFrostedGlassChoice.load(this, startsOn = true) }
    /** Null for a moment after the start. */
    val ai = MutableStateFlow<GoreeAi?>(null)
    val notices by lazy { Notices(this) }
    lateinit var screenshots: GoreeScreenshots
        private set

    private val vault by lazy { Vault(this) }
    private val signIn by lazy { SignIn(URI("$packageName:/signed-in")) }
    private val wishes = Channel<Unit>(Channel.CONFLATED)

    private val state = MutableStateFlow<Shown?>(null)

    /** Null until the first look at what is kept here, for a moment after the start. */
    val shown: StateFlow<Shown?> = state.asStateFlow()

    val signingIn = MutableStateFlow<SigningIn>(SigningIn.Ready)
    private var job: Job? = null

    override fun onCreate() {
        super.onCreate()
        // It shows names of family members, so it starts closed.
        screenshots = GoreeScreenshots.install(this, startsBlocked = true)
        Connect.whenDone = { stopped ->
            refresh()
            scope.launch(Dispatchers.IO) { notices.after(stopped, connect.conflicts().size) }
        }
        scope.launch(Dispatchers.IO) {
            for (wish in wishes) {
                load()
                Widgets.draw(this@ConnectApp)
            }
        }
        scope.launch { Connect.syncing.collect { now -> state.update { it?.copy(progress = now) } } }
        refresh()
        scope.launch { ai.value = GoreeAi.open(this@ConnectApp) }
        scope.launch(Dispatchers.IO) { if (connect.login != null) Background.start(this@ConnectApp) }
    }

    /** Looks again at what is kept here. From any thread. */
    fun refresh() {
        wishes.trySend(Unit)
    }

    /** Not for the main thread. */
    suspend fun load(): Shown {
        val login = connect.login
        val new = Shown(
            login, connect.places(), try { connect.counts() } catch (_: Exception) { emptyMap() }, connect.history(), connect.conflicts(),
            allowed = Kind.entries.filter(connect::allowed).toSet())
        state.update { old -> new.copy(progress = Connect.syncing.value, working = old?.working == true) }
        return state.value!!
    }

    // Signing in

    fun signIn(from: Context, typed: String) = trying {
        val server = serverAddress(typed) ?: return@trying fail("This address cannot be used. It looks like dav.example.com.")
        steps.server = typed.trim()
        val address = withContext(Dispatchers.IO) {
            val (address, pending) = signIn.begin(server, signIn.discover(server))
            vault.write(PENDING, pending.toJson())
            address
        }
        try {
            CustomTabsIntent.Builder().setShareState(CustomTabsIntent.SHARE_STATE_OFF).setShowTitle(true).build().launchUrl(from, Uri.parse(address.toString()))
            signingIn.value = SigningIn.InBrowser
        } catch (_: ActivityNotFoundException) {
            vault.write(PENDING, null)
            fail("This phone has no browser. Use a device password instead.")
        }
    }

    /** The browser came back. */
    fun signedIn(answer: Uri) = trying {
        val login = withContext(Dispatchers.IO) {
            // Forgotten before it is used, so that the same answer cannot be used again.
            val pending = vault.read(PENDING)?.let(PendingSignIn::of)
            vault.write(PENDING, null)
            pending?.let { signIn.finish(it, URI(answer.toString()), Connect.nameOfThisPhone()) }
        } ?: return@trying
        begin(login)
    }

    fun signIn(typed: String, user: String, word: String) = trying {
        val server = serverAddress(typed) ?: return@trying fail("This address cannot be used. It looks like dav.example.com.")
        steps.server = typed.trim()
        begin(withContext(Dispatchers.IO) { signIn.withPassword(server, user.trim(), word.trim()) })
    }

    private suspend fun begin(login: DeviceLogin) {
        try {
            connect.signedIn(login)
        } catch (_: IllegalStateException) {
            return fail("Someone else is signed in on this phone. Sign out first.")
        }
        withContext(Dispatchers.IO) {
            connect.look()
            load()
            Background.start(this@ConnectApp)
            if (steps.setupDone) Background.soon(this@ConnectApp, 0)
        }
    }

    fun stopSigningIn() {
        job?.cancel()
        signingIn.value = SigningIn.Ready
        scope.launch(Dispatchers.IO) { vault.write(PENDING, null) }
    }

    private fun fail(words: String) { signingIn.value = SigningIn.Failed(words) }

    private fun trying(block: suspend () -> Unit) {
        job?.cancel()
        job = scope.launch {
            signingIn.value = SigningIn.Working
            try {
                block()
                if (signingIn.value == SigningIn.Working) signingIn.value = SigningIn.Ready
            } catch (e: SignInException) {
                if (e.problem == SignInProblem.CANCELLED) signingIn.value = SigningIn.Ready else fail(wordsFor(e.problem))
            } catch (_: IOException) {
                fail("The server cannot be reached. Check the address and your connection.")
            }
        }
    }

    // Syncing and choosing

    /** Syncs right now and shows it. */
    fun syncNow() = scope.launch {
        if (state.value?.working == true) return@launch
        state.update { it?.copy(working = true) }
        try {
            withContext(Dispatchers.IO) { connect.sync() }
        } finally {
            state.update { it?.copy(working = false) }
            refresh()
        }
    }

    suspend fun look(): Stopped? = connect.look().also { load() }

    fun turnOn(address: Url) = scope.launch {
        connect.turnOn(address)
        withContext(Dispatchers.IO) { load() }
        syncNow()
    }

    suspend fun turnOff(address: Url, evenUnsent: Boolean): Left = connect.turnOff(address, evenUnsent).also { withContext(Dispatchers.IO) { load() } }

    /** In the setup, before anything is synced. */
    suspend fun choose(addresses: Set<Url>) = withContext(Dispatchers.IO) {
        for (place in connect.places())
            if (place.there.address in addresses && !place.chosen) connect.turnOn(place.there.address)
            else if (place.there.address !in addresses && place.chosen) connect.turnOff(place.there.address)
        load()
    }

    /** Null when the server cannot be reached. */
    suspend fun decide(conflict: Conflict, choice: Choice): Outcome? = try {
        connect.decide(conflict, choice).also { Background.soon(this, 0) }
    } catch (_: IOException) {
        null
    } catch (_: at.bitfire.dav4jvm.ktor.exception.DavException) {
        null
    }.also {
        withContext(Dispatchers.IO) {
            load()
            notices.after(null, connect.conflicts().size)
        }
    }

    suspend fun signOut(evenUnsent: Boolean): Left = connect.signOut(evenUnsent).also { left ->
        if (left == Left.DONE) withContext(Dispatchers.IO) {
            Background.stop(this@ConnectApp)
            steps.setupDone = false
            notices.after(null, 0)
            ai.value?.let { ai -> GoreeAiProvider.entries.forEach { ai.remove(it) } }
            signingIn.value = SigningIn.Ready
        }
        refresh()
    }

    private companion object {
        const val PENDING = "pending"
    }
}

fun wordsFor(problem: SignInProblem) = when (problem) {
    SignInProblem.NOT_SUPPORTED -> "This server does not offer signing in with GoreeCloud. Use a device password instead."
    SignInProblem.CANCELLED -> "You stopped signing in."
    SignInProblem.EXPIRED -> "That took too long. Please try again."
    SignInProblem.REFUSED -> "That did not work. Please try again."
    SignInProblem.NO_ACCOUNT -> "You are signed in, but nobody gave you access to this DAV server yet. Ask the person who runs it."
    SignInProblem.TOO_MANY_DEVICES -> "You already have too many devices. Remove one you no longer use, then try again."
}

val Context.connectApp get() = applicationContext as ConnectApp
