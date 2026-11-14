package it.andrea.gymtracker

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
    fun `la sessione copia il programma e i giri dei superset`() {
        val s = Plan.start(template, Instant.parse("2026-11-13T18:00:00Z"))
        assertEquals(4, Plan.exercises(s).length())
        assertEquals(2, Plan.sets(Plan.ex(s, 2)).length())                         // 1 serie × 2 giri
        assertEquals("warmup", Plan.set(s, 0 to 0).getString("set_type"))
        assertEquals(120, Plan.set(s, 0 to 1).getInt("rest_s"))                    // recupero ereditato dall'esercizio
        assertEquals(7, s.getInt("template_id"))
        assertEquals(0, Plan.cur(s))
        assertFalse(Plan.modified(s, template))
    }

    @Test
    fun `si va avanti solo con esercizio completato`() {
        val s = Plan.start(template)
        Plan.completeSet(s, 0, 0)
        Plan.completeSet(s, 0, 1)
        assertEquals(0, Plan.cur(s))                                                // serie finite, ma resta qui
        assertEquals(-1, Plan.activeSet(Plan.ex(s, 0)))
        Plan.completeExercise(s)
        assertEquals(1, Plan.cur(s))
        Plan.completeExercise(s)                                                    // la serie non fatta resta, saltata
        assertEquals("skipped", Plan.set(s, 1 to 0).getString("status"))
        assertEquals(2, Plan.cur(s))
        Plan.resume(s, 1)
        assertEquals("planned", Plan.set(s, 1 to 0).getString("status"))
        assertEquals(1, Plan.cur(s))
    }

    @Test
    fun `nei superset dopo ogni serie si passa all'altro esercizio del blocco`() {
        val s = Plan.start(template)
        s.put("cur_ex", 2)
        Plan.completeSet(s, 2, 0)
        assertEquals(3, Plan.cur(s))
        Plan.completeSet(s, 3, 0)
        assertEquals(2, Plan.cur(s))                                                // secondo giro
        assertEquals(listOf(0 to 0, 0 to 1, 1 to 0, 2 to 0, 3 to 0, 2 to 1, 3 to 1), Plan.queue(s))
    }

    @Test
    fun `la riga cambia l'obiettivo e la struttura risulta modificata`() {
        val s = Plan.start(template)
        val bench = Plan.ex(s, 0)
        Plan.setValue(Plan.sets(bench).getJSONObject(1), "weight_kg", 72.5)
        assertTrue(Plan.modified(s, template))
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
    fun `serie aggiunte, spostate ed eliminate`() {
        val s = Plan.start(template)
        val bench = Plan.ex(s, 0)
        Plan.addSet(bench)
        assertEquals(3, Plan.sets(bench).length())
        assertEquals(70.0, Plan.set(s, 0 to 2).getDouble("target_weight_kg"), 0.0)   // copia l'ultima
        Plan.moveSet(bench, 0, 2)
        assertEquals("warmup", Plan.set(s, 0 to 2).getString("set_type"))
        Plan.removeSet(bench, 2)
        assertEquals(2, Plan.sets(bench).length())
        assertTrue(Plan.modified(s, template))
    }

    @Test
    fun `esercizi aggiunti in corso d'opera`() {
        val s = Plan.start(template)
        Plan.addExercise(s, "Fly", "Croci", timed = false)                          // dopo il corrente, stesso blocco
        assertEquals("Fly", Plan.ex(s, 1).getString("exercise_id"))
        assertEquals(0, Plan.ex(s, 1).getInt("block_index"))
        s.put("cur_ex", 3)                                                          // dentro la superserie: blocco nuovo dopo
        Plan.addExercise(s, "Stretch", "Allungamento", timed = true)
        val last = Plan.ex(s, 5)
        assertEquals("Stretch", last.getString("exercise_id"))
        assertEquals(2, last.getInt("block_index"))
        assertEquals(30, Plan.set(s, 5 to 0).getInt("target_duration_s"))
        assertTrue(Plan.timed(Plan.set(s, 5 to 0)))
        Plan.removeExercise(s, 1)
        assertEquals(2, Plan.cur(s))                                                // il corrente scala di uno
    }

    @Test
    fun `allenamento libero, fine e documento per il server`() {
        val s = Plan.start(null)
        assertEquals(0, Plan.exercises(s).length())
        assertEquals(-1, Plan.cur(s))
        assertFalse(Plan.modified(s, null))
        Plan.addExercise(s, "Squat", "Squat", timed = false)
        assertEquals(0, Plan.cur(s))                                                // il primo diventa il corrente
        assertTrue(Plan.modified(s, null))
        Plan.finish(s, 12, "ok")
        assertEquals("completed", s.getString("status")); assertEquals(10, s.getInt("rpe"))
        val doc = Plan.toServer(s.put("synced", false).put("save_template_rev", 1))
        assertFalse(doc.has("id")); assertFalse(doc.has("synced")); assertFalse(doc.has("cur_ex")); assertFalse(doc.has("save_template_rev"))
        assertFalse(doc.has("template_id"))
        assertFalse(doc.getJSONArray("exercises").getJSONObject(0).has("name"))
        assertNull(Plan.value(JSONObject(), "reps"))
    }

    @Test
    fun `annulla l'ultima serie, numero di serie, valori dalla serie attiva, pausa`() {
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

        Plan.setCount(bench, 3)
        Plan.applyFrom(bench, 2, "weight_kg", 75.0)
        assertEquals(75.0, Plan.set(s, 0 to 2).getDouble("target_weight_kg"), 0.0)
        assertEquals(40.0, Plan.set(s, 0 to 0).getDouble("target_weight_kg"), 0.0)

        val start = Instant.parse("2026-11-13T18:00:00Z").toEpochMilli()
        Plan.pause(s, start + 600_000)
        assertEquals(600_000, Plan.elapsedMs(s, start + 900_000))                   // fermo durante la pausa
        Plan.resumeWorkout(s, start + 900_000)
        assertEquals(660_000, Plan.elapsedMs(s, start + 960_000))
        assertFalse(Plan.toServer(s).has("paused_total_ms"))
    }

    @Test
    fun `obiettivo leggibile`() {
        java.util.Locale.setDefault(java.util.Locale.ITALY)              // l'app mostra i decimali con la virgola
        assertEquals("8-12 rip. × 22,5 kg", Plan.target(JSONObject().put("target_reps", 8).put("target_reps_max", 12).put("target_weight_kg", 22.5)))
        assertEquals("libera", Plan.target(JSONObject()))
        assertEquals("30 s", Plan.target(JSONObject().put("target_duration_s", 30)))
    }
}
