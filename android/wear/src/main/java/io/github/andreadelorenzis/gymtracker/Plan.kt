package io.github.andreadelorenzis.gymtracker

import org.json.JSONArray
import org.json.JSONObject
import java.time.Instant
import java.util.UUID

/**
 * Logica della sessione, sugli stessi documenti JSON del server (SessionDoc di server/app/gym/schema.py) e con le
 * stesse regole della modalità allenamento della dashboard (server/web/nx/pages/workout.js):
 * - l'esercizio corrente è in "cur_ex", salvato anche sul server: chi riprende l'allenamento sull'altro dispositivo
 *   (dashboard ↔ orologio) riparte da lì; si va avanti solo con completeExercise;
 * - la riga di una serie modifica l'obiettivo, e anche il valore fatto se la serie è già completata;
 * - circuito (ogni blocco non a serie classiche, anche «superset»): gli esercizi del blocco si alternano, una serie a
 *   testa, e il giro N è la serie N di ognuno (conta la posizione della serie, non il campo "round"); dopo ogni serie
 *   tocca al prossimo esercizio del blocco, in giro, che ha ancora serie da fare;
 * - l'orologio non modifica i programmi: gli "obiettivi" cambiati sull'orologio (serie, ripetizioni, kg) restano qui,
 *   per programma ed esercizio, e valgono quando si avvia quel programma (withOverrides).
 * Nessuna dipendenza da Android: si testa sulla JVM.
 */
object Plan {
    fun newId(): String = UUID.randomUUID().toString()

    /** Sessione nuova (in corso) a partire da un programma del server, o vuota se template è null. */
    fun start(template: JSONObject?, now: Instant = Instant.now()): JSONObject {
        val exercises = JSONArray()
        val blocks = template?.optJSONArray("blocks") ?: JSONArray()
        for (bi in 0 until blocks.length()) {
            val b = blocks.getJSONObject(bi)
            val kind = b.optString("kind", "straight")
            val rounds = if (kind == "straight") 1 else b.optInt("rounds", 1).coerceAtLeast(1)
            val exs = b.getJSONArray("exercises")
            for (ei in 0 until exs.length()) {
                val e = exs.getJSONObject(ei)
                val sets = JSONArray()
                val tsets = e.getJSONArray("sets")
                for (r in 1..rounds) for (si in 0 until tsets.length()) {
                    val t = tsets.getJSONObject(si)
                    sets.put(JSONObject().put("id", newId()).put("round", r).put("set_type", t.optString("type", "normal"))
                        .put("status", "planned")
                        .putOpt("target_reps", t.nullable("reps"))
                        .putOpt("target_reps_max", t.nullable("reps_max"))
                        .putOpt("target_weight_kg", t.nullable("weight_kg"))
                        .putOpt("target_duration_s", t.nullable("duration_s"))
                        .putOpt("rest_s", t.nullable("rest_s") ?: e.nullable("rest_s")))
                }
                exercises.put(JSONObject().put("exercise_id", e.getString("exercise_id")).put("name", e.optString("name", e.getString("exercise_id")))
                    .put("block_index", bi).put("block_kind", kind).put("block_name", b.optString("name"))
                    .putOpt("rest_s", e.nullable("rest_s")).put("notes", e.optString("notes"))
                    .put("sets", sets))
            }
        }
        val s = JSONObject().put("id", newId()).put("name", template?.optString("name") ?: "Allenamento libero")
            .putOpt("template_id", template?.optInt("id")?.takeIf { it > 0 }).put("started_at", now.toString())
            .put("status", "in_progress").put("notes", "").put("source", "wear").put("exercises", exercises)
        initCur(s)
        return s
    }

    // ---------- accesso ----------

    fun exercises(s: JSONObject): JSONArray = s.getJSONArray("exercises")
    fun ex(s: JSONObject, i: Int): JSONObject = exercises(s).getJSONObject(i)
    fun sets(e: JSONObject): JSONArray = e.getJSONArray("sets")
    fun set(s: JSONObject, p: Pair<Int, Int>): JSONObject = sets(ex(s, p.first)).getJSONObject(p.second)
    private fun setList(e: JSONObject) = sets(e).let { a -> (0 until a.length()).map { a.getJSONObject(it) } }
    private fun planned(st: JSONObject) = st.optString("status", "planned") == "planned"
    fun grouped(e: JSONObject) = e.optString("block_kind", "straight") != "straight"

    /** Indice dell'esercizio corrente, o -1 se sono finiti tutti (o non ce ne sono). */
    fun cur(s: JSONObject): Int = s.optInt("cur_ex", -1).takeIf { it in 0 until exercises(s).length() } ?: -1

