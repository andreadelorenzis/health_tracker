package io.github.andreadelorenzis.healthsync

import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.time.Instant

class ApiException(val code: Int, message: String) : Exception(message)

/** Client HTTP minimale verso il server FastAPI (niente librerie esterne). */
class ApiClient(private val baseUrl: String, private val token: String) {

    /** Fine dell'ultima attività che il server ha ricevuto da questa fonte (null = nessuna). */
    fun lastSync(source: String = SOURCE): Instant? {
        val json = JSONObject(request("GET", "/api/ingest/last-sync?source=$source", null))
        return if (json.isNull("last_end_time")) null else Instant.parse(json.getString("last_end_time"))
    }

    /** Invia un batch di attività. Ritorna la risposta {created, updated, merged}. */
    fun postRuns(runs: JSONArray): JSONObject =
        JSONObject(request("POST", "/api/ingest/runs", JSONObject().put("runs", runs).toString()))

    /** Istante del dato di salute più recente ricevuto da questa fonte (null = niente). */
    fun lastSyncData(source: String = SOURCE): Instant? {
        val json = JSONObject(request("GET", "/api/ingest/last-sync-data?source=$source", null))
        val times = mutableListOf<Instant>()
        if (!json.isNull("sleep")) times += Instant.parse(json.getString("sleep"))
        json.optJSONObject("metrics")?.let { m -> m.keys().forEach { k -> if (!m.isNull(k)) times += Instant.parse(m.getString(k)) } }
        // il dato più recente decide da dove ripartire: tutti i tipi si sincronizzano insieme, e una metrica rara
        // (es. il peso) non deve far rileggere settimane di frequenza cardiaca a ogni sincronizzazione
        return times.maxOrNull()
    }

    fun postSleep(sessions: JSONArray): JSONObject =
        JSONObject(request("POST", "/api/ingest/sleep", JSONObject().put("sessions", sessions).toString()))

    fun postMetrics(points: JSONArray): JSONObject =
        JSONObject(request("POST", "/api/ingest/metrics", JSONObject().put("source", SOURCE).put("points", points).toString()))

    // ---------- palestra (ponte con l'app dell'orologio) ----------

    fun gymTemplates(): JSONArray = JSONObject(request("GET", "/api/gym/templates", null)).getJSONArray("templates")
    fun gymActive(): JSONObject? = JSONObject(request("GET", "/api/gym/sessions/active", null)).optJSONObject("session")
    /** Solo id e revisione dell'allenamento in corso: ({id, rev} o id null). */
    fun gymActiveRev(): JSONObject = JSONObject(request("GET", "/api/gym/sessions/active/rev", null))
    /** Ultimi allenamenti completati, compatti (serie fatte e battito): lo storico dell'orologio. */
    fun gymHistory(): JSONArray = JSONObject(request("GET", "/api/gym/sessions/history?limit=15", null)).getJSONArray("sessions")
    fun putGymSession(id: String, doc: JSONObject): JSONObject = JSONObject(request("PUT", "/api/gym/sessions/$id", doc.toString()))
    /** FC massima impostata sul server: le zone dell'orologio sono le stesse della dashboard. */
    fun hrMax(): Int = JSONObject(request("GET", "/api/config", null)).optInt("hr_max", 190)

    private fun request(method: String, path: String, body: String?): String {
        val conn = URL(baseUrl + path).openConnection() as HttpURLConnection
        try {
            conn.requestMethod = method
            conn.connectTimeout = 10_000
            conn.readTimeout = 60_000
            conn.setRequestProperty("Authorization", "Bearer $token")
            conn.setRequestProperty("Accept", "application/json")
            if (body != null) {
                conn.doOutput = true
                conn.setRequestProperty("Content-Type", "application/json")
                conn.outputStream.use { it.write(body.toByteArray()) }
            }
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val text = stream?.bufferedReader()?.use { it.readText() } ?: ""
            if (code !in 200..299) throw ApiException(code, "HTTP $code: ${text.take(200)}")
            return text
        } catch (e: ApiException) {
            throw e
        } catch (e: Exception) {
            throw IOException(e.message ?: e.javaClass.simpleName, e)
        } finally {
            conn.disconnect()
        }
    }
}
