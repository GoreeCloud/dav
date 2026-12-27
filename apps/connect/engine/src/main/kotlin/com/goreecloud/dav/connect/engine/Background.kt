// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect.engine

import android.accounts.AbstractAccountAuthenticator
import android.accounts.Account
import android.accounts.AccountAuthenticatorResponse
import android.accounts.AccountManager
import android.app.Service
import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.AbstractThreadedSyncAdapter
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.ContentProviderClient
import android.content.Context
import android.content.Intent
import android.content.SyncResult
import android.os.Build
import android.os.Bundle
import android.provider.CalendarContract
import android.provider.ContactsContract
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import java.util.concurrent.ConcurrentHashMap

/** When to sync, as the person wants it. */
class Timing(context: Context) {
    private val kept = context.applicationContext.getSharedPreferences("timing", Context.MODE_PRIVATE)

    var rightAway: Boolean
        get() = kept.getBoolean("right_away", true)
        set(yes) = kept.edit().putBoolean("right_away", yes).apply()

    /** How often to look for what others changed. 0 means never. Android does not go below 15. */
    var everyMinutes: Int
        get() = kept.getInt("every", 60)
        set(minutes) = kept.edit().putInt("every", minutes).apply()
}

/** Syncs without the person: every hour or as they chose, and soon after they change something. Android picks the moment. */
object Background {
    internal const val HOURLY = 1
    internal const val SOON = 2
    internal const val WATCH = 3

    /** A connection is often back in a moment, such as a private network that starts a little later than the phone. */
    internal const val MOMENT = 60_000L

    /** How long the calendars and contacts must be quiet before this app looks itself. By then Android has usually told it. */
    @Volatile
    internal var quiet = 60_000L

    /** The job for a change on the phone that is running at this moment, and whether something changed since it began. */
    private var going: Any? = null
    private var again = false

    @Synchronized
    internal fun began(job: Any) {
        going = job
        again = false
    }

    /** Whether something changed in the meantime, so that one more sync is needed. */
    @Synchronized
    internal fun ended(job: Any): Boolean {
        if (going !== job)
            return false
        going = null
        return again
    }

    @Synchronized
    internal fun waitsForTheRunningOne(): Boolean {
        again = again || going != null
        return going != null
    }

    private fun jobs(context: Context) = context.getSystemService(JobScheduler::class.java)

    private fun job(context: Context, id: Int) = JobInfo.Builder(id, ComponentName(context, SyncJob::class.java))
        .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
        .setPersisted(true)     // goes on after the phone was restarted

    /** As often as [Timing] says, and [watch]. Does nothing when that is already so, because starting again would start the hour again. */
    fun start(context: Context) {
        val wanted = Timing(context).everyMinutes * 60_000L
        if (wanted == 0L)
            jobs(context).cancel(HOURLY)
        else if (jobs(context).getPendingJob(HOURLY)?.intervalMillis != wanted)
            check(jobs(context).schedule(job(context, HOURLY).setPeriodic(wanted).build()) == JobScheduler.RESULT_SUCCESS)
        watch(context)
    }

    /**
     * Android itself tells this app about a change, see [Changes]. It does that within a minute, but it puts it off when the
     * app was already busy that day: on a real phone once for a whole hour. So the app also asks to be woken when something
     * in the calendars or contacts changes. Android forgets this with every wake and every restart, so it is asked again.
     */
    internal fun watch(context: Context, anew: Boolean = false) {
        if (!Timing(context).rightAway)
            return jobs(context).cancel(WATCH)
        if (!anew && jobs(context).getPendingJob(WATCH) != null)
            return
        val job = JobInfo.Builder(WATCH, ComponentName(context, SyncJob::class.java))
            .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
            .setTriggerContentUpdateDelay(quiet)
            .setTriggerContentMaxDelay(3 * quiet)
        for (all in listOf(CalendarContract.CONTENT_URI, ContactsContract.AUTHORITY_URI))
            job.addTriggerContentUri(JobInfo.TriggerContentUri(all, JobInfo.TriggerContentUri.FLAG_NOTIFY_FOR_DESCENDANTS))
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU)
            job.setPriority(JobInfo.PRIORITY_HIGH)
        check(jobs(context).schedule(job.build()) == JobScheduler.RESULT_SUCCESS)
    }

    /**
     * As soon as Android lets us, and without a connection as soon as there is one. Android itself first waits half a
     * minute for more changes. An ordinary job would then wait again until several apps want something: on a real phone
     * that took minutes, and it can take half an hour. With [wait] it is an ordinary job, for what is not urgent.
     *
     * While such a job is running, planning it anew would stop it in the middle. So the next one starts when it is done.
     */
    fun soon(context: Context, wait: Long = 0) {
        if (waitsForTheRunningOne())
            return
        val job = job(context, SOON).setBackoffCriteria(30_000, JobInfo.BACKOFF_POLICY_EXPONENTIAL)
        if (wait == 0L && Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) job.setExpedited(true) else job.setMinimumLatency(wait)
        check(jobs(context).schedule(job.build()) == JobScheduler.RESULT_SUCCESS)
    }

    fun stop(context: Context) {
        jobs(context).cancel(HOURLY)
        jobs(context).cancel(SOON)
        jobs(context).cancel(WATCH)
    }
}