    private fun setCur(s: JSONObject, i: Int) { s.put("cur_ex", i) }

    fun initCur(s: JSONObject) {
        if (cur(s) >= 0) return
        setCur(s, (0 until exercises(s).length()).firstOrNull { i -> setList(ex(s, i)).any(::planned) } ?: -1)
    }

    /** Serie attiva dell'esercizio: la prima ancora da fare. */
    fun activeSet(e: JSONObject): Int = setList(e).indexOfFirst(::planned)

    /** Ordine delle serie: nei circuiti si alternano gli esercizi del blocco, la serie N di ognuno è il giro N. */
    fun queue(s: JSONObject): List<Pair<Int, Int>> {
        val n = exercises(s).length()
        val out = mutableListOf<Pair<Int, Int>>()
        for (b in (0 until n).map { ex(s, it).optInt("block_index") }.distinct()) {
            val idx = (0 until n).filter { ex(s, it).optInt("block_index") == b }
            if (!grouped(ex(s, idx.first()))) { idx.forEach { i -> setList(ex(s, i)).indices.forEach { j -> out += i to j } }; continue }
            val rounds = idx.maxOf { sets(ex(s, it)).length() }
            for (j in 0 until rounds) idx.forEach { i -> if (j < sets(ex(s, i)).length()) out += i to j }
        }
        return out
    }

    /** Dopo una serie di un circuito: il prossimo esercizio del blocco, in giro, che ha ancora serie da fare. */
    fun nextInCircuit(s: JSONObject, from: Int): Int {
        val idx = group(s, from)
        val p = idx.indexOf(from)
        for (k in 1..idx.size) { val i = idx[(p + k) % idx.size]; if (setList(ex(s, i)).any(::planned)) return i }
        return from
    }

    /** Giro del circuito dell'esercizio i: (giro in corso, giri totali). */
    fun giro(s: JSONObject, i: Int): Pair<Int, Int> {
        val idx = group(s, i)
        val total = idx.maxOf { sets(ex(s, it)).length() }
        val n = idx.minOf { k -> setList(ex(s, k)).count { !planned(it) } }
        return minOf(total, n + 1) to total
    }

    // ---------- valori delle serie ----------

    /** Serie a tempo (es. stretching): secondi al posto delle ripetizioni. */
    fun timed(st: JSONObject) = st.nullable("target_duration_s") != null && st.nullable("target_reps") == null && st.nullable("reps") == null

    /** Valore da mostrare: il fatto per le serie completate, altrimenti l'obiettivo. key = reps | weight_kg | duration_s */
    fun value(st: JSONObject, key: String): Double? {
        val v = if (st.optString("status") == "done") st.nullable(key) ?: st.nullable("target_$key") else st.nullable("target_$key")
        return (v as? Number)?.toDouble()
    }

    /** La riga modifica l'obiettivo; se la serie è già fatta, anche il valore fatto. */
    fun setValue(st: JSONObject, key: String, v: Double?) {
        val clean: Any = when {
            v == null -> JSONObject.NULL
            key == "weight_kg" -> Math.round(v.coerceAtLeast(0.0) * 100) / 100.0
            else -> Math.round(v.coerceAtLeast(0.0)).toInt()
        }
        st.put("target_$key", clean)
        if (st.optString("status") == "done") st.put(key, clean)
    }

    /** Stesso valore su tutte le serie ancora da fare dell'esercizio. */
    fun applyAll(e: JSONObject, key: String, v: Double?) = setList(e).filter(::planned).forEach { setValue(it, key, v) }

    // ---------- avanzamento ----------

    fun completeSet(s: JSONObject, exIndex: Int, setIndex: Int, now: Instant = Instant.now(), startedAt: Instant? = null) {
        val e = ex(s, exIndex)
        val st = sets(e).getJSONObject(setIndex)
        st.put("status", "done")
        st.put("reps", st.opt("target_reps") ?: JSONObject.NULL)
        st.put("weight_kg", st.opt("target_weight_kg") ?: JSONObject.NULL)
        st.nullable("target_duration_s")?.let { st.put("duration_s", it) }
        if (st.nullable("started_at") == null) st.put("started_at", (startedAt ?: now).toString())
        st.put("completed_at", now.toString())
        if (grouped(e)) setCur(s, nextInCircuit(s, exIndex))
    }

    fun reopenSet(st: JSONObject) {
        st.put("status", "planned").put("completed_at", JSONObject.NULL)
    }

