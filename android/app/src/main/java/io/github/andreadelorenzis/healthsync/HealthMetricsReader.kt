package io.github.andreadelorenzis.healthsync

import com.samsung.android.sdk.health.data.HealthDataStore
import com.samsung.android.sdk.health.data.data.HealthDataPoint
import com.samsung.android.sdk.health.data.data.entries.HeartRate
import com.samsung.android.sdk.health.data.data.entries.SleepSession
import com.samsung.android.sdk.health.data.permission.AccessType
import com.samsung.android.sdk.health.data.permission.Permission
import com.samsung.android.sdk.health.data.request.DataType
import com.samsung.android.sdk.health.data.request.DataTypes
import com.samsung.android.sdk.health.data.request.InstantTimeFilter
import com.samsung.android.sdk.health.data.request.LocalDateFilter
import com.samsung.android.sdk.health.data.request.LocalTimeFilter
import com.samsung.android.sdk.health.data.request.LocalTimeGroup
import com.samsung.android.sdk.health.data.request.LocalTimeGroupUnit
import com.samsung.android.sdk.health.data.request.Ordering
import com.samsung.android.sdk.health.data.request.ReadDataRequest
import org.json.JSONArray
import org.json.JSONObject
import java.time.Instant
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.ZoneId

val PERM_SLEEP: Permission = Permission.of(DataTypes.SLEEP, AccessType.READ)
val PERM_HEART_RATE: Permission = Permission.of(DataTypes.HEART_RATE, AccessType.READ)
val PERM_STEPS: Permission = Permission.of(DataTypes.STEPS, AccessType.READ)
val PERM_BODY: Permission = Permission.of(DataTypes.BODY_COMPOSITION, AccessType.READ)
val PERM_SPO2: Permission = Permission.of(DataTypes.BLOOD_OXYGEN, AccessType.READ)
val PERM_SKIN_TEMP: Permission = Permission.of(DataTypes.SKIN_TEMPERATURE, AccessType.READ)
val PERM_FLOORS: Permission = Permission.of(DataTypes.FLOORS_CLIMBED, AccessType.READ)
val PERM_ENERGY: Permission = Permission.of(DataTypes.ENERGY_SCORE, AccessType.READ)

/** Permessi per sonno e metriche, con l'etichetta mostrata nella schermata dei permessi. */
val HEALTH_PERMISSIONS: List<Pair<String, Permission>> = listOf(
    "Sonno" to PERM_SLEEP, "Frequenza cardiaca" to PERM_HEART_RATE, "Passi" to PERM_STEPS,
    "Peso e composizione corporea" to PERM_BODY, "Ossigeno nel sangue" to PERM_SPO2,
    "Temperatura cutanea" to PERM_SKIN_TEMP, "Piani saliti" to PERM_FLOORS, "Punteggio energia" to PERM_ENERGY,
)

/** Tutti i permessi chiesti dall'app: allenamenti + sonno e metriche. */
val ALL_PERMISSIONS: Set<Permission> = SHD_PERMISSIONS + HEALTH_PERMISSIONS.map { it.second }

private const val PAGE = 500
private const val MAX_PAGES = 200

/**
 * Legge sonno e metriche di salute da Samsung Health e li trasforma nei payload di
 * POST /api/ingest/sleep e /api/ingest/metrics. Le metriche giornaliere (passi, piani, punteggio energia)
 * usano come istante la mezzanotte del giorno locale scritta senza fuso, come fa l'import dell'export.
 */
class HealthMetricsReader(private val store: HealthDataStore) {

    private val zone = ZoneId.systemDefault()

