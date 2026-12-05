package io.github.andreadelorenzis.gymtracker

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.Instant

class PlanTest {
    private val template = JSONObject("""
        {"id": 7, "name": "Spinta A", "blocks": [
          {"kind": "straight", "exercises": [{"exercise_id": "Bench", "name": "Panca", "rest_s": 120,
            "sets": [{"type": "warmup", "reps": 10, "weight_kg": 40}, {"reps": 8, "weight_kg": 70}]},
            {"exercise_id": "Press", "name": "Lento", "sets": [{"reps": 10, "weight_kg": 20}]}]},
          {"kind": "superset", "rounds": 2, "exercises": [
            {"exercise_id": "Raise", "name": "Alzate", "sets": [{"reps": 12, "weight_kg": 8}]},
            {"exercise_id": "Push", "name": "Push down", "sets": [{"reps": 12, "weight_kg": 25}]}]}]}
    """)

    @Test
    fun `session copies the program and the superset rounds`() {
        val s = Plan.start(template, Instant.parse("2026-11-13T18:00:00Z"))
        assertEquals(4, Plan.exercises(s).length())
        assertEquals(2, Plan.sets(Plan.ex(s, 2)).length())                         // 1 set × 2 rounds
        assertEquals("warmup", Plan.set(s, 0 to 0).getString("set_type"))
        assertEquals(120, Plan.set(s, 0 to 1).getInt("rest_s"))                    // rest inherited from the exercise
        assertEquals(7, s.getInt("template_id"))
        assertEquals(0, Plan.cur(s))
    }

    @Test
    fun `moves forward only with exercise completed`() {
        val s = Plan.start(template)
        Plan.completeSet(s, 0, 0)
        Plan.completeSet(s, 0, 1)
        assertEquals(0, Plan.cur(s))                                                // sets finished, but it stays here
        assertEquals(-1, Plan.activeSet(Plan.ex(s, 0)))
        Plan.completeExercise(s)
        assertEquals(1, Plan.cur(s))
        Plan.completeExercise(s)                                                    // the set not done stays, skipped
        assertEquals("skipped", Plan.set(s, 1 to 0).getString("status"))
        assertEquals(2, Plan.cur(s))
        Plan.resume(s, 1)
        assertEquals("planned", Plan.set(s, 1 to 0).getString("status"))
        assertEquals(1, Plan.cur(s))
    }

    @Test
    fun `in supersets each set moves to the other exercise of the block`() {
        val s = Plan.start(template)
        s.put("cur_ex", 2)
        Plan.completeSet(s, 2, 0)
        assertEquals(3, Plan.cur(s))
        Plan.completeSet(s, 3, 0)
        assertEquals(2, Plan.cur(s))                                                // secondo giro
        assertEquals(listOf(0 to 0, 0 to 1, 1 to 0, 2 to 0, 3 to 0, 2 to 1, 3 to 1), Plan.queue(s))
    }

    @Test
    fun `circuit with a single round and one set per round, as the dashboard saves it`() {
        val t = JSONObject("""
            {"id": 9, "name": "Circuito", "blocks": [{"kind": "circuit", "rounds": 1, "exercises": [
              {"exercise_id": "A", "sets": [{"reps": 10}, {"reps": 10}, {"reps": 10}]},
              {"exercise_id": "B", "sets": [{"reps": 12}, {"reps": 12}]}]}]}
        """)
        val s = Plan.start(t)
        assertEquals(listOf(0 to 0, 1 to 0, 0 to 1, 1 to 1, 0 to 2), Plan.queue(s))   // il giro N è la serie N di ognuno
        assertEquals(1 to 3, Plan.roundOf(s, 0))
        Plan.completeSet(s, 0, 0)
        assertEquals(1, Plan.cur(s))                                                // tocca a B
        Plan.completeSet(s, 1, 0)
        assertEquals(0, Plan.cur(s))
        assertEquals(2 to 3, Plan.roundOf(s, 0))
        Plan.completeSet(s, 0, 1); Plan.completeSet(s, 1, 1)
        Plan.completeSet(s, 0, 2)                                                   // B è finito: si resta su A
        assertEquals(0, Plan.cur(s))
        assertEquals(3 to 3, Plan.roundOf(s, 0))
        Plan.completeExercise(s)
        assertEquals(-1, Plan.cur(s))
    }

