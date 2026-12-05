package io.github.andreadelorenzis.healthsync

import android.content.Context
import android.util.Log
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.MessageEvent
import com.google.android.gms.wearable.Wearable
import com.google.android.gms.wearable.WearableListenerService
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.util.concurrent.TimeUnit

/**
 * Bridge between the watch Gym app and the server (same paths as android/wear/.../WearLink.kt).
 * - The watch sends the full session at every change: the latest version of each is kept here in
 *   files/gym_pending/<id>.json until the server has saved it (even for days, if the server is unreachable).
 * - When the app starts on the watch (/gym/hello) it replies with the programs and the workout in progress.
 * - During a workout the watch asks every few seconds (/gym/poll, {id, rev}) whether it changed on the server
 *   (e.g. a set marked in the dashboard): only then is the updated session sent to it.
 * - History (/gym/history/get → /gym/history): the latest completed workouts, in groups of 5 to stay under the
 *   message size limit; it is also re-sent by itself when the watch has just saved a workout.
 * - The watch never changes programs: they are decided in the dashboard builder.
 */
object GymRelay {
    private const val TAG = "GymRelay"
    const val HELLO = "/gym/hello"
    const val SESSION = "/gym/session"
    const val TEMPLATES = "/gym/templates"
    const val ACTIVE = "/gym/active"
    const val ACK = "/gym/ack"
    const val ERROR = "/gym/error"
    const val POLL = "/gym/poll"
    const val HISTORY_GET = "/gym/history/get"
    const val HISTORY = "/gym/history"

    private val lock = Any()
    private fun pendingDir(ctx: Context) = File(ctx.filesDir, "gym_pending").apply { mkdirs() }
    private fun cache(ctx: Context, name: String) = File(ctx.filesDir, "gym_$name.json")

    fun pendingCount(ctx: Context): Int = pendingDir(ctx).listFiles { f -> f.name.endsWith(".json") }?.size ?: 0

    /** Latest version of a session sent by the watch: to be saved on the server. */
    fun enqueue(ctx: Context, session: JSONObject) {
        val id = session.getString("id")
        val f = File(pendingDir(ctx), "$id.json")
        val tmp = File(pendingDir(ctx), "$id.tmp")
        tmp.writeText(session.toString())
        if (!tmp.renameTo(f)) { f.delete(); tmp.renameTo(f) }
    }

    /**
     * Sends the pending sessions to the server. Returns false if the server is unreachable (retried later).
     * Permanent errors (e.g. 409: another workout is already in progress) are shown on the watch and the rejected
     * version is discarded: the next change from the watch retries with the new document.
     */
    fun flush(ctx: Context): Boolean = synchronized(lock) {
        val p = Prefs(ctx)
        if (p.serverUrl.isBlank() || p.token.isBlank()) {
            send(ctx, ERROR, "HealthSync non è configurato: imposta URL e token sul telefono")
            return false
        }
        val api = ApiClient(p.serverUrl, p.token)
        val files = pendingDir(ctx).listFiles { f -> f.name.endsWith(".json") }?.sortedBy { it.lastModified() } ?: return true
        var finished = false
        for (f in files) {
            val s = runCatching { JSONObject(f.readText()) }.getOrNull()
            if (s == null) { f.delete(); continue }
            val id = s.getString("id")
            try {
                val out = api.putGymSession(id, toServer(s))
                // delete only if no newer version arrived in the meantime
                if (f.readText() == s.toString()) f.delete()
                // rev: new revision; base: the one the watch had worked on. If rev > base + 1 the dashboard had also
                // saved in the meantime, and the watch downloads the merged version at the next /gym/poll
                if (out.optString("status") == "completed") finished = true
                send(ctx, ACK, JSONObject().put("id", id).put("status", out.optString("status"))
                    .put("rev", out.opt("rev") ?: JSONObject.NULL).put("base", s.opt("rev") ?: JSONObject.NULL).toString())
            } catch (e: ApiException) {
                Log.w(TAG, "sessione $id rifiutata", e)
                val detail = runCatching { JSONObject(e.message!!.substringAfter(": ")).optString("detail") }.getOrNull()
                send(ctx, ERROR, "Server: ${detail?.takeIf { it.isNotBlank() } ?: e.message}")
                if (e.code in 400..499 && e.code != 408 && e.code != 429) f.delete() else return false
            } catch (e: IOException) {
                Log.i(TAG, "server non raggiungibile: ${e.message}")
                return false
            }
        }
        if (finished) sendHistory(ctx)                                  // the workout just finished goes into the history
        true
    }

    /** Watch history, in groups: {batch, total, items}. The first group replaces what was there. */
    fun sendHistory(ctx: Context) {
        val p = Prefs(ctx)
        if (p.serverUrl.isBlank() || p.token.isBlank()) return
        val all = runCatching { ApiClient(p.serverUrl, p.token).gymHistory() }
            .getOrElse { Log.i(TAG, "storico non scaricato: ${it.message}"); return }
        val items = (0 until all.length()).map { all.getJSONObject(it) }
        val batches = items.chunked(5).ifEmpty { listOf(emptyList()) }
        batches.forEachIndexed { i, b ->
            send(ctx, HISTORY, JSONObject().put("batch", i).put("total", batches.size).put("items", JSONArray(b)).toString())
        }
    }

