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
 * Messaggi tra orologio e telefono (Wearable Data Layer). Sul telefono risponde HealthSync, che ha lo stesso
 * applicationId (io.github.andreadelorenzis.healthsync) e la stessa firma: è la condizione perché le due app si parlino.
 *
 * orologio → telefono
 * - /gym/hello: chiede i programmi e l'eventuale allenamento in corso sul server
 * - /gym/poll: {id, rev}, ogni pochi secondi durante l'allenamento: il telefono risponde con /gym/active solo se
 *   sul server la sessione è cambiata (es. una serie segnata nella dashboard) o non è più in corso
 * - /gym/session: sessione completa (a ogni modifica), con durata senza pause e calorie; a fine allenamento anche
 *   il battito. Il telefono la inoltra al server appena può. Se il telefono non risponde, la sessione resta
 *   sull'orologio e GymPushWorker riprova finché non arriva (anche dopo un crash o un riavvio dell'orologio)
 * - /gym/history/get: chiede lo storico degli allenamenti
 * telefono → orologio
 * - /gym/templates: programmi (l'orologio non li modifica: si decidono nella dashboard)
 * - /gym/active: {session, server_ok, pending}: allenamento in corso sul server (es. iniziato dalla dashboard)
 * - /gym/ack: {id, status, rev, base}: sessione salvata sul server, con la revisione nuova e quella di partenza
 * - /gym/history: {batch, total, items}: storico degli ultimi allenamenti completati, a gruppi
 * - /gym/error: testo da mostrare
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

    /** Manda ai dispositivi collegati. Da chiamare fuori dal thread principale. Ritorna quanti l'hanno ricevuto. */
    fun send(context: Context, path: String, data: String): Int {
        val nodes = runCatching { Tasks.await(Wearable.getNodeClient(context).connectedNodes, 5, TimeUnit.SECONDS) }.getOrElse { return 0 }
        var ok = 0
        for (n in nodes) {
            runCatching { Tasks.await(Wearable.getMessageClient(context).sendMessage(n.id, path, data.toByteArray()), 10, TimeUnit.SECONDS); ok++ }
                .onFailure { Log.w("GymLink", "invio $path non riuscito", it) }
        }
        return ok
    }

    /** Invia una sessione; se il telefono non la riceve, riprova più tardi. Fuori dal thread principale. */
    fun push(context: Context, store: Store, s: JSONObject): Boolean {
        val text = store.outgoing(s).toString()
        val ok = send(context, SESSION, text) > 0
        if (ok) store.markSynced(s.getString("id"), text) else GymPushWorker.schedule(context)
        return ok
    }

    /** Invia le sessioni non ancora arrivate al telefono (la più recente per ultima). Ritorna quante restano. */
    fun pushPending(context: Context, store: Store = Store(context)): Int {
        store.unsynced().sortedBy { it.optString("started_at") }.forEach { s ->
            val text = store.outgoing(s).toString()
            if (send(context, SESSION, text) > 0) store.markSynced(s.getString("id"), text)
        }
        return store.unsynced().size
    }

    /** Chiede al telefono se l'allenamento in corso è cambiato sul server. Fuori dal thread principale. */
    fun poll(context: Context, store: Store = Store(context)) {
        val s = store.active() ?: return
        if (!s.optBoolean("synced") && pushPending(context, store) > 0) return     // telefono non raggiungibile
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
 * Sessioni rimaste sull'orologio perché il telefono non era raggiungibile: riprova con attese crescenti (da 30 s)
 * finché non arrivano tutte. WorkManager conserva il lavoro anche se l'app si chiude o l'orologio si riavvia.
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
