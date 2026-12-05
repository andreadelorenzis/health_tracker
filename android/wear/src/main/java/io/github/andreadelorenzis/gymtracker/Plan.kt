package io.github.andreadelorenzis.gymtracker

import org.json.JSONArray
import org.json.JSONObject
import java.time.Instant
import java.util.UUID

/**
 * Session logic, on the same JSON documents as the server (SessionDoc in server/app/gym/schema.py) and with the
 * same rules as the dashboard workout mode (server/web/nx/pages/workout.js):
 * - the current exercise is in "cur_ex", saved on the server too: whoever resumes the workout on the other device
 *   (dashboard ↔ watch) starts from there; it only moves forward with completeExercise;
 * - a set row changes the target, and also the done value if the set is already completed;
 * - circuit (every block that is not classic sets, "superset" included): the block's exercises alternate, one set
 *   each, and round N is set N of each one (the set's position counts, not the "round" field); after each set
 *   it is the turn of the next exercise of the block, in rotation, that still has sets to do;
 * - the watch does not change programs: "targets" changed on the watch (sets, reps, kg) stay here,
 *   per program and exercise, and apply when that program is started (withOverrides).
 * No Android dependency: tested on the JVM.
 */
object Plan {
    fun newId(): String = UUID.randomUUID().toString()

    /** New session (in progress) from a server program, or empty if template is null. */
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

    // ---------- access ----------

    fun exercises(s: JSONObject): JSONArray = s.getJSONArray("exercises")
    fun ex(s: JSONObject, i: Int): JSONObject = exercises(s).getJSONObject(i)
    fun sets(e: JSONObject): JSONArray = e.getJSONArray("sets")
    fun set(s: JSONObject, p: Pair<Int, Int>): JSONObject = sets(ex(s, p.first)).getJSONObject(p.second)
    private fun setList(e: JSONObject) = sets(e).let { a -> (0 until a.length()).map { a.getJSONObject(it) } }
    private fun planned(st: JSONObject) = st.optString("status", "planned") == "planned"
    fun grouped(e: JSONObject) = e.optString("block_kind", "straight") != "straight"

    /** Index of the current exercise, or -1 if they are all finished (or there are none). */
    fun cur(s: JSONObject): Int = s.optInt("cur_ex", -1).takeIf { it in 0 until exercises(s).length() } ?: -1

    private fun setCur(s: JSONObject, i: Int) { s.put("cur_ex", i) }

    fun initCur(s: JSONObject) {
        if (cur(s) >= 0) return
        setCur(s, (0 until exercises(s).length()).firstOrNull { i -> setList(ex(s, i)).any(::planned) } ?: -1)
    }

    /** Active set of the exercise: the first one still to do. */
    fun activeSet(e: JSONObject): Int = setList(e).indexOfFirst(::planned)

    /** Order of the sets: in circuits the block's exercises alternate, set N of each one is round N. */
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

    /** After a circuit set: the next exercise of the block, in rotation, that still has sets to do. */
    fun nextInCircuit(s: JSONObject, from: Int): Int {
        val idx = group(s, from)
        val p = idx.indexOf(from)
        for (k in 1..idx.size) { val i = idx[(p + k) % idx.size]; if (setList(ex(s, i)).any(::planned)) return i }
        return from
    }

    /** Circuit round of exercise i: (current round, total rounds). */
    fun roundOf(s: JSONObject, i: Int): Pair<Int, Int> {
        val idx = group(s, i)
        val total = idx.maxOf { sets(ex(s, it)).length() }
        val n = idx.minOf { k -> setList(ex(s, k)).count { !planned(it) } }
        return minOf(total, n + 1) to total
    }

    // ---------- set values ----------

    /** Timed set (e.g. stretching): seconds instead of reps. */
    fun timed(st: JSONObject) = st.nullable("target_duration_s") != null && st.nullable("target_reps") == null && st.nullable("reps") == null

    /** Value to show: the done one for completed sets, otherwise the target. key = reps | weight_kg | duration_s */
    fun value(st: JSONObject, key: String): Double? {
        val v = if (st.optString("status") == "done") st.nullable(key) ?: st.nullable("target_$key") else st.nullable("target_$key")
        return (v as? Number)?.toDouble()
    }