    @Test
    fun `session updated from the dashboard keeps the pause and the current exercise`() {
        val local = Plan.start(template).put("rev", 3).put("paused_at", "2026-11-29T10:00:00Z").put("paused_total_ms", 5000)
        val server = JSONObject(local.toString()).apply { remove("paused_at"); remove("paused_total_ms"); remove("cur_ex") }
            .put("rev", 4).put("last", JSONObject()).put("template_blocks", org.json.JSONArray())
        Plan.set(server, 0 to 0).put("status", "done").put("reps", 8)
        server.put("cur_ex", 1)
        val s = Plan.fromServer(local, server)
        assertEquals(4, Plan.rev(s)); assertEquals(1, Plan.cur(s))
        assertEquals("done", Plan.set(s, 0 to 0).optString("status"))
        assertEquals(5000, s.optLong("paused_total_ms")); assertFalse(s.has("last")); assertFalse(s.has("template_blocks"))
        server.put("cur_ex", JSONObject.NULL)                                       // the server does not know it: the local one stays
        assertEquals(Plan.cur(local), Plan.cur(Plan.fromServer(local, server)))
        assertEquals(-1, Plan.rev(JSONObject()))
    }

    @Test
    fun `the row changes the target and the structure is marked as modified`() {
        val s = Plan.start(template)
        val bench = Plan.ex(s, 0)
        Plan.setValue(Plan.sets(bench).getJSONObject(1), "weight_kg", 72.5)
        Plan.completeSet(s, 0, 1)
        assertEquals(72.5, Plan.set(s, 0 to 1).getDouble("weight_kg"), 0.0)          // fatto = obiettivo della riga
        Plan.setValue(Plan.set(s, 0 to 1), "reps", 6.0)                             // correzione dopo averla fatta
        assertEquals(6, Plan.set(s, 0 to 1).getInt("reps"))
        assertEquals(6, Plan.set(s, 0 to 1).getInt("target_reps"))

        val fresh = Plan.start(template)
        Plan.applyAll(Plan.ex(fresh, 0), "reps", 5.0)
        assertEquals(5, Plan.set(fresh, 0 to 0).getInt("target_reps"))
        assertEquals(5, Plan.set(fresh, 0 to 1).getInt("target_reps"))
    }

    @Test
    fun `set count adds by copying the last one and removes only sets still to do`() {
        val s = Plan.start(template)
        val bench = Plan.ex(s, 0)
        Plan.setCount(bench, 3)
        assertEquals(3, Plan.sets(bench).length())
        assertEquals(70.0, Plan.set(s, 0 to 2).getDouble("target_weight_kg"), 0.0)   // copies the last one
        Plan.completeSet(s, 0, 0)
        Plan.setCount(bench, 1)                                                     // the set already done stays
        assertEquals(1, Plan.sets(bench).length())
        assertEquals("done", Plan.set(s, 0 to 0).getString("status"))
    }

    @Test
    fun `finish and document for the server`() {
        val s = Plan.start(template)
        Plan.finish(s, 12, "ok")
        assertEquals("completed", s.getString("status")); assertEquals(10, s.getInt("rpe"))
        val doc = Plan.toServer(s.put("synced", false))
        assertFalse(doc.has("id")); assertFalse(doc.has("synced")); assertTrue(doc.has("cur_ex"))   // to resume from the dashboard
        assertEquals(7, doc.getInt("template_id"))
        assertFalse(doc.getJSONArray("exercises").getJSONObject(0).has("name"))
        assertNull(Plan.value(JSONObject(), "reps"))
        assertEquals(-1, Plan.cur(Plan.start(null)))
    }

    @Test
    fun `undo last set, set count, values from the active set, pause`() {
        val s = Plan.start(template, Instant.parse("2026-11-13T18:00:00Z"))
        Plan.completeSet(s, 0, 0, Instant.parse("2026-11-13T18:01:00Z"))
        Plan.completeSet(s, 0, 1, Instant.parse("2026-11-13T18:03:00Z"))
        Plan.completeExercise(s)
        assertEquals(1, Plan.cur(s))
        assertTrue(Plan.undoLast(s))                                                // riapre la serie 0:1 e ci torna
        assertEquals("planned", Plan.set(s, 0 to 1).getString("status"))
        assertEquals(0, Plan.cur(s))

        val bench = Plan.ex(s, 0)
        Plan.setCount(bench, 4)
        assertEquals(4, Plan.sets(bench).length())
        Plan.setCount(bench, 1)                                                     // la serie già fatta resta
        assertEquals(1, Plan.sets(bench).length())
        assertEquals("done", Plan.set(s, 0 to 0).getString("status"))

        val start = Instant.parse("2026-11-13T18:00:00Z").toEpochMilli()
        Plan.pause(s, start + 600_000)
        assertEquals(600_000, Plan.elapsedMs(s, start + 900_000))                   // fermo durante la pausa
        Plan.resumeWorkout(s, start + 900_000)
        assertEquals(660_000, Plan.elapsedMs(s, start + 960_000))
        assertFalse(Plan.toServer(s).has("paused_total_ms"))
    }

