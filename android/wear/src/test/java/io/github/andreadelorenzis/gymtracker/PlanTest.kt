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
    fun `la sessione copia il programma e i giri dei superset`() {
        val s = Plan.start(template, Instant.parse("2026-11-13T18:00:00Z"))
        assertEquals(4, Plan.exercises(s).length())
        assertEquals(2, Plan.sets(Plan.ex(s, 2)).length())                         // 1 serie × 2 giri
        assertEquals("warmup", Plan.set(s, 0 to 0).getString("set_type"))
        assertEquals(120, Plan.set(s, 0 to 1).getInt("rest_s"))                    // recupero ereditato dall'esercizio
        assertEquals(7, s.getInt("template_id"))
        assertEquals(0, Plan.cur(s))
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
    fun `circuito con un giro solo e una serie per giro, come lo salva la dashboard`() {
        val t = JSONObject("""
            {"id": 9, "name": "Circuito", "blocks": [{"kind": "circuit", "rounds": 1, "exercises": [
              {"exercise_id": "A", "sets": [{"reps": 10}, {"reps": 10}, {"reps": 10}]},
              {"exercise_id": "B", "sets": [{"reps": 12}, {"reps": 12}]}]}]}
        """)
        val s = Plan.start(t)
        assertEquals(listOf(0 to 0, 1 to 0, 0 to 1, 1 to 1, 0 to 2), Plan.queue(s))   // il giro N è la serie N di ognuno
        assertEquals(1 to 3, Plan.giro(s, 0))
        Plan.completeSet(s, 0, 0)
        assertEquals(1, Plan.cur(s))                                                // tocca a B
        Plan.completeSet(s, 1, 0)
        assertEquals(0, Plan.cur(s))
        assertEquals(2 to 3, Plan.giro(s, 0))
        Plan.completeSet(s, 0, 1); Plan.completeSet(s, 1, 1)
        Plan.completeSet(s, 0, 2)                                                   // B è finito: si resta su A
        assertEquals(0, Plan.cur(s))
        assertEquals(3 to 3, Plan.giro(s, 0))
        Plan.completeExercise(s)
        assertEquals(-1, Plan.cur(s))
    }

    @Test
    fun `sessione aggiornata dalla dashboard, tiene la pausa e l'esercizio corrente`() {
        val local = Plan.start(template).put("rev", 3).put("paused_at", "2026-11-29T10:00:00Z").put("paused_total_ms", 5000)
        val server = JSONObject(local.toString()).apply { remove("paused_at"); remove("paused_total_ms"); remove("cur_ex") }
            .put("rev", 4).put("last", JSONObject()).put("template_blocks", org.json.JSONArray())
        Plan.set(server, 0 to 0).put("status", "done").put("reps", 8)
        server.put("cur_ex", 1)
        val s = Plan.fromServer(local, server)
        assertEquals(4, Plan.rev(s)); assertEquals(1, Plan.cur(s))
        assertEquals("done", Plan.set(s, 0 to 0).optString("status"))
        assertEquals(5000, s.optLong("paused_total_ms")); assertFalse(s.has("last")); assertFalse(s.has("template_blocks"))
        server.put("cur_ex", JSONObject.NULL)                                       // il server non lo sa: resta quello locale
        assertEquals(Plan.cur(local), Plan.cur(Plan.fromServer(local, server)))
        assertEquals(-1, Plan.rev(JSONObject()))
    }

    @Test
    fun `la riga cambia l'obiettivo e la struttura risulta modificata`() {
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
    fun `numero di serie, si aggiungono copiando l'ultima e si tolgono solo quelle da fare`() {
        val s = Plan.start(template)
        val bench = Plan.ex(s, 0)
        Plan.setCount(bench, 3)
        assertEquals(3, Plan.sets(bench).length())
        assertEquals(70.0, Plan.set(s, 0 to 2).getDouble("target_weight_kg"), 0.0)   // copia l'ultima
        Plan.completeSet(s, 0, 0)
        Plan.setCount(bench, 1)                                                     // la serie già fatta resta
        assertEquals(1, Plan.sets(bench).length())
        assertEquals("done", Plan.set(s, 0 to 0).getString("status"))
    }

    @Test
    fun `fine e documento per il server`() {
        val s = Plan.start(template)
        Plan.finish(s, 12, "ok")
        assertEquals("completed", s.getString("status")); assertEquals(10, s.getInt("rpe"))
        val doc = Plan.toServer(s.put("synced", false))
        assertFalse(doc.has("id")); assertFalse(doc.has("synced")); assertTrue(doc.has("cur_ex"))   // per riprendere dalla dashboard
        assertEquals(7, doc.getInt("template_id"))
        assertFalse(doc.getJSONArray("exercises").getJSONObject(0).has("name"))
        assertNull(Plan.value(JSONObject(), "reps"))
        assertEquals(-1, Plan.cur(Plan.start(null)))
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

        val start = Instant.parse("2026-11-13T18:00:00Z").toEpochMilli()
        Plan.pause(s, start + 600_000)
        assertEquals(600_000, Plan.elapsedMs(s, start + 900_000))                   // fermo durante la pausa
        Plan.resumeWorkout(s, start + 900_000)
        assertEquals(660_000, Plan.elapsedMs(s, start + 960_000))
        assertFalse(Plan.toServer(s).has("paused_total_ms"))
    }

    @Test
    fun `annulla sulla prima serie torna all'esercizio precedente, anche dopo avanti per sbaglio`() {
        val s = Plan.start(template)
        Plan.completeSet(s, 0, 0, Instant.parse("2026-11-13T18:01:00Z"))
        Plan.completeExercise(s)                                                    // avanti sull'ultima serie: saltata
        assertEquals(1, Plan.cur(s))
        assertEquals("skipped", Plan.set(s, 0 to 1).getString("status"))
        assertTrue(Plan.undoLast(s))
        assertEquals(0, Plan.cur(s))
        assertEquals("planned", Plan.set(s, 0 to 1).getString("status"))           // di nuovo da fare
        assertEquals("done", Plan.set(s, 0 to 0).getString("status"))              // la serie fatta resta
        assertEquals(1, Plan.activeSet(Plan.ex(s, 0)))

        s.put("cur_ex", 2)                                                          // esercizi finiti: si torna all'ultimo
        Plan.completeExercise(s)
        assertEquals(-1, Plan.cur(s))
        assertTrue(Plan.undoLast(s))
        assertEquals(2, Plan.cur(s))
        assertFalse(Plan.undoLast(Plan.start(template)))                            // niente prima del primo
    }

    @Test
    fun `obiettivi cambiati sull'orologio valgono all'avvio del programma`() {
        assertEquals(listOf("Bench#0", "Press#0", "Raise#0", "Push#0"), Plan.exerciseKeys(template))
        val draft = Plan.draft(template)
        assertEquals(1, Plan.sets(Plan.ex(draft, 2)).length())                     // un solo giro nella bozza
        val press = Plan.ex(draft, 1)
        Plan.setCount(press, 3)
        Plan.setValue(Plan.sets(press).getJSONObject(2), "weight_kg", 25.0)
        val raise = Plan.ex(draft, 2)
        Plan.setValue(Plan.sets(raise).getJSONObject(0), "reps", 15.0)
        val ov = JSONObject().put("Press#0", Plan.templateSets(press)).put("Raise#0", Plan.templateSets(raise)).put("Tolto#0", Plan.templateSets(press))

        val s = Plan.start(Plan.withOverrides(template, ov))
        assertEquals(3, Plan.sets(Plan.ex(s, 1)).length())
        assertEquals(25.0, Plan.set(s, 1 to 2).getDouble("target_weight_kg"), 0.0)
        assertEquals(2, Plan.sets(Plan.ex(s, 2)).length())                         // i giri della superserie restano
        assertEquals(15, Plan.set(s, 2 to 1).getInt("target_reps"))
        assertEquals(2, Plan.sets(Plan.ex(s, 0)).length())                         // non toccato
        assertEquals(1, template.getJSONArray("blocks").getJSONObject(0).getJSONArray("exercises")
            .getJSONObject(1).getJSONArray("sets").length())                        // il programma originale non cambia
    }

    @Test
    fun `obiettivo leggibile`() {
        java.util.Locale.setDefault(java.util.Locale.ITALY)              // l'app mostra i decimali con la virgola
        assertEquals("8-12 rip. × 22,5 kg", Plan.target(JSONObject().put("target_reps", 8).put("target_reps_max", 12).put("target_weight_kg", 22.5)))
        assertEquals("libera", Plan.target(JSONObject()))
        assertEquals("30 s", Plan.target(JSONObject().put("target_duration_s", 30)))
    }

    @Test
    fun `il battito parte solo a sessione completata, la durata senza pause sempre`() {
        val s = Plan.start(template, Instant.parse("2026-11-13T18:00:00Z"))
        val t0 = Instant.parse("2026-11-13T18:00:00Z").toEpochMilli()
        s.put("paused_total_ms", 300_000)                                          // 5 min di pausa
        val hr = listOf(t0 to 100, t0 + 5_000 to 110)
        val live = Plan.outgoing(s, hr, 123.44, nowMs = t0 + 3_600_000)
        assertEquals(3300, live.getLong("active_s"))
        assertEquals(123.4, live.getDouble("calories"), 0.0)
        assertFalse(live.has("hr"))
        Plan.finish(s, 7, "", Instant.ofEpochMilli(t0 + 3_000_000))
        val done = Plan.outgoing(s, hr, null, nowMs = t0 + 9_999_999)
        assertEquals(2700, done.getLong("active_s"))                               // fino alla fine, non a "adesso"
        assertFalse(done.has("calories"))
        assertEquals(110, done.getJSONArray("hr").getJSONArray(1).getInt(1))
        assertTrue(Plan.sameVersion(done, JSONObject(s.toString()).put("synced", true)))
        s.put("notes", "cambiata")
        assertFalse(Plan.sameVersion(done, s))
    }

    @Test
    fun `zone come nella dashboard`() {
        assertEquals(0, HrZones.of(90, 190))
        assertEquals(1, HrZones.of(95, 190))
        assertEquals(3, HrZones.of(140, 190))
        assertEquals(5, HrZones.of(200, 190))
        val t0 = 0L
        val pts = listOf(t0 to 100, t0 + 10_000 to 140, t0 + 20_000 to 180, t0 + 120_000 to 90)
        val z = HrZones.times(pts, 190)
        assertEquals(10L, z[2])                                                    // 140 bpm = Z3
        assertEquals(10L, z[4])                                                    // 180 bpm = Z5
        assertEquals(30L, z[0])                                                    // sotto Z1 conta in Z1, buco limitato a 30 s
    }
}