    /** Esercizi dello stesso circuito (o solo l'esercizio, per le serie classiche). */
    private fun group(s: JSONObject, i: Int): List<Int> {
        val e = ex(s, i)
        return if (grouped(e)) (0 until exercises(s).length()).filter { ex(s, it).optInt("block_index") == e.optInt("block_index") } else listOf(i)
    }

    private fun lastDone(s: JSONObject, idx: List<Int>): Pair<Int, Int>? {
        var best: Pair<Int, Int>? = null
        var bestAt = ""
        for (i in idx) setList(ex(s, i)).forEachIndexed { j, st ->
            val at = st.optString("completed_at", "")
            if (st.optString("status") == "done" && at >= bestAt) { best = i to j; bestAt = at }
        }
        return best
    }

    /**
     * Annulla: riapre l'ultima serie fatta dell'esercizio corrente (o del suo blocco). Se non ce ne sono, torna
     * all'esercizio precedente: le serie saltate (es. «avanti» premuto per sbaglio) tornano da fare, altrimenti si
     * riapre la sua ultima serie fatta.
     */
    fun undoLast(s: JSONObject): Boolean {
        val c = cur(s)
        if (c >= 0) lastDone(s, group(s, c))?.let { p -> reopenSet(set(s, p)); setCur(s, p.first); return true }
        val first = if (c >= 0) group(s, c).min() else exercises(s).length()
        val prev = (first - 1 downTo 0).firstOrNull { setList(ex(s, it)).isNotEmpty() } ?: return false
        val idx = group(s, prev)
        val skipped = idx.flatMap { setList(ex(s, it)) }.filter { it.optString("status") == "skipped" }
        if (skipped.isNotEmpty()) {
            skipped.forEach { it.put("status", "planned") }
            setCur(s, queue(s).firstOrNull { (i, j) -> i in idx && planned(set(s, i to j)) }?.first ?: idx.min())
        } else {
            val p = lastDone(s, idx) ?: return false
            reopenSet(set(s, p)); setCur(s, p.first)
        }
        return true
    }

    /** Numero di serie dell'esercizio: aggiunge copiando l'ultima o toglie le ultime non ancora fatte. */
    fun setCount(e: JSONObject, n: Int) {
        val target = n.coerceIn(1, 30)
        while (sets(e).length() < target) addSet(e)
        while (sets(e).length() > target) {
            val j = setList(e).indexOfLast(::planned).takeIf { it >= 0 } ?: break
            removeSet(e, j)
        }
    }

    fun finished(e: JSONObject) = setList(e).let { it.isNotEmpty() && it.none(::planned) }

    // ---------- pausa (solo sull'orologio: il server conta la durata da inizio a fine) ----------

    fun paused(s: JSONObject) = s.optLong("paused_at", 0) > 0

    fun pause(s: JSONObject, nowMs: Long = System.currentTimeMillis()) { if (!paused(s)) s.put("paused_at", nowMs) }

    fun resumeWorkout(s: JSONObject, nowMs: Long = System.currentTimeMillis()) {
        if (!paused(s)) return
        s.put("paused_total_ms", s.optLong("paused_total_ms", 0) + (nowMs - s.getLong("paused_at"))).put("paused_at", 0)
    }

    /** Durata senza le pause. */
    fun elapsedMs(s: JSONObject, nowMs: Long = System.currentTimeMillis()): Long {
        val start = Instant.parse(s.getString("started_at")).toEpochMilli()
        val end = if (paused(s)) s.getLong("paused_at") else nowMs
        return (end - start - s.optLong("paused_total_ms", 0)).coerceAtLeast(0)
    }

    /** «Esercizio completato» (o «Blocco completato»): le serie non fatte diventano saltate e si passa al successivo. */
    fun completeExercise(s: JSONObject) {
        val c = cur(s).takeIf { it >= 0 } ?: return
        val e = ex(s, c)
        val n = exercises(s).length()
        val idx = if (grouped(e)) (0 until n).filter { ex(s, it).optInt("block_index") == e.optInt("block_index") } else listOf(c)
        idx.forEach { i -> setList(ex(s, i)).filter(::planned).forEach { it.put("status", "skipped") } }
        val last = idx.max()
        setCur(s, (last + 1 until n).firstOrNull { i -> setList(ex(s, i)).any(::planned) } ?: -1)
    }

    /** Torna a un esercizio già passato: le serie saltate tornano da fare. */
    fun resume(s: JSONObject, i: Int) {
        setList(ex(s, i)).filter { it.optString("status") == "skipped" }.forEach { it.put("status", "planned") }
        setCur(s, i)
    }

