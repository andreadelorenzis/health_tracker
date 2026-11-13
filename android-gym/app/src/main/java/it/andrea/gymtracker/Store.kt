package it.andrea.gymtracker

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

class Prefs(context: Context) {
    private val sp = context.getSharedPreferences("gym", Context.MODE_PRIVATE)
    var serverUrl: String
        get() = sp.getString("server_url", "") ?: ""
        set(v) = sp.edit().putString("server_url", v.trim().trimEnd('/')).apply()
    var token: String
        get() = sp.getString("token", "") ?: ""
        set(v) = sp.edit().putString("token", v.trim()).apply()
    val status: String get() = sp.getString("status", "Mai sincronizzato") ?: ""
    fun setStatus(s: String) = sp.edit().putString("status", s).apply()
}

/**
 * Dati locali, in file JSON nella memoria dell'app: funziona tutto anche senza rete.
 * - templates.json: workout scaricati dal server
 * - exercises.json: libreria esercizi (id, nome, muscoli)
 * - sessions/<uuid>.json: allenamenti; "synced" = già caricato sul server
 * - images/<id>_<n>.jpg: immagini degli esercizi in cache
 */
class Store(context: Context) {
    private val dir = context.filesDir
    private val sessionsDir = File(dir, "sessions").apply { mkdirs() }
    val imagesDir = File(dir, "images").apply { mkdirs() }

    private fun read(name: String): String? = File(dir, name).takeIf { it.exists() }?.readText()
    private fun write(name: String, text: String) {
        val tmp = File(dir, "$name.tmp")
        tmp.writeText(text)
        tmp.renameTo(File(dir, name))
    }

    fun templates(): List<JSONObject> = read("templates.json")?.let { t -> JSONArray(t).let { a -> (0 until a.length()).map { a.getJSONObject(it) } } } ?: emptyList()
    fun saveTemplates(a: JSONArray) = write("templates.json", a.toString())
    fun exercises(): List<JSONObject> = read("exercises.json")?.let { t -> JSONArray(t).let { a -> (0 until a.length()).map { a.getJSONObject(it) } } } ?: emptyList()
    fun saveExercises(a: JSONArray) = write("exercises.json", a.toString())

    fun sessions(): List<JSONObject> = (sessionsDir.listFiles() ?: emptyArray())
        .mapNotNull { f -> runCatching { JSONObject(f.readText()) }.getOrNull() }
        .sortedByDescending { it.optString("started_at") }

    fun active(): JSONObject? = sessions().firstOrNull { it.optString("status") == "in_progress" }

    /** Salva subito ogni modifica; la sessione torna "da sincronizzare". */
    fun save(s: JSONObject) {
        s.put("synced", false)
        val f = File(sessionsDir, "${s.getString("id")}.json")
        val tmp = File(sessionsDir, "${s.getString("id")}.tmp")
        tmp.writeText(s.toString())
        tmp.renameTo(f)
    }

    fun markSynced(id: String) {
        val f = File(sessionsDir, "$id.json")
        if (f.exists()) f.writeText(JSONObject(f.readText()).put("synced", true).toString())
    }

    fun delete(id: String) = File(sessionsDir, "$id.json").delete()
    fun image(id: String, n: Int = 0) = File(imagesDir, "${id.replace(Regex("[^A-Za-z0-9_-]"), "_")}_$n.jpg")
}

class ApiException(val code: Int, message: String) : Exception(message)

/** Client HTTP minimale verso il server (stesse API della dashboard). */
class Api(private val baseUrl: String, private val token: String) {
    fun templates(): JSONArray = JSONObject(text("GET", "/api/gym/templates")).getJSONArray("templates")
    fun exercises(): JSONArray = JSONObject(text("GET", "/api/gym/exercises?limit=1000")).getJSONArray("exercises")
    fun putSession(id: String, doc: JSONObject): JSONObject = JSONObject(text("PUT", "/api/gym/sessions/$id", doc.toString()))
    fun image(id: String, n: Int): ByteArray = bytes("/api/gym/exercises/${java.net.URLEncoder.encode(id, "UTF-8")}/image/$n")
    fun ping(): Boolean = JSONObject(text("GET", "/api/config")).has("timezone")

    private fun open(method: String, path: String): HttpURLConnection =
        (URL(baseUrl + path).openConnection() as HttpURLConnection).apply {
            requestMethod = method
            connectTimeout = 8_000
            readTimeout = 60_000
            setRequestProperty("Authorization", "Bearer $token")
            setRequestProperty("Accept", "application/json")
        }

    private fun text(method: String, path: String, body: String? = null): String {
        val c = open(method, path)
        try {
            if (body != null) {
                c.doOutput = true
                c.setRequestProperty("Content-Type", "application/json")
                c.outputStream.use { it.write(body.toByteArray()) }
            }
            val code = c.responseCode
            val t = (if (code in 200..299) c.inputStream else c.errorStream)?.bufferedReader()?.use { it.readText() } ?: ""
            if (code !in 200..299) throw ApiException(code, "HTTP $code: ${t.take(200)}")
            return t
        } catch (e: ApiException) {
            throw e
        } catch (e: Exception) {
            throw IOException(e.message ?: e.javaClass.simpleName, e)
        } finally {
            c.disconnect()
        }
    }

    private fun bytes(path: String): ByteArray {
        val c = open("GET", path)
        try {
            if (c.responseCode != 200) throw ApiException(c.responseCode, "HTTP ${c.responseCode}")
            return c.inputStream.use { it.readBytes() }
        } catch (e: ApiException) {
            throw e
        } catch (e: Exception) {
            throw IOException(e.message ?: e.javaClass.simpleName, e)
        } finally {
            c.disconnect()
        }
    }
}