    private suspend fun readAll(
        since: Instant, until: Instant, builder: () -> ReadDataRequest.DualTimeBuilder<HealthDataPoint>,
    ): List<HealthDataPoint> {
        val out = mutableListOf<HealthDataPoint>()
        var token: String? = null
        var pages = 0
        do {
            val b = builder().setInstantTimeFilter(InstantTimeFilter.of(since, until))
                .setOrdering(Ordering.ASC).setPageSize(PAGE)
            token?.let { b.setPageToken(it) }
            val resp = store.readData(b.build())
            out += resp.dataList
            val next = resp.pageToken
            if (next.isNullOrEmpty() || next == token) break
            token = next
        } while (++pages < MAX_PAGES)
        return out
    }

    // ---------- sonno ----------

    suspend fun sleep(since: Instant, until: Instant): JSONArray {
        val out = JSONArray()
        readAll(since, until) { DataTypes.SLEEP.readDataRequestBuilder }.forEach { p ->
            val sessions: List<SleepSession> = p.getValue(DataType.SleepType.SESSIONS) ?: emptyList()
            val score: Int? = p.getValue(DataType.SleepType.SLEEP_SCORE)
            if (sessions.isEmpty()) {
                val start = p.startTime
                val end = p.endTime ?: return@forEach
                out.put(sleepJson("shd:${p.uid}", start, end, null, score, emptyList()))
            }
            sessions.forEachIndexed { i, s ->
                val id = if (sessions.size > 1) "shd:${p.uid}:$i" else "shd:${p.uid}"
                out.put(sleepJson(id, s.startTime, s.endTime, s.duration?.toMinutes()?.toDouble(), score, s.stages ?: emptyList()))
            }
        }
        return out
    }

    private fun sleepJson(
        id: String, start: Instant, end: Instant, minutes: Double?, score: Int?, stages: List<SleepSession.SleepStage>,
    ): JSONObject {
        val json = JSONObject().put("external_id", id).put("source", SOURCE)
            .put("start_time", start.toString()).put("end_time", end.toString())
        minutes?.takeIf { it > 0 }?.let { json.put("duration_min", it) }
        score?.takeIf { it in 1..100 }?.let { json.put("score", it) }
        val arr = JSONArray()
        stages.forEach { st ->
            val name = when (st.stage) {
                DataType.SleepType.StageType.AWAKE -> "awake"
                DataType.SleepType.StageType.LIGHT -> "light"
                DataType.SleepType.StageType.DEEP -> "deep"
                DataType.SleepType.StageType.REM -> "rem"
                else -> null
            } ?: return@forEach
            arr.put(JSONObject().put("start", st.startTime.toString()).put("end", st.endTime.toString()).put("stage", name))
        }
        json.put("stages", arr)
        return json
    }

    // ---------- metriche ----------

    private fun point(metric: String, t: String, value: Double) =
        JSONObject().put("metric", metric).put("t", t).put("value", value)

    private fun midnight(d: LocalDate) = d.atStartOfDay().toString() + ":00"   // es. 2026-11-12T00:00:00

