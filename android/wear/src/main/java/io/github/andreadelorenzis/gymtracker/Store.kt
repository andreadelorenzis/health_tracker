package io.github.andreadelorenzis.gymtracker

import android.content.Context
import kotlinx.coroutines.flow.MutableStateFlow
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/**
 * Dati dell'orologio, in file JSON nella memoria dell'app: l'allenamento funziona anche senza telefono.
 * - templates.json: programmi ricevuti dal telefono (l'orologio non li modifica)
 * - sessions/<uuid>.json: allenamenti; "synced" = l'ultima versione è arrivata al telefono
 * - hr/<uuid>.csv: battito durante l'allenamento (ms,bpm): grafico del riepilogo e invio al telefono a fine
 *   allenamento. Si cancella solo quando il server ha salvato la sessione completata (anche dopo un crash resta qui)
 * - summary.json: l'ultimo allenamento terminato, finché non si chiude il riepilogo
 * - history.json: storico degli ultimi allenamenti completati (dal server, via telefono): si apre anche senza telefono
 * - offer.json: allenamento in corso sul server da poter continuare qui (home → «Continua»)
 * - preferenze: impostazioni e obiettivi cambiati sull'orologio (per programma)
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

    // ---------- obiettivi cambiati sull'orologio: {chiave esercizio: [serie nel formato del programma]} ----------

    fun overrides(templateId: Int): JSONObject =
        sp.getString("ov_$templateId", null)?.let { runCatching { JSONObject(it) }.getOrNull() } ?: JSONObject()

    fun saveOverrides(templateId: Int, o: JSONObject) {
        sp.edit().apply { if (o.length() == 0) remove("ov_$templateId") else putString("ov_$templateId", o.toString()) }.apply()
        bump()
    }

    /** Programma con gli obiettivi dell'orologio: è quello che parte con ▶. */
    fun effective(t: JSONObject): JSONObject = Plan.withOverrides(t, overrides(t.optInt("id")))

    // ---------- allenamenti ----------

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
        if (Plan.sameVersion(JSONObject(version), s)) write(f, s.put("synced", true).toString())
    }

    // ---------- storico ----------

    fun history(): List<JSONObject> = list("history.json")

    /** Un gruppo dello storico dal telefono: il primo sostituisce quello che c'era, gli altri si aggiungono in coda. */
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

    /** Revisione confermata dal server: non è una modifica, la sessione non torna «da inviare». */
    fun setRev(id: String, rev: Int) {
        val f = File(sessionsDir, "$id.json")
        if (!f.exists()) return
        val s = JSONObject(f.readText())
        if (Plan.rev(s) >= rev) return
        write(f, s.put("rev", rev).toString())
        bump()
    }

    /** Sessione come va mandata al telefono: con durata attiva, calorie e (se completata) battito. */
    fun outgoing(s: JSONObject): JSONObject = s.optString("id").let { id -> Plan.outgoing(s, hr(id), calories(id)) }

    /** Sessione arrivata dal telefono (iniziata dalla dashboard): già sul server. */
    fun adopt(s: JSONObject) {
        write(File(sessionsDir, "${s.getString("id")}.json"), s.put("synced", true).toString())
        bump()
    }

    /**
     * Allenamento in corso sul server che sull'orologio non c'è (es. iniziato dalla dashboard): la home propone
     * «Continua». Non si adotta da solo: si sceglie dall'orologio.
     */
    fun offer(): JSONObject? = read("offer.json")?.let { runCatching { JSONObject(it) }.getOrNull() }
    fun saveOffer(s: JSONObject?) {
        val f = File(dir, "offer.json")
        if (s != null) write(f, s.toString()) else if (!f.delete()) return
        bump()
    }

    /** Quando si è toccato «Continua»: la risposta del telefono che arriva subito dopo porta la versione aggiornata e si adotta. */
    var resumeAt: Long
        get() = sp.getLong("resume_at", 0)
        set(v) = sp.edit().putLong("resume_at", v).apply()

    fun delete(id: String) { File(sessionsDir, "$id.json").delete(); cleanupHr(); bump() }

    // ---------- battito e riepilogo finale ----------

    fun appendHr(sessionId: String, ms: Long, bpm: Int) = File(hrDir, "$sessionId.csv").appendText("$ms,$bpm\n")

    fun hr(sessionId: String): List<Pair<Long, Int>> = File(hrDir, "$sessionId.csv").takeIf { it.exists() }?.readLines()
        ?.mapNotNull { l -> l.split(",").takeIf { it.size == 2 }?.let { (a, b) -> a.toLongOrNull()?.let { t -> b.toIntOrNull()?.let { t to it } } } }
        ?: emptyList()

    /** Battito e calorie restano finché la sessione è sull'orologio (cioè finché il server non l'ha salvata). */
    private fun cleanupHr() {
        val keep = sessions().map { it.optString("id") }.toSet() + listOfNotNull(summary()?.optString("id"))
        hrDir.listFiles()?.filter { it.nameWithoutExtension !in keep }?.forEach { it.delete() }
        sp.all.keys.filter { it.startsWith("kcal_") && it.substringAfterLast('_') !in keep }
            .takeIf { it.isNotEmpty() }?.let { old -> sp.edit().apply { old.forEach { remove(it) } }.apply() }
    }

    // ---------- calorie (da Health Services): totale e base, per riprendere dopo un crash ----------

    /** Calorie dell'allenamento finora; null se l'orologio non le misura. */
    fun calories(id: String): Double? = sp.getFloat("kcal_total_$id", -1f).takeIf { it >= 0 }?.toDouble()
    fun saveCalories(id: String, total: Double) { sp.edit().putFloat("kcal_total_$id", total.toFloat()).apply() }

    /** Calorie già contate da un esercizio precedente (perso con un crash): si sommano a quello nuovo. */
    fun caloriesBase(id: String): Double = sp.getFloat("kcal_base_$id", 0f).toDouble()
    fun hasCaloriesBase(id: String): Boolean = sp.contains("kcal_base_$id")
    fun saveCaloriesBase(id: String, base: Double) { sp.edit().putFloat("kcal_base_$id", base.toFloat()).apply() }

    fun summary(): JSONObject? = read("summary.json")?.let { runCatching { JSONObject(it) }.getOrNull() }
    fun saveSummary(s: JSONObject) { write(File(dir, "summary.json"), s.toString()); bump() }

    /** Chiude il riepilogo; tiene solo il battito dell'allenamento in corso. */
    fun closeSummary() {
        File(dir, "summary.json").delete()
        cleanupHr()
        bump()
    }

    // ---------- impostazioni (valgono per tutti i programmi) ----------

    var vibrateOnSet: Boolean
        get() = sp.getBoolean("vibrate_set", true)
        set(v) { sp.edit().putBoolean("vibrate_set", v).apply(); bump() }

    var keepScreenOn: Boolean
        get() = sp.getBoolean("keep_screen", true)
        set(v) { sp.edit().putBoolean("keep_screen", v).apply(); bump() }

    /** Soglia di battito per l'avviso con vibrazione; 0 = spento. */
    var hrAlert: Int
        get() = sp.getInt("hr_alert", 0)
        set(v) { sp.edit().putInt("hr_alert", v).apply(); bump() }

    var info: String
        get() = sp.getString("info", "") ?: ""
        set(v) { sp.edit().putString("info", v).apply(); bump() }

    /** FC massima della dashboard (arriva dal telefono): limiti delle zone. */
    var hrMax: Int
        get() = sp.getInt("hr_max", 190)
        set(v) { if (v in 120..230) sp.edit().putInt("hr_max", v).apply() }

    var lastHello: Long
        get() = sp.getLong("last_hello", 0)
        set(v) = sp.edit().putLong("last_hello", v).apply()

    companion object {
        /** Cambia a ogni modifica dei dati: la UI la osserva e si ridisegna. */
        val version = MutableStateFlow(0)
        fun bump() { version.value++ }
    }
}
