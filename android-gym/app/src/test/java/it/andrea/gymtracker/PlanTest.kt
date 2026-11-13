package it.andrea.gymtracker

import org.json.JSONArray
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
            "sets": [{"type": "warmup", "reps": 10, "weight_kg": 40}, {"reps": 8, "weight_kg": 70}]}]},
          {"kind": "superset", "rounds": 2, "exercises": [
            {"exercise_id": "Raise", "name": "Alzate", "sets": [{"reps": 12, "weight_kg": 8}]},
            {"exercise_id": "Push", "name": "Push down", "sets": [{"reps": 12, "weight_kg": 25}]}]}]}
    """)

    @Test
    fun `la sessione copia il workout e i giri dei superset`() {
        val s = Plan.start(template, Instant.parse("2026-11-13T18:00:00Z"))
        val ex = s.getJSONArray("exercises")
        assertEquals(3, ex.length())
        assertEquals(2, ex.getJSONObject(1).getJSONArray("sets").length())          // 1 serie × 2 giri
        assertEquals("warmup", Plan.set(s, 0 to 0).getString("set_type"))
        assertEquals(120, Plan.set(s, 0 to 1).getInt("rest_s"))                     // recupero ereditato dall'esercizio
        assertEquals(7, s.getInt("template_id"))
    }

    @Test
    fun `nei superset si alternano gli esercizi per giro`() {
        val s = Plan.start(template)
        assertEquals(listOf(0 to 0, 0 to 1, 1 to 0, 2 to 0, 1 to 1, 2 to 1), Plan.queue(s))
    }

    @Test
    fun `completare e saltare fanno avanzare, il documento per il server non ha campi locali`() {
        val s = Plan.start(template)
        Plan.complete(Plan.set(s, 0 to 0), 10, 42.5, null)
        Plan.set(s, 0 to 1).put("status", "skipped")
        assertEquals(1 to 0, Plan.next(s))
        val doc = Plan.toServer(s.put("synced", false))
        assertFalse(doc.has("id")); assertFalse(doc.has("synced"))
        assertFalse(doc.getJSONArray("exercises").getJSONObject(0).has("name"))
        assertEquals(42.5, doc.getJSONArray("exercises").getJSONObject(0).getJSONArray("sets").getJSONObject(0).getDouble("weight_kg"), 0.0)
    }

    @Test
    fun `serie, riscaldamento ed esercizi aggiunti in corso d'opera`() {
        val s = Plan.start(template)
        Plan.addSet(s, 0, 1)
        Plan.addSet(s, 0, 1, warmup = true)
        val sets = s.getJSONArray("exercises").getJSONObject(0).getJSONArray("sets")
        assertEquals(4, sets.length())
        assertEquals("warmup", sets.getJSONObject(1).getString("set_type"))
        assertEquals(35.0, sets.getJSONObject(1).getDouble("target_weight_kg"), 0.0)  // metà di 70, arrotondata a 2,5
        assertTrue(Plan.removePlannedSet(s, 0))
        assertEquals(3, sets.length())
        Plan.addExercise(s, "Hamstring_Stretch", "Allungamento femorali", stretch = true)
        val last = s.getJSONArray("exercises").getJSONObject(3)
        assertEquals(30, last.getJSONArray("sets").getJSONObject(0).getInt("target_duration_s"))
        assertEquals(2, last.getInt("block_index"))
    }

    @Test
    fun `allenamento libero e fine`() {
        val s = Plan.start(null)
        assertEquals(0, s.getJSONArray("exercises").length())
        assertNull(Plan.next(s))
        assertFalse(Plan.toServer(s).has("template_id"))
        Plan.finish(s, 12, "ok")
        assertEquals("completed", s.getString("status")); assertEquals(10, s.getInt("rpe"))
    }

    @Test
    fun `obiettivo leggibile`() {
        java.util.Locale.setDefault(java.util.Locale.ITALY)              // l'app mostra i decimali con la virgola
        assertEquals("8-12 rip. × 22,5 kg", Plan.target(JSONObject().put("target_reps", 8).put("target_reps_max", 12).put("target_weight_kg", 22.5)))
        assertEquals("libera", Plan.target(JSONObject()))
        assertEquals("30 s", Plan.target(JSONObject().put("target_duration_s", 30)))
    }
}
