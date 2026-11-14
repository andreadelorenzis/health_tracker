package it.andrea.gymtracker

import android.content.Context
import kotlinx.coroutines.flow.MutableStateFlow
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/**
 * Dati dell'orologio, in file JSON nella memoria dell'app: l'allenamento funziona anche senza telefono.
 * - templates.json: programmi ricevuti dal telefono
 * - exercises.json: libreria esercizi compatta [{i: id, n: nome, c: categoria}]
 * - sessions/<uuid>.json: allenamenti; "synced" = l'ultima versione è arrivata al telefono
 */
class Store(context: Context) {
    private val dir = context.filesDir
    private val sessionsDir = File(dir, "sessions").apply { mkdirs() }
    private val sp = context.getSharedPreferences("gym", Context.MODE_PRIVATE)

    private fun read(name: String): String? = File(dir, name).takeIf { it.exists() }?.readText()
    private fun write(file: File, text: String) {
        val tmp = File(file.parentFile, file.name + ".tmp")
        tmp.writeText(text)
        if (!tmp.renameTo(file)) { file.delete(); tmp.renameTo(file) }
    }

    private fun list(name: String): List<JSONObject> =
        read(name)?.let { t -> runCatching { JSONArray(t) }.getOrNull() }?.let { a -> (0 until a.length()).map { a.getJSONObject(it) } } ?: emptyList()

    fun templates(): List<JSONObject> = list("templates.json")
    fun template(id: Int?): JSONObject? = id?.let { i -> templates().firstOrNull { it.optInt("id") == i } }
    fun saveTemplates(a: JSONArray) = write(File(dir, "templates.json"), a.toString())

    /** Aggiunge o sostituisce un programma (dopo «Salva programma»). */
    fun putTemplate(t: JSONObject) {
        val all = templates().filter { it.optInt("id") != t.optInt("id") } + t
        saveTemplates(JSONArray(all.sortedBy { it.optString("name").lowercase() }))
    }

    fun exercises(): List<JSONObject> = list("exercises.json")
    fun saveExercises(a: JSONArray) = write(File(dir, "exercises.json"), a.toString())

    fun sessions(): List<JSONObject> = (sessionsDir.listFiles { f -> f.name.endsWith(".json") } ?: emptyArray())
        .mapNotNull { f -> runCatching { JSONObject(f.readText()) }.getOrNull() }
        .sortedByDescending { it.optString("started_at") }

    fun active(): JSONObject? = sessions().firstOrNull { it.optString("status") == "in_progress" }
    fun unsynced(): List<JSONObject> = sessions().filter { !it.optBoolean("synced") }

    /** Salva subito ogni modifica; la sessione torna "da inviare al telefono". */
    fun save(s: JSONObject) {
        s.put("synced", false)
        write(File(sessionsDir, "${s.getString("id")}.json"), s.toString())
        bump()
    }

    /** L'ultima versione è arrivata al telefono (solo se nel frattempo non è cambiata). */
    fun markSynced(id: String, version: String) {
        val f = File(sessionsDir, "$id.json")
        if (!f.exists()) return
        val s = JSONObject(f.readText())
        val sent = JSONObject(version).apply { remove("synced") }.toString()
        val now = JSONObject(s.toString()).apply { remove("synced") }.toString()
        if (sent == now) write(f, s.put("synced", true).toString())
    }

    /** Sessione arrivata dal telefono (iniziata dalla dashboard): già sul server. */
    fun adopt(s: JSONObject) {
        write(File(sessionsDir, "${s.getString("id")}.json"), s.put("synced", true).toString())
        bump()
    }

    fun delete(id: String) { File(sessionsDir, "$id.json").delete(); bump() }

    /** Esercizi usati di recente: prima quelli dei programmi e degli allenamenti, per la scelta veloce. */
    fun recentExercises(): List<Pair<String, String>> {
        val seen = LinkedHashMap<String, String>()
        sessions().forEach { s ->
            val ex = s.optJSONArray("exercises") ?: return@forEach
            for (i in 0 until ex.length()) ex.getJSONObject(i).let { seen.putIfAbsent(it.optString("exercise_id"), it.optString("name")) }
        }
        templates().forEach { t ->
            val blocks = t.optJSONArray("blocks") ?: return@forEach
            for (b in 0 until blocks.length()) {
                val exs = blocks.getJSONObject(b).getJSONArray("exercises")
                for (i in 0 until exs.length()) exs.getJSONObject(i).let { seen.putIfAbsent(it.optString("exercise_id"), it.optString("name")) }
            }
        }
        return seen.entries.filter { it.key.isNotBlank() }.map { it.key to it.value.ifBlank { it.key } }
    }

    fun search(q: String, limit: Int = 30): List<JSONObject> {
        val words = q.lowercase().split(" ").filter { it.isNotBlank() }
        if (words.isEmpty()) return emptyList()
        return exercises().filter { e -> val name = (e.optString("n") + " " + e.optString("i")).lowercase(); words.all { it in name } }.take(limit)
    }

    var info: String
        get() = sp.getString("info", "") ?: ""
        set(v) { sp.edit().putString("info", v).apply(); bump() }

    var lastHello: Long
        get() = sp.getLong("last_hello", 0)
        set(v) = sp.edit().putLong("last_hello", v).apply()

    companion object {
        /** Cambia a ogni modifica dei dati: la UI la osserva e si ridisegna. */
        val version = MutableStateFlow(0)
        fun bump() { version.value++ }
    }
}
