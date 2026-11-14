package it.andrea.healthsync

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
 * - «Salva programma»: dopo il PUT, se save_template_rev è cresciuto, chiama /to-template e manda all'orologio il
 *   programma aggiornato.
 * - All'avvio dell'app sull'orologio (/gym/hello) risponde con programmi, libreria esercizi e allenamento in corso.
 */
object GymRelay {
    private const val TAG = "GymRelay"
    const val HELLO = "/gym/hello"
    const val SESSION = "/gym/session"
    const val TEMPLATES = "/gym/templates"
    const val EXERCISES = "/gym/exercises"
    const val ACTIVE = "/gym/active"
    const val ACK = "/gym/ack"
    const val TEMPLATE = "/gym/template"
    const val ERROR = "/gym/error"

    private val lock = Any()
    private fun pendingDir(ctx: Context) = File(ctx.filesDir, "gym_pending").apply { mkdirs() }
    private fun cache(ctx: Context, name: String) = File(ctx.filesDir, "gym_$name.json")
    private fun prefs(ctx: Context) = ctx.getSharedPreferences("gym_relay", Context.MODE_PRIVATE)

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
        for (f in files) {
            val s = runCatching { JSONObject(f.readText()) }.getOrNull()
            if (s == null) { f.delete(); continue }
            val id = s.getString("id")
            try {
                val out = api.putGymSession(id, toServer(s))
                saveTemplateIfAsked(ctx, api, s)
                // cancella solo se nel frattempo non è arrivata una versione più nuova
                if (f.readText() == s.toString()) f.delete()
                send(ctx, ACK, JSONObject().put("id", id).put("status", out.optString("status")).toString())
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
        true
    }

    /** Documento per il server: senza i campi locali dell'orologio. */
    private fun toServer(s: JSONObject): JSONObject {
        val doc = JSONObject(s.toString())
        listOf("id", "synced", "cur_ex", "save_template_rev", "save_template_name", "last", "template_blocks", "paused_at", "paused_total_ms").forEach { doc.remove(it) }
        val ex = doc.optJSONArray("exercises") ?: JSONArray()
        for (i in 0 until ex.length()) listOf("name", "images", "muscles", "volume_kg").forEach { ex.getJSONObject(i).remove(it) }
        if (doc.isNull("template_id") || doc.optInt("template_id", 0) == 0) doc.remove("template_id")
        return doc
    }

    private fun saveTemplateIfAsked(ctx: Context, api: ApiClient, s: JSONObject) {
        val id = s.getString("id")
        val rev = s.optInt("save_template_rev", 0)
        if (rev <= prefs(ctx).getInt("tpl_$id", 0)) return
        val body = JSONObject()
        if (s.optInt("template_id", 0) > 0) body.put("template_id", s.getInt("template_id"))
        else body.put("name", s.optString("save_template_name", "Allenamento"))
        val t = api.gymToTemplate(id, body)
        prefs(ctx).edit().putInt("tpl_$id", rev).apply()
        send(ctx, TEMPLATE, JSONObject().put("session_id", id).put("template", t).toString())
    }

    /** Risposta a /gym/hello: prima svuota la coda, poi programmi, libreria e allenamento in corso. */
    fun replyHello(ctx: Context) {
        val serverOk = flush(ctx)
        val p = Prefs(ctx)
        val api = ApiClient(p.serverUrl, p.token)
        var active: JSONObject? = null
        var activeKnown = false
        if (serverOk) {
            runCatching {
                val templates = api.gymTemplates()
                cache(ctx, "templates").writeText(templates.toString())
                // libreria compatta (i messaggi del Data Layer stanno sotto i 100 KB)
                val compact = JSONArray()
                val all = api.gymExercises()
                for (i in 0 until all.length()) all.getJSONObject(i).let { e ->
                    compact.put(JSONObject().put("i", e.optString("id")).put("n", e.optString("name")).put("c", e.optString("category")))
                }
                cache(ctx, "exercises").writeText(compact.toString())
                active = api.gymActive()
                activeKnown = true
            }.onFailure { Log.w(TAG, "programmi non scaricati", it) }
        }
        cache(ctx, "templates").takeIf { it.exists() }?.let { send(ctx, TEMPLATES, it.readText()) }
        cache(ctx, "exercises").takeIf { it.exists() }?.let { send(ctx, EXERCISES, it.readText()) }
        val pending = JSONArray(pendingDir(ctx).listFiles { f -> f.name.endsWith(".json") }?.map { it.name.removeSuffix(".json") } ?: emptyList<String>())
        send(ctx, ACTIVE, JSONObject().put("session", active ?: JSONObject.NULL).put("server_ok", activeKnown).put("pending", pending).toString())
        if (!activeKnown) send(ctx, ERROR, "Server non raggiungibile dal telefono: uso i programmi già scaricati")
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
