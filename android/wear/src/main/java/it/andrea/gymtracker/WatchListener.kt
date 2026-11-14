package it.andrea.gymtracker

import android.util.Log
import com.google.android.gms.wearable.MessageEvent
import com.google.android.gms.wearable.WearableListenerService
import org.json.JSONArray
import org.json.JSONObject

/** Messaggi dal telefono (HealthSync), ricevuti anche con l'app chiusa. */
class WatchListener : WearableListenerService() {
    override fun onMessageReceived(event: MessageEvent) {
        val store = Store(this)
        val text = String(event.data)
        runCatching {
            when (event.path) {
                WearLink.TEMPLATES -> { store.saveTemplates(JSONArray(text)); store.info = "" }
                WearLink.EXERCISES -> { store.saveExercises(JSONArray(text)); Store.bump() }
                WearLink.ACTIVE -> onActive(store, JSONObject(text))
                WearLink.ACK -> {
                    val o = JSONObject(text)
                    // un allenamento finito e salvato sul server non serve più sull'orologio
                    if (o.optString("status") in setOf("completed", "discarded")) {
                        val local = store.sessions().firstOrNull { it.optString("id") == o.optString("id") }
                        if (local != null && local.optString("status") != "in_progress" && local.optBoolean("synced")) store.delete(o.getString("id"))
                    }
                }
                WearLink.TEMPLATE -> {
                    val o = JSONObject(text)
                    val t = o.getJSONObject("template")
                    store.putTemplate(t)
                    store.sessions().firstOrNull { it.optString("id") == o.optString("session_id") }?.let { s ->
                        if (s.optInt("template_id", 0) != t.optInt("id")) {
                            s.put("template_id", t.optInt("id")).put("name", t.optString("name"))
                            store.save(s)
                            WorkoutService.refresh(this)
                        }
                    }
                    store.info = "Programma «${t.optString("name")}» salvato"
                }
                WearLink.ERROR -> store.info = text
            }
        }.onFailure { Log.w("GymWatch", "messaggio ${event.path} non valido", it) }
    }

    /** Allenamento in corso sul server: lo si continua sull'orologio se qui non ce n'è già uno. */
    private fun onActive(store: Store, o: JSONObject) {
        val server = o.optJSONObject("session")
        val local = store.active()
        val pending = o.optJSONArray("pending")?.let { a -> (0 until a.length()).map { a.getString(it) } } ?: emptyList()
        when {
            server != null && local == null -> {
                server.remove("last"); server.remove("template_blocks")
                Plan.initCur(server)
                store.adopt(server)
                WorkoutService.start(this)
            }
            // terminato o scartato altrove (dashboard): la copia dell'orologio non serve più
            server == null && local != null && o.optBoolean("server_ok") && local.optBoolean("synced") && local.optString("id") !in pending -> {
                store.delete(local.getString("id"))
                WorkoutService.stop(this)
            }
        }
    }
}
