package it.andrea.gymtracker

import android.util.Log
import com.google.android.gms.wearable.MessageEvent
import com.google.android.gms.wearable.WearableListenerService
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

/**
 * Lato telefono del collegamento con l'orologio:
 * - /gym/hello: risponde con i workout e la libreria esercizi (nomi), salvati sul telefono;
 * - /gym/session: salva l'allenamento fatto sull'orologio e lo invia al server appena possibile;
 * - /gym/assistant: inoltra la frase all'assistente del server e rimanda la risposta.
 */
class PhoneWearService : WearableListenerService() {
    override fun onMessageReceived(event: MessageEvent) {
        val store = Store(this)
        val text = String(event.data)
        when (event.path) {
            WearLink.HELLO -> pushTemplates(this, store)
            WearLink.SESSION -> runCatching {
                val s = JSONObject(text)
                store.save(s)                       // da inviare al server
                WearLink.send(this, WearLink.ACK, s.getString("id"))
                SyncWorker.soon(this)
            }.onFailure { Log.w(TAG, "sessione dall'orologio non valida", it) }
            WearLink.ASSISTANT -> {
                val reply = runCatching { askAssistant(Prefs(this), text) }.getOrElse { "Assistente non raggiungibile: ${it.message}" }
                WearLink.send(this, WearLink.REPLY, reply)
            }
        }
    }

    companion object {
        private const val TAG = "GymWear"

        fun pushTemplates(context: android.content.Context, store: Store = Store(context)) {
            val names = JSONArray()
            store.exercises().forEach { e ->
                names.put(JSONObject().put("id", e.optString("id")).put("name", e.optString("name")).put("category", e.optString("category")))
            }
            val payload = JSONObject().put("templates", JSONArray(store.templates())).put("exercises", names)
            runCatching { WearLink.send(context, WearLink.TEMPLATES, payload.toString()) }
                .onFailure { Log.w(TAG, "orologio non raggiungibile", it) }
        }

        /** Domanda all'assistente (stream NDJSON): restituisce il testo delle risposte. Le modifiche restano da confermare in dashboard. */
        fun askAssistant(prefs: Prefs, text: String): String {
            val c = URL(prefs.serverUrl + "/api/agent/chat").openConnection() as HttpURLConnection
            try {
                c.requestMethod = "POST"; c.doOutput = true; c.connectTimeout = 8_000; c.readTimeout = 120_000
                c.setRequestProperty("Authorization", "Bearer ${prefs.token}")
                c.setRequestProperty("Content-Type", "application/json")
                c.outputStream.use { it.write(JSONObject().put("message", text).toString().toByteArray()) }
                if (c.responseCode !in 200..299) throw IOException("HTTP ${c.responseCode}")
                val out = StringBuilder()
                c.inputStream.bufferedReader().forEachLine { line ->
                    if (line.isBlank()) return@forEachLine
                    val ev = JSONObject(line)
                    when (ev.optString("type")) {
                        "text" -> out.append(ev.optString("text")).append("\n")
                        "pending" -> out.append("Da confermare: ").append(ev.getJSONObject("action").optString("title")).append("\n")
                        "error" -> out.append("Errore: ").append(ev.optString("detail")).append("\n")
                    }
                }
                return out.toString().trim().ifEmpty { "Nessuna risposta" }
            } finally {
                c.disconnect()
            }
        }
    }
}
