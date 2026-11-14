package it.andrea.gymtracker

import android.content.Context
import android.util.Log
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.Wearable
import org.json.JSONObject
import java.util.concurrent.TimeUnit

/**
 * Messaggi tra orologio e telefono (Wearable Data Layer). Sul telefono risponde HealthSync, che ha lo stesso
 * applicationId (it.andrea.healthsync) e la stessa firma: è la condizione perché le due app si parlino.
 *
 * orologio → telefono
 * - /gym/hello: chiede programmi, libreria esercizi e l'eventuale allenamento in corso sul server
 * - /gym/session: sessione completa (a ogni modifica); il telefono la inoltra al server appena può
 * telefono → orologio
 * - /gym/templates, /gym/exercises: programmi e libreria
 * - /gym/active: {session, server_ok, pending}: allenamento in corso sul server (es. iniziato dalla dashboard)
 * - /gym/ack: {id, status}: sessione salvata sul server
 * - /gym/template: {session_id, template}: programma salvato da «Salva programma»
 * - /gym/error: testo da mostrare
 */
object WearLink {
    const val HELLO = "/gym/hello"
    const val SESSION = "/gym/session"
    const val TEMPLATES = "/gym/templates"
    const val EXERCISES = "/gym/exercises"
    const val ACTIVE = "/gym/active"
    const val ACK = "/gym/ack"
    const val TEMPLATE = "/gym/template"
    const val ERROR = "/gym/error"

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

    /** Invia le sessioni non ancora arrivate al telefono (la più recente per ultima). */
    fun pushPending(context: Context, store: Store = Store(context)) {
        store.unsynced().sortedBy { it.optString("started_at") }.forEach { s ->
            val text = s.toString()
            if (send(context, SESSION, text) > 0) store.markSynced(s.getString("id"), text)
        }
    }

    fun hello(context: Context) {
        val store = Store(context)
        pushPending(context, store)
        val sent = send(context, HELLO, JSONObject().put("t", System.currentTimeMillis()).toString())
        if (sent == 0) store.info = "Telefono non raggiungibile: uso i programmi già scaricati"
        else store.lastHello = System.currentTimeMillis()
    }
}