    /** Legge le metriche per cui c'è il permesso. [granted] = permessi concessi. */
    suspend fun metrics(since: Instant, until: Instant, granted: Set<Permission>): JSONArray {
        val out = JSONArray()
        if (PERM_HEART_RATE in granted) {
            readAll(since, until) { DataTypes.HEART_RATE.readDataRequestBuilder }.forEach { p ->
                val series: List<HeartRate> = p.getValue(DataType.HeartRateType.SERIES_DATA) ?: emptyList()
                if (series.isNotEmpty()) series.forEach { h ->
                    if (h.heartRate in 25f..250f) out.put(point("heart_rate", h.startTime.toString(), h.heartRate.toDouble()))
                } else p.getValue(DataType.HeartRateType.HEART_RATE)?.takeIf { it in 25f..250f }?.let {
                    out.put(point("heart_rate", p.startTime.toString(), it.toDouble()))
                }
            }
        }
        if (PERM_BODY in granted) {
            val fields = listOf(
                "weight" to DataType.BodyCompositionType.WEIGHT, "height" to DataType.BodyCompositionType.HEIGHT,
                "body_fat" to DataType.BodyCompositionType.BODY_FAT, "body_fat_mass" to DataType.BodyCompositionType.BODY_FAT_MASS,
                "skeletal_muscle_mass" to DataType.BodyCompositionType.SKELETAL_MUSCLE_MASS,
                "muscle_mass" to DataType.BodyCompositionType.MUSCLE_MASS, "fat_free_mass" to DataType.BodyCompositionType.FAT_FREE_MASS,
                "total_body_water" to DataType.BodyCompositionType.TOTAL_BODY_WATER, "bmi" to DataType.BodyCompositionType.BODY_MASS_INDEX,
            )
            readAll(since, until) { DataTypes.BODY_COMPOSITION.readDataRequestBuilder }.forEach { p ->
                fields.forEach { (name, field) ->
                    p.getValue(field)?.takeIf { it > 0f }?.let { out.put(point(name, p.startTime.toString(), it.toDouble())) }
                }
                p.getValue(DataType.BodyCompositionType.BASAL_METABOLIC_RATE)?.takeIf { it > 0 }?.let {
                    out.put(point("basal_metabolic_rate", p.startTime.toString(), it.toDouble()))
                }
            }
        }
        if (PERM_SPO2 in granted) {
            readAll(since, until) { DataTypes.BLOOD_OXYGEN.readDataRequestBuilder }.forEach { p ->
                p.getValue(DataType.BloodOxygenType.OXYGEN_SATURATION)?.takeIf { it in 50f..100f }?.let {
                    out.put(point("blood_oxygen", p.startTime.toString(), it.toDouble()))
                }
            }
        }
        if (PERM_SKIN_TEMP in granted) {
            readAll(since, until) { DataTypes.SKIN_TEMPERATURE.readDataRequestBuilder }.forEach { p ->
                p.getValue(DataType.SkinTemperatureType.SKIN_TEMPERATURE)?.takeIf { it in 20f..45f }?.let {
                    out.put(point("skin_temperature", p.startTime.toString(), it.toDouble()))
                }
            }
        }
        if (PERM_ENERGY in granted) {
            // il punteggio energia è giornaliero: si legge per data locale
            val req = DataTypes.ENERGY_SCORE.readDataRequestBuilder
                .setLocalDateFilter(LocalDateFilter.of(since.atZone(zone).toLocalDate(), until.atZone(zone).toLocalDate()))
                .setPageSize(PAGE).build()
            store.readData(req).dataList.forEach { p ->
                p.getValue(DataType.EnergyScoreType.ENERGY_SCORE)?.takeIf { it in 0f..100f }?.let {
                    out.put(point("energy_score", midnight(p.startTime.atZone(zone).toLocalDate()), it.toDouble()))
                }
            }
        }
        // passi e piani: totali per giorno locale, calcolati da Samsung Health
        val from = LocalDateTime.ofInstant(since, zone).toLocalDate().atStartOfDay()
        val to = LocalDateTime.ofInstant(until, zone)
        val daily = LocalTimeGroup.of(LocalTimeGroupUnit.DAILY, 1)
        if (PERM_STEPS in granted) {
            val req = DataType.StepsType.TOTAL.requestBuilder
                .setLocalTimeFilterWithGroup(LocalTimeFilter.of(from, to), daily).build()
            store.aggregateData(req).dataList.forEach { a ->
                val v = a.value ?: return@forEach
                out.put(point("steps", midnight(a.startTime.atZone(zone).toLocalDate()), v.toDouble()))
            }
        }
        if (PERM_FLOORS in granted) {
            val req = DataType.FloorsClimbedType.TOTAL.requestBuilder
                .setLocalTimeFilterWithGroup(LocalTimeFilter.of(from, to), daily).build()
            store.aggregateData(req).dataList.forEach { a ->
                val v = a.value ?: return@forEach
                out.put(point("floors", midnight(a.startTime.atZone(zone).toLocalDate()), v.toDouble()))
            }
        }
        return out
    }
}
