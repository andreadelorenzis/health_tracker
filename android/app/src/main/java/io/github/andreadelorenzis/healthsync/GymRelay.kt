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
 * Ponte tra l'app Palestra dell'orologio e il server (stessi percorsi di android/wear/.../WearLink.kt).
 * - L'orologio manda la sessione completa a ogni modifica: qui si tiene l'ultima versione di ognuna in
 *   files/gym_pending/<id>.json finché il server non l'ha salvata (anche giorni, se il server non è raggiungibile).
 * - All'avvio dell'app sull'orologio (/gym/hello) risponde con i programmi e l'allenamento in corso.
 * - Durante l'allenamento l'orologio chiede ogni pochi secondi (/gym/poll, {id, rev}) se sul server è cambiato
 *   (es. una serie segnata nella dashboard): solo allora gli si manda la sessione aggiornata.
 * - Storico (/gym/history/get → /gym/history): gli ultimi allenamenti completati, a gruppi di 5 per restare sotto il
 *   limite di dimensione dei messaggi; si rimanda da solo anche quando l'orologio ha appena salvato un allenamento.
 * - L'orologio non modifica mai i programmi: si decidono nel builder della dashboard.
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

    /** Ultima versione di una sessione arrivata dall'orologio: da salvare sul server. */
    fun enqueue(ctx: Context, session: JSONObject) {
        val id = session.getString("id")
        val f = File(pendingDir(ctx), "$id.json")
        val tmp = File(pendingDir(ctx), "$id.tmp")
        tmp.writeText(session.toString())
        if (!tmp.renameTo(f)) { f.delete(); tmp.renameTo(f) }
    }

    /**
     * Manda al server le sessioni in attesa. Ritorna false se il server non è raggiungibile (si riprova più tardi).
     * Gli errori definitivi (es. 409: c'è già un altro allenamento in corso) si mostrano sull'orologio e la versione
     * rifiutata si scarta: la prossima modifica dall'orologio riprova con il documento nuovo.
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
                // cancella solo se nel frattempo non è arrivata una versione più nuova
                if (f.readText() == s.toString()) f.delete()
                // rev: revisione nuova; base: quella su cui l'orologio aveva lavorato. Se rev > base + 1 nel frattempo
                // aveva salvato anche la dashboard, e l'orologio scarica la versione unita al prossimo /gym/poll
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
        if (finished) sendHistory(ctx)                                  // l'allenamento appena finito entra nello storico
        true
    }

    /** Storico dell'orologio, a gruppi: {batch, total, items}. Il primo gruppo sostituisce quello che c'era. */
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

    /** Documento per il server: senza i campi locali dell'orologio. */
    private fun toServer(s: JSONObject): JSONObject {
        val doc = JSONObject(s.toString())
        listOf("id", "synced", "last", "template_blocks", "paused_at", "paused_total_ms").forEach { doc.remove(it) }
        val ex = doc.optJSONArray("exercises") ?: JSONArray()
        for (i in 0 until ex.length()) listOf("name", "images", "muscles", "volume_kg").forEach { ex.getJSONObject(i).remove(it) }
        if (doc.isNull("template_id") || doc.optInt("template_id", 0) == 0) doc.remove("template_id")
        return doc
    }

    /** Risposta a /gym/hello: prima svuota la coda, poi programmi e allenamento in corso. */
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
     * L'orologio chiede se l'allenamento in corso è cambiato sul server. Se ha modifiche non ancora salvate, prima
     * si salvano quelle; poi, se la revisione è più nuova della sua (o l'allenamento è finito altrove), gli si
     * manda /gym/active come a /gym/hello.
     */
    fun replyPoll(ctx: Context, req: JSONObject) {
        val id = req.optString("id")
        if (!flush(ctx)) return                                       // server non raggiungibile: niente da dire
        if (File(pendingDir(ctx), "$id.json").exists()) return       // c'è già una versione più nuova in arrivo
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

/** Riceve i messaggi dell'orologio anche con HealthSync chiusa. */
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

/** Nuovi tentativi quando torna la rete (es. allenamento fatto in palestra, server raggiungibile solo da casa). */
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