class SyncJob : JobService() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val running = ConcurrentHashMap<Int, Job>()

    /** Stands for the running job after a change. Android gives other [JobParameters] when it stops a job than when it starts it. */
    @Volatile
    private var soon: Any? = null

    override fun onStartJob(params: JobParameters): Boolean {
        val token = Any()
        if (params.jobId == Background.SOON) {
            soon = token
            Background.began(token)
        }
        val job = scope.launch(start = CoroutineStart.LAZY) {
            val connect = Connect.of(applicationContext)
            val watching = params.jobId == Background.WATCH
            val unsent = Unsent(applicationContext)
            val before = if (watching) unsent.now() else 0
            // Most of the time it woke for another app, or for what this app wrote itself.
            val needed = !watching || unsent.isNew(before) && !Background.waitsForTheRunningOne()
            val stopped = if (needed) connect.sync() else null
            ensureActive()
            if (connect.login == null)
                Background.stop(applicationContext)
            val again = stopped?.why in WAIT
            val once = params.jobId != Background.SOON
            if (watching) {
                if (needed || before == 0)
                    unsent.tried(before)
                // Before it ends, so that Android misses nothing in between. That ends this one for Android.
                running.remove(params.jobId)
                if (connect.login != null)
                    Background.watch(applicationContext, anew = true)
            }
            // Asked first, because Android may take this service away as soon as the job is finished.
            val more = Background.ended(token)
            jobFinished(params, again && !once)
            if (connect.login != null)
                if (again && once)
                    Background.soon(applicationContext, Background.MOMENT)      // and not only in an hour
                else if (more && !again)
                    Background.soon(applicationContext)
        }
        running[params.jobId] = job
        job.start()
        return true
    }

    /** Android needs the phone for something else, or the connection is gone. A sync may end at any point. */
    override fun onStopJob(params: JobParameters): Boolean {
        val stopped = running.remove(params.jobId)?.also { it.cancel() }
        if (params.jobId == Background.WATCH) {
            // What it was about to send is sent a little later. Not when this app itself ended it.
            if (stopped != null && (Build.VERSION.SDK_INT < Build.VERSION_CODES.S || params.stopReason != JobParameters.STOP_REASON_CANCELLED_BY_APP)) {
                Background.soon(applicationContext, Background.MOMENT)
                Background.watch(applicationContext, anew = true)
            }
            return false
        }
        if (params.jobId == Background.SOON)
            soon?.let(Background::ended)    // it starts again anyway
        return true
    }

    override fun onDestroy() {
        scope.cancel()
        soon?.let(Background::ended)
    }

    private companion object {
        /** These may be over in a moment. The others need the person, or the next hour. */
        val WAIT = setOf(Stopped.Why.OFFLINE, Stopped.Why.SERVER)
    }
}

/** The phone was restarted. What waited is sent, and what others changed is fetched, without waiting for the hour. */
class Restarted : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action == Intent.ACTION_BOOT_COMPLETED && Timing(context).run { rightAway || everyMinutes > 0 }) {
            Background.soon(context, Background.MOMENT)
            Background.watch(context)
        }
    }
}

/** Android calls this when the person changed something in one of our calendars or address books. */
abstract class Changes : Service() {
    private val adapter by lazy {
        object : AbstractThreadedSyncAdapter(applicationContext, true) {
            override fun onPerformSync(account: Account?, extras: Bundle?, authority: String?, provider: ContentProviderClient?, result: SyncResult?) =
                if (Timing(context).rightAway) Background.soon(context) else Unit
        }
    }

    override fun onBind(intent: Intent?) = adapter.syncAdapterBinder
}

class CalendarChanges : Changes()
class ContactChanges : Changes()

/** Android wants every account to belong to an app. Signing in happens in the app only. */
open class Accounts : Service() {
    override fun onBind(intent: Intent?) = object : AbstractAccountAuthenticator(this) {
        /** From Android's settings: opens the app. */
        override fun addAccount(r: AccountAuthenticatorResponse?, type: String?, token: String?, features: Array<String>?, o: Bundle?) =
            Bundle().apply {
                val app = packageManager.getLaunchIntentForPackage(packageName)
                if (app != null)
                    putParcelable(AccountManager.KEY_INTENT, app)
                else
                    putInt(AccountManager.KEY_ERROR_CODE, AccountManager.ERROR_CODE_UNSUPPORTED_OPERATION)
            }

        override fun editProperties(r: AccountAuthenticatorResponse?, type: String?) = null
        override fun getAuthTokenLabel(token: String?) = null
        override fun confirmCredentials(r: AccountAuthenticatorResponse?, a: Account?, o: Bundle?) = null
        override fun updateCredentials(r: AccountAuthenticatorResponse?, a: Account?, token: String?, o: Bundle?) = null
        override fun getAuthToken(r: AccountAuthenticatorResponse?, a: Account?, token: String?, o: Bundle?) = null
        override fun hasFeatures(r: AccountAuthenticatorResponse?, a: Account?, features: Array<out String>?) = null
    }.iBinder
}

/** The same for address books, because Android needs a kind of account of their own for them. */
class BookAccounts : Accounts()