    @Test
    fun `undo on the first set goes back to the previous exercise, even after next by mistake`() {
        val s = Plan.start(template)
        Plan.completeSet(s, 0, 0, Instant.parse("2026-11-13T18:01:00Z"))
        Plan.completeExercise(s)                                                    // next on the last set: skipped
        assertEquals(1, Plan.cur(s))
        assertEquals("skipped", Plan.set(s, 0 to 1).getString("status"))
        assertTrue(Plan.undoLast(s))
        assertEquals(0, Plan.cur(s))
        assertEquals("planned", Plan.set(s, 0 to 1).getString("status"))           // to do again
        assertEquals("done", Plan.set(s, 0 to 0).getString("status"))              // the done set stays
        assertEquals(1, Plan.activeSet(Plan.ex(s, 0)))

        s.put("cur_ex", 2)                                                          // exercises finished: back to the last one
        Plan.completeExercise(s)
        assertEquals(-1, Plan.cur(s))
        assertTrue(Plan.undoLast(s))
        assertEquals(2, Plan.cur(s))
        assertFalse(Plan.undoLast(Plan.start(template)))                            // nothing before the first one
    }

    @Test
    fun `targets changed on the watch apply when the program starts`() {
        assertEquals(listOf("Bench#0", "Press#0", "Raise#0", "Push#0"), Plan.exerciseKeys(template))
        val draft = Plan.draft(template)
        assertEquals(1, Plan.sets(Plan.ex(draft, 2)).length())                     // a single round in the draft
        val press = Plan.ex(draft, 1)
        Plan.setCount(press, 3)
        Plan.setValue(Plan.sets(press).getJSONObject(2), "weight_kg", 25.0)
        val raise = Plan.ex(draft, 2)
        Plan.setValue(Plan.sets(raise).getJSONObject(0), "reps", 15.0)
        val ov = JSONObject().put("Press#0", Plan.templateSets(press)).put("Raise#0", Plan.templateSets(raise)).put("Tolto#0", Plan.templateSets(press))

        val s = Plan.start(Plan.withOverrides(template, ov))
        assertEquals(3, Plan.sets(Plan.ex(s, 1)).length())
        assertEquals(25.0, Plan.set(s, 1 to 2).getDouble("target_weight_kg"), 0.0)
        assertEquals(2, Plan.sets(Plan.ex(s, 2)).length())                         // the superset rounds stay
        assertEquals(15, Plan.set(s, 2 to 1).getInt("target_reps"))
        assertEquals(2, Plan.sets(Plan.ex(s, 0)).length())                         // untouched
        assertEquals(1, template.getJSONArray("blocks").getJSONObject(0).getJSONArray("exercises")
            .getJSONObject(1).getJSONArray("sets").length())                        // the original program does not change
    }

    @Test
    fun `readable target`() {
        java.util.Locale.setDefault(java.util.Locale.ITALY)              // the app shows decimals with a comma
        assertEquals("8-12 rip. × 22,5 kg", Plan.target(JSONObject().put("target_reps", 8).put("target_reps_max", 12).put("target_weight_kg", 22.5)))
        assertEquals("libera", Plan.target(JSONObject()))
        assertEquals("30 s", Plan.target(JSONObject().put("target_duration_s", 30)))
    }

    @Test
    fun `heart rate is sent only for completed sessions, duration without pauses always`() {
        val s = Plan.start(template, Instant.parse("2026-11-13T18:00:00Z"))
        val t0 = Instant.parse("2026-11-13T18:00:00Z").toEpochMilli()
        s.put("paused_total_ms", 300_000)                                          // 5 min pause
        val hr = listOf(t0 to 100, t0 + 5_000 to 110)
        val live = Plan.outgoing(s, hr, 123.44, nowMs = t0 + 3_600_000)
        assertEquals(3300, live.getLong("active_s"))
        assertEquals(123.4, live.getDouble("calories"), 0.0)
        assertFalse(live.has("hr"))
        Plan.finish(s, 7, "", Instant.ofEpochMilli(t0 + 3_000_000))
        val done = Plan.outgoing(s, hr, null, nowMs = t0 + 9_999_999)
        assertEquals(2700, done.getLong("active_s"))                               // up to the end, not to "now"
        assertFalse(done.has("calories"))
        assertEquals(110, done.getJSONArray("hr").getJSONArray(1).getInt(1))
        assertTrue(Plan.sameVersion(done, JSONObject(s.toString()).put("synced", true)))
        s.put("notes", "cambiata")
        assertFalse(Plan.sameVersion(done, s))
    }

    @Test
    fun `zones as in the dashboard`() {
        assertEquals(0, HrZones.of(90, 190))
        assertEquals(1, HrZones.of(95, 190))
        assertEquals(3, HrZones.of(140, 190))
        assertEquals(5, HrZones.of(200, 190))
        val t0 = 0L
        val pts = listOf(t0 to 100, t0 + 10_000 to 140, t0 + 20_000 to 180, t0 + 120_000 to 90)
        val z = HrZones.times(pts, 190)
        assertEquals(10L, z[2])                                                    // 140 bpm = Z3
        assertEquals(10L, z[4])                                                    // 180 bpm = Z5
        assertEquals(30L, z[0])                                                    // below Z1 counts as Z1, gap capped at 30 s
    }
}