    /** Document for the server: without the watch's local fields. */
    private fun toServer(s: JSONObject): JSONObject {
        val doc = JSONObject(s.toString())
        listOf("id", "synced", "last", "template_blocks", "paused_at", "paused_total_ms").forEach { doc.remove(it) }
        val ex = doc.optJSONArray("exercises") ?: JSONArray()
        for (i in 0 until ex.length()) listOf("name", "images", "muscles", "volume_kg").forEach { ex.getJSONObject(i).remove(it) }
        if (doc.isNull("template_id") || doc.optInt("template_id", 0) == 0) doc.remove("template_id")
        return doc
    }

    /** Reply to /gym/hello: first flush the queue, then programs and workout in progress. */
    fun replyHello(ctx: Context) {
        val serverOk = flush(ctx)
        val p = Prefs(ctx)
        val api = ApiClient(p.serverUrl, p.token)
        var active: JSONObject? = null
        var activeKnown = false
        var hrMax = p.hrMax
        if (serverOk) {
            runCatching {
                val templates = api.gymTemplates()
                cache(ctx, "templates").writeText(templates.toString())
                active = api.gymActive()
                activeKnown = true
                runCatching { api.hrMax() }.onSuccess { hrMax = it; p.hrMax = it }
            }.onFailure { Log.w(TAG, "programmi non scaricati", it) }
        }
        cache(ctx, "templates").takeIf { it.exists() }?.let { send(ctx, TEMPLATES, it.readText()) }
        val pending = JSONArray(pendingDir(ctx).listFiles { f -> f.name.endsWith(".json") }?.map { it.name.removeSuffix(".json") } ?: emptyList<String>())
        send(ctx, ACTIVE, JSONObject().put("session", active ?: JSONObject.NULL).put("server_ok", activeKnown).put("pending", pending).put("hr_max", hrMax).toString())
        if (!activeKnown) send(ctx, ERROR, "Server non raggiungibile dal telefono: uso i programmi già scaricati")
    }

    /**
     * The watch asks whether the workout in progress changed on the server. If it has unsaved changes, those
     * are saved first; then, if the revision is newer than its own (or the workout finished elsewhere),
     * /gym/active is sent to it as for /gym/hello.
     */
    fun replyPoll(ctx: Context, req: JSONObject) {
        val id = req.optString("id")
        if (!flush(ctx)) return                                       // server unreachable: nothing to say
        if (File(pendingDir(ctx), "$id.json").exists()) return       // a newer version is already on its way
        val p = Prefs(ctx)
        val api = ApiClient(p.serverUrl, p.token)
        val now = runCatching { api.gymActiveRev() }.getOrElse { return }
        val known = if (req.isNull("rev")) -1 else req.optInt("rev", -1)
        if (now.optString("id") == id && !now.isNull("rev") && now.optInt("rev") <= known) return
        val active = if (now.isNull("id")) null else runCatching { api.gymActive() }.getOrElse { return }
        send(ctx, ACTIVE, JSONObject().put("session", active ?: JSONObject.NULL).put("server_ok", true)
            .put("pending", JSONArray()).toString())
    }

    fun send(ctx: Context, path: String, data: String): Int {
        val nodes = runCatching { Tasks.await(Wearable.getNodeClient(ctx).connectedNodes, 5, TimeUnit.SECONDS) }.getOrElse { return 0 }
        var ok = 0
        for (n in nodes) {
            runCatching { Tasks.await(Wearable.getMessageClient(ctx).sendMessage(n.id, path, data.toByteArray()), 10, TimeUnit.SECONDS); ok++ }
                .onFailure { Log.w(TAG, "invio $path all'orologio non riuscito", it) }
        }
        return ok
    }
}

/** Receives watch messages even when HealthSync is closed. */
class GymWearService : WearableListenerService() {
    override fun onMessageReceived(event: MessageEvent) {
        when (event.path) {
            GymRelay.HELLO -> GymRelay.replyHello(this)
            GymRelay.HISTORY_GET -> GymRelay.sendHistory(this)
            GymRelay.POLL -> runCatching { GymRelay.replyPoll(this, JSONObject(String(event.data))) }
                .onFailure { Log.w("GymRelay", "richiesta di aggiornamento non valida", it) }
            GymRelay.SESSION -> runCatching {
                GymRelay.enqueue(this, JSONObject(String(event.data)))
                if (!GymRelay.flush(this)) GymSyncWorker.schedule(this)
            }.onFailure { Log.w("GymRelay", "sessione dall'orologio non valida", it) }
        }
    }
}

/** Retries when the network comes back (e.g. workout done at the gym, server reachable only from home). */
class GymSyncWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {
    override suspend fun doWork(): Result = if (GymRelay.flush(applicationContext)) Result.success() else Result.retry()

    companion object {
        fun schedule(context: Context) {
            val req = OneTimeWorkRequestBuilder<GymSyncWorker>()
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 1, TimeUnit.MINUTES)
                .build()
            WorkManager.getInstance(context).enqueueUniqueWork("gym-sync", ExistingWorkPolicy.KEEP, req)
        }
    }
}
