package it.andrea.gymtracker

import org.json.JSONArray
import org.json.JSONObject
import java.time.Instant
import java.util.UUID

/**
 * Logica della sessione, sugli stessi documenti JSON del server (SessionDoc di server/app/gym/schema.py):
 * pianificazione dal workout, ordine delle serie, modifiche. Nessuna dipendenza da Android: si testa sulla JVM.
 */
object Plan {
    fun newId(): String = UUID.randomUUID().toString()

    /** Sessione nuova (in corso) a partire da un workout del server, o vuota se template è null. */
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
                        .putOpt("target_reps", t.opt("reps").takeUnless { it == JSONObject.NULL })
                        .putOpt("target_reps_max", t.opt("reps_max").takeUnless { it == JSONObject.NULL })
                        .putOpt("target_weight_kg", t.opt("weight_kg").takeUnless { it == JSONObject.NULL })
                        .putOpt("target_duration_s", t.opt("duration_s").takeUnless { it == JSONObject.NULL })
                        .putOpt("rest_s", (t.opt("rest_s").takeUnless { it == JSONObject.NULL } ?: e.opt("rest_s")).takeUnless { it == JSONObject.NULL }))
                }
                exercises.put(JSONObject().put("exercise_id", e.getString("exercise_id")).put("name", e.optString("name", e.getString("exercise_id")))
                    .put("block_index", bi).put("block_kind", kind)
                    .putOpt("rest_s", e.opt("rest_s").takeUnless { it == JSONObject.NULL }).put("notes", e.optString("notes"))
                    .put("sets", sets))
            }
        }
        return JSONObject().put("id", newId()).put("name", template?.optString("name") ?: "Allenamento libero")
            .putOpt("template_id", template?.optInt("id")).put("started_at", now.toString()).put("status", "in_progress")
            .put("notes", "").put("source", "android").put("exercises", exercises)
    }

    /** Ordine delle serie: nei blocchi a giri (superserie, circuiti) si alternano gli esercizi del blocco. */
    fun queue(s: JSONObject): List<Pair<Int, Int>> {
        val ex = s.getJSONArray("exercises")
        val out = mutableListOf<Pair<Int, Int>>()
        val blocks = (0 until ex.length()).map { ex.getJSONObject(it).optInt("block_index") }.distinct()
        for (b in blocks) {
            val idx = (0 until ex.length()).filter { ex.getJSONObject(it).optInt("block_index") == b }
            val first = ex.getJSONObject(idx.first())
            if (first.optString("block_kind", "straight") == "straight") {
                idx.forEach { i -> repeat(ex.getJSONObject(i).getJSONArray("sets").length()) { j -> out += i to j } }
            } else {
                val rounds = idx.maxOf { i -> val st = ex.getJSONObject(i).getJSONArray("sets"); (0 until st.length()).maxOfOrNull { st.getJSONObject(it).optInt("round", 1) } ?: 1 }
                for (r in 1..rounds) idx.forEach { i ->
                    val st = ex.getJSONObject(i).getJSONArray("sets")
                    for (j in 0 until st.length()) if (st.getJSONObject(j).optInt("round", 1) == r) out += i to j
                }
            }
        }
        return out
    }

    fun set(s: JSONObject, p: Pair<Int, Int>): JSONObject =
        s.getJSONArray("exercises").getJSONObject(p.first).getJSONArray("sets").getJSONObject(p.second)

    fun next(s: JSONObject): Pair<Int, Int>? = queue(s).firstOrNull { set(s, it).optString("status") == "planned" }

    fun complete(st: JSONObject, reps: Int?, weight: Double?, duration: Int?, now: Instant = Instant.now()) {
        st.put("status", "done").put("completed_at", now.toString())
        st.put("reps", reps ?: JSONObject.NULL).put("weight_kg", weight ?: JSONObject.NULL)
        if (duration != null) st.put("duration_s", duration)
    }

    /** Serie nuova subito dopo [after], con gli stessi obiettivi. */
    fun addSet(s: JSONObject, exIndex: Int, after: Int?, warmup: Boolean = false) {
        val sets = s.getJSONArray("exercises").getJSONObject(exIndex).getJSONArray("sets")
        val base = if (sets.length() > 0) sets.getJSONObject(after ?: (sets.length() - 1)) else JSONObject()
        val n = JSONObject().put("id", newId()).put("round", base.optInt("round", 1))
            .put("set_type", if (warmup) "warmup" else "normal").put("status", "planned")
        listOf("target_reps", "target_weight_kg", "target_duration_s", "rest_s").forEach { k -> if (base.has(k) && !base.isNull(k)) n.put(k, base.get(k)) }
        if (warmup) {
            n.put("target_reps", 10).put("rest_s", 60)
            if (base.has("target_weight_kg") && !base.isNull("target_weight_kg"))
                n.put("target_weight_kg", Math.round(base.getDouble("target_weight_kg") * 0.5 / 2.5) * 2.5)
        }
        val pos = if (warmup) (after ?: 0) else (after ?: (sets.length() - 1)) + 1
        insert(sets, pos.coerceIn(0, sets.length()), n)
    }

    /** Toglie l'ultima serie ancora da fare dell'esercizio. */
    fun removePlannedSet(s: JSONObject, exIndex: Int): Boolean {
        val sets = s.getJSONArray("exercises").getJSONObject(exIndex).getJSONArray("sets")
        for (j in sets.length() - 1 downTo 0) if (sets.getJSONObject(j).optString("status") == "planned") { sets.remove(j); return true }
        return false
    }

    fun addExercise(s: JSONObject, id: String, name: String, stretch: Boolean) {
        val ex = s.getJSONArray("exercises")
        val block = (0 until ex.length()).maxOfOrNull { ex.getJSONObject(it).optInt("block_index") }?.plus(1) ?: 0
        val sets = JSONArray()
        repeat(if (stretch) 2 else 3) {
            sets.put(JSONObject().put("id", newId()).put("round", 1).put("set_type", "normal").put("status", "planned")
                .put("rest_s", if (stretch) 15 else 90).apply { if (stretch) put("target_duration_s", 30) else put("target_reps", 10) })
        }
        ex.put(JSONObject().put("exercise_id", id).put("name", name).put("block_index", block).put("block_kind", "straight")
            .put("rest_s", if (stretch) 15 else 90).put("notes", "").put("sets", sets))
    }

    fun finish(s: JSONObject, rpe: Int?, notes: String, now: Instant = Instant.now()) {
        s.put("status", "completed").put("ended_at", now.toString()).put("notes", notes)
        if (rpe != null) s.put("rpe", rpe.coerceIn(1, 10))
    }

    /** Documento da mandare al server (PUT /api/gym/sessions/{id}): senza i campi locali. */
    fun toServer(s: JSONObject): JSONObject {
        val doc = JSONObject(s.toString())
        doc.remove("id"); doc.remove("synced"); doc.remove("dirty")
        val ex = doc.getJSONArray("exercises")
        for (i in 0 until ex.length()) ex.getJSONObject(i).remove("name")
        if (doc.isNull("template_id") || doc.optInt("template_id", 0) == 0) doc.remove("template_id")
        return doc
    }

    fun target(st: JSONObject): String {
        val bits = mutableListOf<String>()
        if (st.has("target_reps") && !st.isNull("target_reps")) {
            bits += if (st.has("target_reps_max") && !st.isNull("target_reps_max")) "${st.getInt("target_reps")}-${st.getInt("target_reps_max")} rip." else "${st.getInt("target_reps")} rip."
        }
        if (st.has("target_weight_kg") && !st.isNull("target_weight_kg")) bits += "${fmt(st.getDouble("target_weight_kg"))} kg"
        if (st.has("target_duration_s") && !st.isNull("target_duration_s")) bits += "${st.getInt("target_duration_s")} s"
        return bits.joinToString(" × ").ifEmpty { "libera" }
    }

    fun fmt(v: Double): String = if (v % 1.0 == 0.0) v.toLong().toString() else "%.2f".format(v).trimEnd('0').trimEnd(',', '.')

    private fun insert(arr: JSONArray, pos: Int, v: JSONObject) {
        val items = (0 until arr.length()).map { arr.get(it) }.toMutableList()
        items.add(pos, v)
        while (arr.length() > 0) arr.remove(0)
        items.forEach { arr.put(it) }
    }
}
