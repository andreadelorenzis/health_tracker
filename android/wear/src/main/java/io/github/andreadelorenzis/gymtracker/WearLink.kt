package io.github.andreadelorenzis.gymtracker

import android.content.Context
import android.util.Log
import androidx.work.BackoffPolicy
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.Wearable
import org.json.JSONObject
import java.util.concurrent.TimeUnit

/**
 * Messages between watch and phone (Wearable Data Layer). On the phone HealthSync answers, which has the same
 * applicationId (io.github.andreadelorenzis.healthsync) and the same signature: that is the condition for the two apps to talk.
 *
 * watch → phone
 * - /gym/hello: asks for the programs and the workout in progress on the server, if any
 * - /gym/poll: {id, rev}, every few seconds during the workout: the phone answers with /gym/active only if
 *   the session changed on the server (e.g. a set marked in the dashboard) or is no longer in progress
 * - /gym/session: full session (at every change), with duration without pauses and calories; at the end of the
 *   workout also the heart rate. The phone forwards it to the server as soon as it can. If the phone does not answer,
 *   the session stays on the watch and GymPushWorker retries until it arrives (even after a crash or a watch reboot)
 * - /gym/history/get: asks for the workout history
 * phone → watch
 * - /gym/templates: programs (the watch does not change them: they are decided in the dashboard)
 * - /gym/active: {session, server_ok, pending}: workout in progress on the server (e.g. started from the dashboard)
 * - /gym/ack: {id, status, rev, base}: session saved on the server, with the new revision and the starting one
 * - /gym/history: {batch, total, items}: history of the latest completed workouts, in groups
 * - /gym/error: text to show
 */
object WearLink {
    const val HELLO = "/gym/hello"
    const val SESSION = "/gym/session"
    const val TEMPLATES = "/gym/templates"
    const val ACTIVE = "/gym/active"
    const val ACK = "/gym/ack"
    const val ERROR = "/gym/error"
    const val POLL = "/gym/poll"
    const val HISTORY_GET = "/gym/history/get"
    const val HISTORY = "/gym/history"

    /** Sends to the connected devices. Call it off the main thread. Returns how many received it. */
    fun send(context: Context, path: String, data: String): Int {
        val nodes = runCatching { Tasks.await(Wearable.getNodeClient(context).connectedNodes, 5, TimeUnit.SECONDS) }.getOrElse { return 0 }
        var ok = 0
        for (n in nodes) {
            runCatching { Tasks.await(Wearable.getMessageClient(context).sendMessage(n.id, path, data.toByteArray()), 10, TimeUnit.SECONDS); ok++ }
                .onFailure { Log.w("GymLink", "invio $path non riuscito", it) }
        }
        return ok
    }

    /** Sends a session; if the phone does not receive it, retries later. Off the main thread. */
    fun push(context: Context, store: Store, s: JSONObject): Boolean {
        val text = store.outgoing(s).toString()
        val ok = send(context, SESSION, text) > 0
        if (ok) store.markSynced(s.getString("id"), text) else GymPushWorker.schedule(context)
        return ok
    }

    /** Sends the sessions that have not reached the phone yet (most recent last). Returns how many are left. */
    fun pushPending(context: Context, store: Store = Store(context)): Int {
        store.unsynced().sortedBy { it.optString("started_at") }.forEach { s ->
            val text = store.outgoing(s).toString()
            if (send(context, SESSION, text) > 0) store.markSynced(s.getString("id"), text)
        }
        return store.unsynced().size
    }

    /** Asks the phone whether the workout in progress changed on the server. Off the main thread. */
    fun poll(context: Context, store: Store = Store(context)) {
        val s = store.active() ?: return
        if (!s.optBoolean("synced") && pushPending(context, store) > 0) return     // phone unreachable
        send(context, POLL, JSONObject().put("id", s.getString("id")).put("rev", Plan.rev(s)).toString())
    }

    fun hello(context: Context) {
        val store = Store(context)
        if (pushPending(context, store) > 0) GymPushWorker.schedule(context)
        val sent = send(context, HELLO, JSONObject().put("t", System.currentTimeMillis()).toString())
        if (sent == 0) store.info = "Telefono non raggiungibile: uso i programmi già scaricati"
        else store.lastHello = System.currentTimeMillis()
    }
}

/**
 * Sessions left on the watch because the phone was unreachable: retries with growing waits (from 30 s)
 * until they all arrive. WorkManager keeps the work even if the app closes or the watch reboots.
 */
class GymPushWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {
    override suspend fun doWork(): Result = if (WearLink.pushPending(applicationContext) == 0) Result.success() else Result.retry()

    companion object {
        fun schedule(context: Context) {
            val req = OneTimeWorkRequestBuilder<GymPushWorker>()
                .setInitialDelay(30, TimeUnit.SECONDS)
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS)
                .build()
            WorkManager.getInstance(context).enqueueUniqueWork("gym-push", ExistingWorkPolicy.KEEP, req)
        }
    }
}