    // ---------- modifiche alla struttura ----------

    fun addSet(e: JSONObject) {
        val all = setList(e)
        val base = all.lastOrNull() ?: JSONObject()
        val n = JSONObject().put("id", newId()).put("round", 1).put("set_type", "normal").put("status", "planned")
        listOf("target_reps", "target_weight_kg", "target_duration_s", "rest_s").forEach { k -> base.nullable(k)?.let { n.put(k, it) } }
        if (base.nullable("target_reps") == null && base.nullable("target_duration_s") == null) n.put("target_reps", 10)
        sets(e).put(n)
    }

    fun removeSet(e: JSONObject, j: Int) { sets(e).remove(j) }

    // ---------- obiettivi locali (solo sull'orologio) ----------

    /** Chiave di ogni esercizio del programma, nell'ordine: id + occorrenza (lo stesso esercizio può comparire due volte). */
    fun exerciseKeys(template: JSONObject): List<String> {
        val seen = HashMap<String, Int>()
        val out = mutableListOf<String>()
        val blocks = template.optJSONArray("blocks") ?: JSONArray()
        for (bi in 0 until blocks.length()) {
            val exs = blocks.getJSONObject(bi).getJSONArray("exercises")
            for (ei in 0 until exs.length()) {
                val id = exs.getJSONObject(ei).optString("exercise_id")
                val n = seen.merge(id, 1, Int::plus)!! - 1
                out += "$id#$n"
            }
        }
        return out
    }

    /** Copia del programma con le serie cambiate sull'orologio; gli esercizi tolti dalla dashboard si ignorano. */
    fun withOverrides(template: JSONObject, overrides: JSONObject): JSONObject {
        val t = JSONObject(template.toString())
        val keys = exerciseKeys(t).iterator()
        val blocks = t.optJSONArray("blocks") ?: JSONArray()
        for (bi in 0 until blocks.length()) {
            val exs = blocks.getJSONObject(bi).getJSONArray("exercises")
            for (ei in 0 until exs.length()) overrides.optJSONArray(keys.next())?.takeIf { it.length() > 0 }?.let { exs.getJSONObject(ei).put("sets", JSONArray(it.toString())) }
        }
        return t
    }

    /** Bozza per modificare gli obiettivi: un esercizio per voce, un solo giro anche nei blocchi a giri. */
    fun draft(template: JSONObject): JSONObject {
        val t = JSONObject(template.toString())
        val blocks = t.optJSONArray("blocks") ?: JSONArray()
        for (bi in 0 until blocks.length()) blocks.getJSONObject(bi).put("rounds", 1)
        return start(t)
    }

    /** Serie di un esercizio della bozza nel formato del programma. */
    fun templateSets(e: JSONObject): JSONArray {
        val out = JSONArray()
        setList(e).forEach { st ->
            out.put(JSONObject().put("type", st.optString("set_type", "normal"))
                .putOpt("reps", st.nullable("target_reps")).putOpt("reps_max", st.nullable("target_reps_max"))
                .putOpt("weight_kg", st.nullable("target_weight_kg")).putOpt("duration_s", st.nullable("target_duration_s"))
                .putOpt("rest_s", st.nullable("rest_s")))
        }
        return out
    }

    // ---------- aggiornamenti dalla dashboard ----------

    /** Revisione del server su cui si basa la sessione (-1 se non la si conosce: iniziata qui e mai confermata). */
    fun rev(s: JSONObject): Int = if (s.isNull("rev")) -1 else s.optInt("rev", -1)

    /**
     * Sessione aggiornata dal server (es. una serie segnata nella dashboard) al posto di quella dell'orologio, che
     * non ha modifiche da inviare: tiene i campi solo locali (pausa) e l'esercizio corrente se il server non lo dice.
     */
    fun fromServer(local: JSONObject, server: JSONObject): JSONObject {
        val s = JSONObject(server.toString())
        s.remove("last"); s.remove("template_blocks")
        listOf("paused_at", "paused_total_ms").forEach { k -> if (local.has(k)) s.put(k, local.get(k)) }
        if (s.isNull("cur_ex") || !s.has("cur_ex")) s.put("cur_ex", local.optInt("cur_ex", -1))
        if (cur(s) < 0) { s.remove("cur_ex"); initCur(s) }
        return s
    }

    // ---------- fine e invio ----------

