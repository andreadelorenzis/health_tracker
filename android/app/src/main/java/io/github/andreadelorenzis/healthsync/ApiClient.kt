package io.github.andreadelorenzis.healthsync

import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.time.Instant

class ApiException(val code: Int, message: String) : Exception(message)

/** Minimal HTTP client for the FastAPI server (no external libraries). */
class ApiClient(private val baseUrl: String, private val token: String) {

    /** End of the last activity the server received from this source (null = none). */
    fun lastSync(source: String = SOURCE): Instant? {
        val json = JSONObject(request("GET", "/api/ingest/last-sync?source=$source", null))
        return if (json.isNull("last_end_time")) null else Instant.parse(json.getString("last_end_time"))
    }

    /** Sends a batch of activities. Returns the response {created, updated, merged}. */
    fun postRuns(runs: JSONArray): JSONObject =
        JSONObject(request("POST", "/api/ingest/runs", JSONObject().put("runs", runs).toString()))

    /** Instant of the most recent health data point received from this source (null = none). */
    fun lastSyncData(source: String = SOURCE): Instant? {
        val json = JSONObject(request("GET", "/api/ingest/last-sync-data?source=$source", null))
        val times = mutableListOf<Instant>()
        if (!json.isNull("sleep")) times += Instant.parse(json.getString("sleep"))
        json.optJSONObject("metrics")?.let { m -> m.keys().forEach { k -> if (!m.isNull(k)) times += Instant.parse(m.getString(k)) } }
        // the most recent data point decides where to restart: all types sync together, and a rare metric
        // (e.g. weight) must not cause weeks of heart rate to be re-read at every sync
        return times.maxOrNull()
    }

    fun postSleep(sessions: JSONArray): JSONObject =
        JSONObject(request("POST", "/api/ingest/sleep", JSONObject().put("sessions", sessions).toString()))

    fun postMetrics(points: JSONArray): JSONObject =
        JSONObject(request("POST", "/api/ingest/metrics", JSONObject().put("source", SOURCE).put("points", points).toString()))

    // ---------- gym (bridge to the watch app) ----------

    fun gymTemplates(): JSONArray = JSONObject(request("GET", "/api/gym/templates", null)).getJSONArray("templates")
    fun gymActive(): JSONObject? = JSONObject(request("GET", "/api/gym/sessions/active", null)).optJSONObject("session")
    /** Only id and revision of the workout in progress: ({id, rev} or id null). */
    fun gymActiveRev(): JSONObject = JSONObject(request("GET", "/api/gym/sessions/active/rev", null))
    /** Latest completed workouts, compact (sets done and heart rate): the watch history. */
    fun gymHistory(): JSONArray = JSONObject(request("GET", "/api/gym/sessions/history?limit=15", null)).getJSONArray("sessions")
    fun putGymSession(id: String, doc: JSONObject): JSONObject = JSONObject(request("PUT", "/api/gym/sessions/$id", doc.toString()))
    /** Max HR set on the server: the watch zones are the same as the dashboard ones. */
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
