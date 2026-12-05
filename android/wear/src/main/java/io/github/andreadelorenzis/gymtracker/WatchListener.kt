package io.github.andreadelorenzis.gymtracker

import android.content.Context
import android.util.Log
import com.google.android.gms.wearable.MessageEvent
import com.google.android.gms.wearable.WearableListenerService
import org.json.JSONArray
import org.json.JSONObject

/** Resumes on the watch a workout in progress on the server, from the exercise it had reached (cur_ex). */
fun resumeFromServer(ctx: Context, store: Store, server: JSONObject) {
    val s = JSONObject(server.toString())
    s.remove("last"); s.remove("template_blocks")
    Plan.initCur(s)
    store.resumeAt = 0
    store.saveOffer(null)
    store.adopt(s)
    WorkoutService.start(ctx)
}

/** Messages from the phone (HealthSync), received even with the app closed. */
class WatchListener : WearableListenerService() {
    override fun onMessageReceived(event: MessageEvent) {
        val store = Store(this)
        val text = String(event.data)
        // the phone has just written: the link is up, send the sessions left behind
        runCatching { if (store.unsynced().isNotEmpty()) WearLink.pushPending(this, store) }
        runCatching {
            when (event.path) {
                WearLink.TEMPLATES -> { store.saveTemplates(JSONArray(text)); store.info = "" }
                WearLink.ACTIVE -> onActive(store, JSONObject(text))
                WearLink.ACK -> {
                    val o = JSONObject(text)
                    // new revision: if nobody else saved in between (rev = base + 1) the copy here equals the server
                    if (!o.isNull("rev") && (o.isNull("base") || o.optInt("rev") == o.optInt("base") + 1))
                        store.setRev(o.getString("id"), o.optInt("rev"))
                    // a workout finished and saved on the server is no longer needed on the watch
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
     * Workout in progress on the server and none here (e.g. started from the dashboard): the home offers «Continue».
     * If «Continue» was just tapped, this is the updated version and it resumes right away.
     */
    private fun onActive(store: Store, o: JSONObject) {
        if (o.has("hr_max")) store.hrMax = o.optInt("hr_max")
        val server = o.optJSONObject("session")
        val local = store.active()
        val pending = o.optJSONArray("pending")?.let { a -> (0 until a.length()).map { a.getString(it) } } ?: emptyList()
        if (server == null && o.optBoolean("server_ok")) store.saveOffer(null)
        when {
            // same session, newer on the server (e.g. set marked in the dashboard): if there is nothing here to
            // send it is taken; otherwise the watch upload wins, and the server merges it with its own
            server != null && local != null && server.optString("id") == local.optString("id") -> {
                if (Plan.rev(server) > Plan.rev(local) && local.optBoolean("synced")) store.adopt(Plan.fromServer(local, server))
            }
            server != null && local == null -> {
                val id = server.optString("id")
                // finished here and not yet on the server: not to be resumed
                val mine = id in pending || store.summary()?.optString("id") == id || store.sessions().any { it.optString("id") == id }
                when {
                    mine -> store.saveOffer(null)
                    System.currentTimeMillis() - store.resumeAt < 30_000 -> resumeFromServer(this, store, server)
                    else -> store.saveOffer(server)
                }
            }
            // finished or discarded elsewhere (dashboard): the watch copy is no longer needed
            server == null && local != null && o.optBoolean("server_ok") && local.optBoolean("synced") && local.optString("id") !in pending -> {
                store.delete(local.getString("id"))
                WorkoutService.stop(this)
            }
        }
    }
}
