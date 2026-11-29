package io.github.andreadelorenzis.gymtracker

import android.content.Context
import android.util.Log
import com.google.android.gms.wearable.MessageEvent
import com.google.android.gms.wearable.WearableListenerService
import org.json.JSONArray
import org.json.JSONObject

/** Riprende sull'orologio un allenamento in corso sul server, dall'esercizio a cui era arrivato (cur_ex). */
fun resumeFromServer(ctx: Context, store: Store, server: JSONObject) {
    val s = JSONObject(server.toString())
    s.remove("last"); s.remove("template_blocks")
    Plan.initCur(s)
    store.resumeAt = 0
    store.saveOffer(null)
    store.adopt(s)
    WorkoutService.start(ctx)
}

/** Messaggi dal telefono (HealthSync), ricevuti anche con l'app chiusa. */
class WatchListener : WearableListenerService() {
    override fun onMessageReceived(event: MessageEvent) {
        val store = Store(this)
        val text = String(event.data)
        // il telefono ha appena scritto: il collegamento c'è, si mandano le sessioni rimaste indietro
        runCatching { if (store.unsynced().isNotEmpty()) WearLink.pushPending(this, store) }
        runCatching {
            when (event.path) {
                WearLink.TEMPLATES -> { store.saveTemplates(JSONArray(text)); store.info = "" }
                WearLink.ACTIVE -> onActive(store, JSONObject(text))
                WearLink.ACK -> {
                    val o = JSONObject(text)
                    // revisione nuova: se nessun altro ha salvato in mezzo (rev = base + 1) la copia qui è uguale al server
                    if (!o.isNull("rev") && (o.isNull("base") || o.optInt("rev") == o.optInt("base") + 1))
                        store.setRev(o.getString("id"), o.optInt("rev"))
                    // un allenamento finito e salvato sul server non serve più sull'orologio
                    if (o.optString("status") in setOf("completed", "discarded")) {
                        val local = store.sessions().firstOrNull { it.optString("id") == o.optString("id") }
                        if (local != null && local.optString("status") != "in_progress" && local.optBoolean("synced")) store.delete(o.getString("id"))
                    }
                }
                WearLink.HISTORY -> store.saveHistoryBatch(JSONObject(text))
                WearLink.ERROR -> store.info = text
            }
        }.onFailure { Log.w("GymWatch", "messaggio ${event.path} non valido", it) }
    }

    /**
     * Allenamento in corso sul server (es. iniziato dalla dashboard) e qui nessuno: la home propone «Continua».
     * Se «Continua» è appena stato toccato, questa è la versione aggiornata e si riprende subito.
     */
    private fun onActive(store: Store, o: JSONObject) {
        if (o.has("hr_max")) store.hrMax = o.optInt("hr_max")
        val server = o.optJSONObject("session")
        val local = store.active()
        val pending = o.optJSONArray("pending")?.let { a -> (0 until a.length()).map { a.getString(it) } } ?: emptyList()
        if (server == null && o.optBoolean("server_ok")) store.saveOffer(null)
        when {
            // stessa sessione, più nuova sul server (es. serie segnata nella dashboard): se qui non c'è niente da
            // inviare la si prende; altrimenti vince l'invio dell'orologio, che il server unisce alla sua
            server != null && local != null && server.optString("id") == local.optString("id") -> {
                if (Plan.rev(server) > Plan.rev(local) && local.optBoolean("synced")) store.adopt(Plan.fromServer(local, server))
            }
            server != null && local == null -> {
                val id = server.optString("id")
                // terminato qui e non ancora arrivato al server: non è da riprendere
                val mine = id in pending || store.summary()?.optString("id") == id || store.sessions().any { it.optString("id") == id }
                when {
                    mine -> store.saveOffer(null)
                    System.currentTimeMillis() - store.resumeAt < 30_000 -> resumeFromServer(this, store, server)
                    else -> store.saveOffer(server)
                }
            }
            // terminato o scartato altrove (dashboard): la copia dell'orologio non serve più
            server == null && local != null && o.optBoolean("server_ok") && local.optBoolean("synced") && local.optString("id") !in pending -> {
                store.delete(local.getString("id"))
                WorkoutService.stop(this)
            }
        }
    }
}