    /** The row changes the target; if the set is already done, the done value too. */
    fun setValue(st: JSONObject, key: String, v: Double?) {
        val clean: Any = when {
            v == null -> JSONObject.NULL
            key == "weight_kg" -> Math.round(v.coerceAtLeast(0.0) * 100) / 100.0
            else -> Math.round(v.coerceAtLeast(0.0)).toInt()
        }
        st.put("target_$key", clean)
        if (st.optString("status") == "done") st.put(key, clean)
    }

    /** Same value on all the exercise's sets still to do. */
    fun applyAll(e: JSONObject, key: String, v: Double?) = setList(e).filter(::planned).forEach { setValue(it, key, v) }

    // ---------- progress ----------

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

    /** Exercises of the same circuit (or just the exercise, for classic sets). */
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
     * Undo: reopens the last done set of the current exercise (or of its block). If there are none, goes back
     * to the previous exercise: skipped sets (e.g. «next» pressed by mistake) become to-do again, otherwise its
     * last done set is reopened.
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

    /** Number of sets of the exercise: adds by copying the last one or removes the last ones not done yet. */
    fun setCount(e: JSONObject, n: Int) {
        val target = n.coerceIn(1, 30)
        while (sets(e).length() < target) addSet(e)
        while (sets(e).length() > target) {
            val j = setList(e).indexOfLast(::planned).takeIf { it >= 0 } ?: break
            removeSet(e, j)
        }
    }

    fun finished(e: JSONObject) = setList(e).let { it.isNotEmpty() && it.none(::planned) }

    // ---------- pause (watch only: the server counts the duration from start to end) ----------

    fun paused(s: JSONObject) = s.optLong("paused_at", 0) > 0

    fun pause(s: JSONObject, nowMs: Long = System.currentTimeMillis()) { if (!paused(s)) s.put("paused_at", nowMs) }

    fun resumeWorkout(s: JSONObject, nowMs: Long = System.currentTimeMillis()) {
        if (!paused(s)) return
        s.put("paused_total_ms", s.optLong("paused_total_ms", 0) + (nowMs - s.getLong("paused_at"))).put("paused_at", 0)
    }

    /** Duration without the pauses. */
    fun elapsedMs(s: JSONObject, nowMs: Long = System.currentTimeMillis()): Long {
        val start = Instant.parse(s.getString("started_at")).toEpochMilli()
        val end = if (paused(s)) s.getLong("paused_at") else nowMs
        return (end - start - s.optLong("paused_total_ms", 0)).coerceAtLeast(0)
    }

    /** «Exercise completed» (or «Block completed»): the sets not done become skipped and it moves to the next one. */
    fun completeExercise(s: JSONObject) {
        val c = cur(s).takeIf { it >= 0 } ?: return
        val e = ex(s, c)
        val n = exercises(s).length()
        val idx = if (grouped(e)) (0 until n).filter { ex(s, it).optInt("block_index") == e.optInt("block_index") } else listOf(c)
        idx.forEach { i -> setList(ex(s, i)).filter(::planned).forEach { it.put("status", "skipped") } }
        val last = idx.max()
        setCur(s, (last + 1 until n).firstOrNull { i -> setList(ex(s, i)).any(::planned) } ?: -1)
    }

    /** Goes back to an exercise already passed: the skipped sets become to-do again. */
    fun resume(s: JSONObject, i: Int) {
        setList(ex(s, i)).filter { it.optString("status") == "skipped" }.forEach { it.put("status", "planned") }
        setCur(s, i)
    }

    // ---------- structure changes ----------

    fun addSet(e: JSONObject) {
        val all = setList(e)
        val base = all.lastOrNull() ?: JSONObject()
        val n = JSONObject().put("id", newId()).put("round", 1).put("set_type", "normal").put("status", "planned")
        listOf("target_reps", "target_weight_kg", "target_duration_s", "rest_s").forEach { k -> base.nullable(k)?.let { n.put(k, it) } }
        if (base.nullable("target_reps") == null && base.nullable("target_duration_s") == null) n.put("target_reps", 10)
        sets(e).put(n)
    }

    fun removeSet(e: JSONObject, j: Int) { sets(e).remove(j) }

    // ---------- local targets (watch only) ----------

    /** Key of each exercise of the program, in order: id + occurrence (the same exercise can appear twice). */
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

    /** Copy of the program with the sets changed on the watch; exercises removed from the dashboard are ignored. */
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

