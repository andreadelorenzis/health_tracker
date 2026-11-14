package it.andrea.gymtracker

import org.json.JSONArray
import org.json.JSONObject
import java.time.Instant
import java.util.UUID

/**
 * Logica della sessione, sugli stessi documenti JSON del server (SessionDoc di server/app/gym/schema.py) e con le
 * stesse regole della modalità allenamento della dashboard (server/web/workout.js):
 * - l'esercizio corrente è in "cur_ex" (campo locale, il server lo ignora); si va avanti solo con completeExercise;
 * - la riga di una serie modifica l'obiettivo, e anche il valore fatto se la serie è già completata;
 * - nei blocchi a giri (superserie, circuiti) dopo ogni serie si passa all'esercizio successivo del blocco;
 * - la sessione è "modificata" se la sua struttura è diversa da quella del programma di partenza.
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

    /** Ordine delle serie: nei blocchi a giri si alternano gli esercizi del blocco. */
    fun queue(s: JSONObject): List<Pair<Int, Int>> {
        val n = exercises(s).length()
        val out = mutableListOf<Pair<Int, Int>>()
        for (b in (0 until n).map { ex(s, it).optInt("block_index") }.distinct()) {
            val idx = (0 until n).filter { ex(s, it).optInt("block_index") == b }
            val rounds = idx.maxOf { i -> setList(ex(s, i)).maxOfOrNull { it.optInt("round", 1) } ?: 1 }
            for (r in 1..rounds) idx.forEach { i ->
                setList(ex(s, i)).forEachIndexed { j, st -> if (st.optInt("round", 1) == r) out += i to j }
            }
        }
        return out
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
        if (grouped(e)) {
            val b = e.optInt("block_index")
            queue(s).firstOrNull { (i, j) -> ex(s, i).optInt("block_index") == b && planned(set(s, i to j)) }?.let { setCur(s, it.first) }
        }
    }

    fun reopenSet(st: JSONObject) {
        st.put("status", "planned").put("completed_at", JSONObject.NULL)
    }

    /** Annulla l'ultima serie completata (in tutto l'allenamento) e torna al suo esercizio. */
    fun undoLast(s: JSONObject): Boolean {
        var best: Pair<Int, Int>? = null
        var bestAt = ""
        for (i in 0 until exercises(s).length()) setList(ex(s, i)).forEachIndexed { j, st ->
            val at = st.optString("completed_at", "")
            if (st.optString("status") == "done" && at >= bestAt) { best = i to j; bestAt = at }
        }
        val p = best ?: return false
        reopenSet(set(s, p))
        setCur(s, p.first)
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

    /** Stesso valore sulle serie da fare a partire da [from] (la serie attiva e le successive). */
    fun applyFrom(e: JSONObject, from: Int, key: String, v: Double?) =
        setList(e).forEachIndexed { j, st -> if (j >= from && planned(st)) setValue(st, key, v) }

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
        val n = JSONObject().put("id", newId()).put("round", base.optInt("round", 1)).put("set_type", "normal").put("status", "planned")
        listOf("target_reps", "target_weight_kg", "target_duration_s", "rest_s").forEach { k -> base.nullable(k)?.let { n.put(k, it) } }
        if (base.nullable("target_reps") == null && base.nullable("target_duration_s") == null) n.put("target_reps", 10)
        sets(e).put(n)
    }

    fun removeSet(e: JSONObject, j: Int) { sets(e).remove(j) }

    fun moveSet(e: JSONObject, from: Int, to: Int) {
        val items = setList(e).toMutableList()
        if (from !in items.indices || to !in items.indices) return
        items.add(to, items.removeAt(from))
        replace(sets(e), items)
    }

    /** Esercizio nuovo: dopo il corrente nello stesso blocco (serie classiche), in un blocco nuovo dopo una superserie,
     *  oppure in fondo se l'allenamento è finito o vuoto. Se non c'era un esercizio corrente, diventa il corrente. */
    fun addExercise(s: JSONObject, id: String, name: String, timed: Boolean): Int {
        val list = (0 until exercises(s).length()).map { ex(s, it) }.toMutableList()
        val sets = JSONArray()
        repeat(if (timed) 2 else 3) {
            sets.put(JSONObject().put("id", newId()).put("round", 1).put("set_type", "normal").put("status", "planned")
                .apply { if (timed) put("target_duration_s", 30) else put("target_reps", 10) })
        }
        val item = JSONObject().put("exercise_id", id).put("name", name).put("block_kind", "straight").put("block_name", "").put("notes", "").put("sets", sets)
        val c = cur(s)
        val at: Int
        if (c >= 0 && !grouped(list[c])) {
            at = c + 1; item.put("block_index", list[c].optInt("block_index")).put("block_name", list[c].optString("block_name"))
        } else if (c >= 0) {
            val b = list[c].optInt("block_index")
            at = list.indexOfLast { it.optInt("block_index") == b } + 1; item.put("block_index", Int.MAX_VALUE)
        } else {
            at = list.size
            val last = list.lastOrNull()
            item.put("block_index", if (last != null && !grouped(last)) last.optInt("block_index") else Int.MAX_VALUE)
        }
        list.add(at, item)
        replace(exercises(s), list)
        renumber(s)
        if (c < 0) setCur(s, at)
        return at
    }

    fun removeExercise(s: JSONObject, i: Int) {
        val list = (0 until exercises(s).length()).map { ex(s, it) }.toMutableList()
        val c = cur(s)
        list.removeAt(i)
        replace(exercises(s), list)
        renumber(s)
        when {
            c > i -> setCur(s, c - 1)
            c == i -> setCur(s, (i until list.size).firstOrNull { k -> setList(list[k]).any(::planned) } ?: -1)
        }
    }

    /** Blocchi numerati di nuovo 0, 1, 2… nell'ordine in cui compaiono. */
    private fun renumber(s: JSONObject) {
        var n = -1
        var prev: Int? = null
        for (i in 0 until exercises(s).length()) {
            val e = ex(s, i)
            val b = e.optInt("block_index")
            if (b != prev) { n++; prev = b }
            e.put("block_index", n)
        }
    }

    // ---------- confronto con il programma ----------

    private fun num(v: Any?): String = (v as? Number)?.toDouble()?.let { if (it % 1.0 == 0.0) it.toLong().toString() else it.toString() } ?: "-"

    /** Struttura della sessione: blocchi, esercizi e serie del primo giro (tipo, ripetizioni, kg, secondi). */
    fun structure(s: JSONObject): String {
        val out = StringBuilder()
        var prev: Int? = null
        for (i in 0 until exercises(s).length()) {
            val e = ex(s, i)
            if (e.optInt("block_index") != prev) { out.append("|B:").append(e.optString("block_kind", "straight")); prev = e.optInt("block_index") }
            out.append(";E:").append(e.optString("exercise_id"))
            setList(e).filter { it.optInt("round", 1) == 1 }.forEach { st ->
                out.append(",").append(st.optString("set_type", "normal")).append("/")
                    .append(num(st.nullable("reps") ?: st.nullable("target_reps"))).append("/")
                    .append(num(st.nullable("weight_kg") ?: st.nullable("target_weight_kg"))).append("/")
                    .append(num(st.nullable("duration_s") ?: st.nullable("target_duration_s")))
            }
        }
        return out.toString()
    }

    /** Struttura di un programma, nello stesso formato di structure(). */
    fun templateStructure(t: JSONObject): String {
        val out = StringBuilder()
        val blocks = t.optJSONArray("blocks") ?: JSONArray()
        for (bi in 0 until blocks.length()) {
            val b = blocks.getJSONObject(bi)
            out.append("|B:").append(b.optString("kind", "straight"))
            val exs = b.getJSONArray("exercises")
            for (ei in 0 until exs.length()) {
                val e = exs.getJSONObject(ei)
                out.append(";E:").append(e.optString("exercise_id"))
                val ts = e.getJSONArray("sets")
                for (si in 0 until ts.length()) {
                    val st = ts.getJSONObject(si)
                    out.append(",").append(st.optString("type", "normal")).append("/").append(num(st.nullable("reps"))).append("/")
                        .append(num(st.nullable("weight_kg"))).append("/").append(num(st.nullable("duration_s")))
                }
            }
        }
        return out.toString()
    }

    /** true se c'è qualcosa da salvare nel programma (per un allenamento libero: se ha almeno un esercizio). */
    fun modified(s: JSONObject, template: JSONObject?): Boolean =
        if (template == null) exercises(s).length() > 0 else structure(s) != templateStructure(template)

    // ---------- fine e invio ----------

    fun finish(s: JSONObject, rpe: Int?, notes: String, now: Instant = Instant.now()) {
        s.put("status", "completed").put("ended_at", now.toString()).put("notes", notes)
        if (rpe != null) s.put("rpe", rpe.coerceIn(1, 10))
    }

    /** Documento da mandare al server (PUT /api/gym/sessions/{id}): senza i campi locali. */
    fun toServer(s: JSONObject): JSONObject {
        val doc = JSONObject(s.toString())
        listOf("id", "synced", "cur_ex", "save_template_rev", "save_template_name", "last", "template_blocks", "paused_at", "paused_total_ms").forEach { doc.remove(it) }
        val ex = doc.getJSONArray("exercises")
        for (i in 0 until ex.length()) listOf("name", "images", "muscles", "volume_kg").forEach { ex.getJSONObject(i).remove(it) }
        if (doc.isNull("template_id") || doc.optInt("template_id", 0) == 0) doc.remove("template_id")
        return doc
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

    private fun replace(arr: JSONArray, items: List<Any>) {
        while (arr.length() > 0) arr.remove(0)
        items.forEach { arr.put(it) }
    }
}

/** Valore del campo, o null se manca o è JSON null. */
fun JSONObject.nullable(k: String): Any? = if (has(k) && !isNull(k)) get(k) else null
fun JSONObject.optIntOrNull(k: String): Int? = if (has(k) && !isNull(k)) optInt(k) else null
fun JSONObject.optDoubleOrNull(k: String): Double? = if (has(k) && !isNull(k)) optDouble(k).takeUnless { it.isNaN() } else null
