package io.github.andreadelorenzis.gymtracker

import android.content.Context
import kotlinx.coroutines.flow.MutableStateFlow
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/**
 * Watch data, in JSON files in the app storage: workouts work even without the phone.
 * - templates.json: programs received from the phone (the watch does not change them)
 * - sessions/<uuid>.json: workouts; "synced" = the latest version reached the phone
 * - hr/<uuid>.csv: heart rate during the workout (ms,bpm): summary chart and upload to the phone at the end
 *   of the workout. Deleted only when the server has saved the completed session (it stays here even after a crash)
 * - summary.json: the last finished workout, until the summary is closed
 * - history.json: history of the latest completed workouts (from the server, via the phone): opens even without the phone
 * - offer.json: workout in progress on the server that can be continued here (home → «Continue»)
 * - preferences: settings and targets changed on the watch (per program)
 */
class Store(context: Context) {
    private val dir = context.filesDir
    private val sessionsDir = File(dir, "sessions").apply { mkdirs() }
    private val hrDir = File(dir, "hr").apply { mkdirs() }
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
    fun saveTemplates(a: JSONArray) { write(File(dir, "templates.json"), a.toString()); bump() }

    // ---------- targets changed on the watch: {exercise key: [sets in the program format]} ----------

    fun overrides(templateId: Int): JSONObject =
        sp.getString("ov_$templateId", null)?.let { runCatching { JSONObject(it) }.getOrNull() } ?: JSONObject()

    fun saveOverrides(templateId: Int, o: JSONObject) {
        sp.edit().apply { if (o.length() == 0) remove("ov_$templateId") else putString("ov_$templateId", o.toString()) }.apply()
        bump()
    }

    /** Program with the watch targets: it is the one that starts with ▶. */
    fun effective(t: JSONObject): JSONObject = Plan.withOverrides(t, overrides(t.optInt("id")))

    // ---------- workouts ----------

    fun sessions(): List<JSONObject> = (sessionsDir.listFiles { f -> f.name.endsWith(".json") } ?: emptyArray())
        .mapNotNull { f -> runCatching { JSONObject(f.readText()) }.getOrNull() }
        .sortedByDescending { it.optString("started_at") }

    fun active(): JSONObject? = sessions().firstOrNull { it.optString("status") == "in_progress" }
    fun unsynced(): List<JSONObject> = sessions().filter { !it.optBoolean("synced") }

    /** Saves every change right away; the session goes back to "to send to the phone". */
    fun save(s: JSONObject) {
        s.put("synced", false)
        write(File(sessionsDir, "${s.getString("id")}.json"), s.toString())
        bump()
    }

    /** The latest version reached the phone (only if it did not change in the meantime). */
    fun markSynced(id: String, version: String) {
        val f = File(sessionsDir, "$id.json")
        if (!f.exists()) return
        val s = JSONObject(f.readText())
        if (Plan.sameVersion(JSONObject(version), s)) write(f, s.put("synced", true).toString())
    }

    // ---------- history ----------

    fun history(): List<JSONObject> = list("history.json")

    /** A history group from the phone: the first replaces what was there, the others are appended. */
    fun saveHistoryBatch(o: JSONObject) {
        val items = o.optJSONArray("items") ?: JSONArray()
        val keep = if (o.optInt("batch") == 0) emptyList() else history()
        val seen = keep.map { it.optString("id") }.toSet()
        val all = JSONArray()
        keep.forEach { all.put(it) }
        for (i in 0 until items.length()) items.getJSONObject(i).takeIf { it.optString("id") !in seen }?.let { all.put(it) }
        write(File(dir, "history.json"), all.toString())
        bump()
    }

    /** Revision confirmed by the server: not a change, the session does not go back to «to send». */
    fun setRev(id: String, rev: Int) {
        val f = File(sessionsDir, "$id.json")
        if (!f.exists()) return
        val s = JSONObject(f.readText())
        if (Plan.rev(s) >= rev) return
        write(f, s.put("rev", rev).toString())
        bump()
    }

    /** Session as it must be sent to the phone: with active duration, calories and (if completed) heart rate. */
    fun outgoing(s: JSONObject): JSONObject = s.optString("id").let { id -> Plan.outgoing(s, hr(id), calories(id)) }

    /** Session received from the phone (started from the dashboard): already on the server. */
    fun adopt(s: JSONObject) {
        write(File(sessionsDir, "${s.getString("id")}.json"), s.put("synced", true).toString())
        bump()
    }