    fun finish(s: JSONObject, rpe: Int?, notes: String, now: Instant = Instant.now()) {
        s.put("status", "completed").put("ended_at", now.toString()).put("notes", notes)
        if (rpe != null) s.put("rpe", rpe.coerceIn(1, 10))
    }

    /** Documento da mandare al server (PUT /api/gym/sessions/{id}): senza i campi locali. */
    fun toServer(s: JSONObject): JSONObject {
        val doc = JSONObject(s.toString())
        listOf("id", "synced", "last", "template_blocks", "paused_at", "paused_total_ms").forEach { doc.remove(it) }
        val ex = doc.getJSONArray("exercises")
        for (i in 0 until ex.length()) listOf("name", "images", "muscles", "volume_kg").forEach { ex.getJSONObject(i).remove(it) }
        if (doc.isNull("template_id") || doc.optInt("template_id", 0) == 0) doc.remove("template_id")
        return doc
    }

    /** Campi aggiunti al momento dell'invio (non stanno nel JSON salvato della sessione). */
    val SENT_ONLY = listOf("hr", "active_s", "calories")

    /**
     * Versione da mandare al telefono: la sessione più durata senza pause e calorie; il battito ([[ms, bpm], ...])
     * solo a sessione completata, così durante l'allenamento i messaggi restano leggeri.
     */
    fun outgoing(s: JSONObject, hr: List<Pair<Long, Int>>, calories: Double?, nowMs: Long = System.currentTimeMillis()): JSONObject {
        val doc = JSONObject(s.toString())
        val end = if (s.optString("status") == "in_progress") nowMs
        else runCatching { Instant.parse(s.getString("ended_at")).toEpochMilli() }.getOrDefault(nowMs)
        doc.put("active_s", elapsedMs(s, end) / 1000)
        if (calories != null && calories > 0) doc.put("calories", Math.round(calories * 10) / 10.0)
        if (s.optString("status") == "completed" && hr.isNotEmpty()) {
            doc.put("hr", JSONArray().apply { hr.forEach { (t, b) -> put(JSONArray().put(t).put(b)) } })
        }
        return doc
    }

    /** Stessa versione della sessione? Si ignorano "synced" e i campi aggiunti all'invio. */
    fun sameVersion(a: JSONObject, b: JSONObject): Boolean {
        fun key(o: JSONObject) = JSONObject(o.toString()).apply { remove("synced"); SENT_ONLY.forEach { remove(it) } }.toString()
        return key(a) == key(b)
    }

    // ---------- testo ----------

    fun target(st: JSONObject): String {
        val bits = mutableListOf<String>()
        st.nullable("target_reps")?.let { r ->
            bits += st.nullable("target_reps_max")?.let { "$r-$it rip." } ?: "$r rip."
        }
        (st.nullable("target_weight_kg") as? Number)?.let { bits += "${fmt(it.toDouble())} kg" }
        st.nullable("target_duration_s")?.let { bits += "$it s" }
        return bits.joinToString(" × ").ifEmpty { "libera" }
    }

    fun fmt(v: Double): String = if (v % 1.0 == 0.0) v.toLong().toString() else "%.2f".format(v).trimEnd('0').trimEnd(',', '.')
}

/** Zone di frequenza cardiaca: stessi limiti della dashboard (50/60/70/80/90% della FC massima). */
object HrZones {
    private val FROM = doubleArrayOf(0.5, 0.6, 0.7, 0.8, 0.9)

    /** Zona 1-5 del battito; 0 sotto la zona 1. */
    fun of(bpm: Int, hrMax: Int): Int {
        val f = bpm.toDouble() / hrMax.coerceAtLeast(1)
        return FROM.indexOfLast { f >= it } + 1
    }

    /** Secondi in ogni zona (indice 0 = Z1); tra due punti si contano al massimo 30 s, come nella dashboard. */
    fun times(points: List<Pair<Long, Int>>, hrMax: Int): LongArray {
        val t = LongArray(5)
        for (i in 1 until points.size) {
            val dt = ((points[i].first - points[i - 1].first) / 1000).coerceIn(0, 30)
            t[(of(points[i].second, hrMax) - 1).coerceAtLeast(0)] += dt
        }
        return t
    }
}

/** Valore del campo, o null se manca o è JSON null. */
fun JSONObject.nullable(k: String): Any? = if (has(k) && !isNull(k)) get(k) else null
fun JSONObject.optIntOrNull(k: String): Int? = if (has(k) && !isNull(k)) optInt(k) else null
fun JSONObject.optDoubleOrNull(k: String): Double? = if (has(k) && !isNull(k)) optDouble(k).takeUnless { it.isNaN() } else null