    /** Draft for editing targets: one exercise per entry, a single round even in round-based blocks. */
    fun draft(template: JSONObject): JSONObject {
        val t = JSONObject(template.toString())
        val blocks = t.optJSONArray("blocks") ?: JSONArray()
        for (bi in 0 until blocks.length()) blocks.getJSONObject(bi).put("rounds", 1)
        return start(t)
    }

    /** Sets of a draft exercise in the program format. */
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

    // ---------- updates from the dashboard ----------

    /** Server revision the session is based on (-1 if unknown: started here and never confirmed). */
    fun rev(s: JSONObject): Int = if (s.isNull("rev")) -1 else s.optInt("rev", -1)

    /**
     * Session updated by the server (e.g. a set marked in the dashboard) replacing the watch's one, which
     * has no changes to send: keeps the local-only fields (pause) and the current exercise if the server does not say it.
     */
    fun fromServer(local: JSONObject, server: JSONObject): JSONObject {
        val s = JSONObject(server.toString())
        s.remove("last"); s.remove("template_blocks")
        listOf("paused_at", "paused_total_ms").forEach { k -> if (local.has(k)) s.put(k, local.get(k)) }
        if (s.isNull("cur_ex") || !s.has("cur_ex")) s.put("cur_ex", local.optInt("cur_ex", -1))
        if (cur(s) < 0) { s.remove("cur_ex"); initCur(s) }
        return s
    }

    // ---------- end and upload ----------

    fun finish(s: JSONObject, rpe: Int?, notes: String, now: Instant = Instant.now()) {
        s.put("status", "completed").put("ended_at", now.toString()).put("notes", notes)
        if (rpe != null) s.put("rpe", rpe.coerceIn(1, 10))
    }

    /** Document to send to the server (PUT /api/gym/sessions/{id}): without the local fields. */
    fun toServer(s: JSONObject): JSONObject {
        val doc = JSONObject(s.toString())
        listOf("id", "synced", "last", "template_blocks", "paused_at", "paused_total_ms").forEach { doc.remove(it) }
        val ex = doc.getJSONArray("exercises")
        for (i in 0 until ex.length()) listOf("name", "images", "muscles", "volume_kg").forEach { ex.getJSONObject(i).remove(it) }
        if (doc.isNull("template_id") || doc.optInt("template_id", 0) == 0) doc.remove("template_id")
        return doc
    }

    /** Fields added at upload time (they are not in the session's saved JSON). */
    val SENT_ONLY = listOf("hr", "active_s", "calories")

    /**
     * Version to send to the phone: the session plus duration without pauses and calories; heart rate ([[ms, bpm], ...])
     * only once the session is completed, so messages stay light during the workout.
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

    /** Same version of the session? "synced" and the fields added at upload are ignored. */
    fun sameVersion(a: JSONObject, b: JSONObject): Boolean {
        fun key(o: JSONObject) = JSONObject(o.toString()).apply { remove("synced"); SENT_ONLY.forEach { remove(it) } }.toString()
        return key(a) == key(b)
    }

    // ---------- text ----------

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

/** Heart-rate zones: same limits as the dashboard (50/60/70/80/90% of max HR). */
object HrZones {
    private val FROM = doubleArrayOf(0.5, 0.6, 0.7, 0.8, 0.9)

    /** Heart-rate zone 1-5; 0 below zone 1. */
    fun of(bpm: Int, hrMax: Int): Int {
        val f = bpm.toDouble() / hrMax.coerceAtLeast(1)
        return FROM.indexOfLast { f >= it } + 1
    }

    /** Seconds in each zone (index 0 = Z1); between two points at most 30 s are counted, as in the dashboard. */
    fun times(points: List<Pair<Long, Int>>, hrMax: Int): LongArray {
        val t = LongArray(5)
        for (i in 1 until points.size) {
            val dt = ((points[i].first - points[i - 1].first) / 1000).coerceIn(0, 30)
            t[(of(points[i].second, hrMax) - 1).coerceAtLeast(0)] += dt
        }
        return t
    }
}

/** Value of the field, or null if missing or JSON null. */
fun JSONObject.nullable(k: String): Any? = if (has(k) && !isNull(k)) get(k) else null
fun JSONObject.optIntOrNull(k: String): Int? = if (has(k) && !isNull(k)) optInt(k) else null
fun JSONObject.optDoubleOrNull(k: String): Double? = if (has(k) && !isNull(k)) optDouble(k).takeUnless { it.isNaN() } else null