    /**
     * Workout in progress on the server that is not on the watch (e.g. started from the dashboard): the home offers
     * «Continue». It is not adopted by itself: it is chosen from the watch.
     */
    fun offer(): JSONObject? = read("offer.json")?.let { runCatching { JSONObject(it) }.getOrNull() }
    fun saveOffer(s: JSONObject?) {
        val f = File(dir, "offer.json")
        if (s != null) write(f, s.toString()) else if (!f.delete()) return
        bump()
    }

    /** When «Continue» was tapped: the phone reply that arrives right after brings the updated version and is adopted. */
    var resumeAt: Long
        get() = sp.getLong("resume_at", 0)
        set(v) = sp.edit().putLong("resume_at", v).apply()

    fun delete(id: String) { File(sessionsDir, "$id.json").delete(); cleanupHr(); bump() }

    // ---------- heart rate and final summary ----------

    fun appendHr(sessionId: String, ms: Long, bpm: Int) = File(hrDir, "$sessionId.csv").appendText("$ms,$bpm\n")

    fun hr(sessionId: String): List<Pair<Long, Int>> = File(hrDir, "$sessionId.csv").takeIf { it.exists() }?.readLines()
        ?.mapNotNull { l -> l.split(",").takeIf { it.size == 2 }?.let { (a, b) -> a.toLongOrNull()?.let { t -> b.toIntOrNull()?.let { t to it } } } }
        ?: emptyList()

    /** Heart rate and calories stay as long as the session is on the watch (i.e. until the server has saved it). */
    private fun cleanupHr() {
        val keep = sessions().map { it.optString("id") }.toSet() + listOfNotNull(summary()?.optString("id"))
        hrDir.listFiles()?.filter { it.nameWithoutExtension !in keep }?.forEach { it.delete() }
        sp.all.keys.filter { it.startsWith("kcal_") && it.substringAfterLast('_') !in keep }
            .takeIf { it.isNotEmpty() }?.let { old -> sp.edit().apply { old.forEach { remove(it) } }.apply() }
    }

    // ---------- calories (from Health Services): total and base, to resume after a crash ----------

    /** Workout calories so far; null if the watch does not measure them. */
    fun calories(id: String): Double? = sp.getFloat("kcal_total_$id", -1f).takeIf { it >= 0 }?.toDouble()
    fun saveCalories(id: String, total: Double) { sp.edit().putFloat("kcal_total_$id", total.toFloat()).apply() }

    /** Calories already counted from a previous exercise (lost in a crash): added to the new one. */
    fun caloriesBase(id: String): Double = sp.getFloat("kcal_base_$id", 0f).toDouble()
    fun hasCaloriesBase(id: String): Boolean = sp.contains("kcal_base_$id")
    fun saveCaloriesBase(id: String, base: Double) { sp.edit().putFloat("kcal_base_$id", base.toFloat()).apply() }

    fun summary(): JSONObject? = read("summary.json")?.let { runCatching { JSONObject(it) }.getOrNull() }
    fun saveSummary(s: JSONObject) { write(File(dir, "summary.json"), s.toString()); bump() }

    /** Closes the summary; keeps only the heart rate of the workout in progress. */
    fun closeSummary() {
        File(dir, "summary.json").delete()
        cleanupHr()
        bump()
    }

    // ---------- settings (apply to all programs) ----------

    var vibrateOnSet: Boolean
        get() = sp.getBoolean("vibrate_set", true)
        set(v) { sp.edit().putBoolean("vibrate_set", v).apply(); bump() }

    var keepScreenOn: Boolean
        get() = sp.getBoolean("keep_screen", true)
        set(v) { sp.edit().putBoolean("keep_screen", v).apply(); bump() }

    /** Heart-rate threshold for the vibration alert; 0 = off. */
    var hrAlert: Int
        get() = sp.getInt("hr_alert", 0)
        set(v) { sp.edit().putInt("hr_alert", v).apply(); bump() }

    var info: String
        get() = sp.getString("info", "") ?: ""
        set(v) { sp.edit().putString("info", v).apply(); bump() }

    /** Dashboard max HR (comes from the phone): zone limits. */
    var hrMax: Int
        get() = sp.getInt("hr_max", 190)
        set(v) { if (v in 120..230) sp.edit().putInt("hr_max", v).apply() }

    var lastHello: Long
        get() = sp.getLong("last_hello", 0)
        set(v) = sp.edit().putLong("last_hello", v).apply()

    companion object {
        /** Changes at every data change: the UI observes it and redraws. */
        val version = MutableStateFlow(0)
        fun bump() { version.value++ }
    }
}
