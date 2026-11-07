package it.andrea.healthsync

import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.permission.HealthPermission
import androidx.health.connect.client.records.DistanceRecord
import androidx.health.connect.client.records.ElevationGainedRecord
import androidx.health.connect.client.records.ExerciseRouteResult
import androidx.health.connect.client.records.ExerciseSessionRecord
import androidx.health.connect.client.records.HeartRateRecord
import androidx.health.connect.client.records.Record
import androidx.health.connect.client.records.SpeedRecord
import androidx.health.connect.client.records.StepsRecord
import androidx.health.connect.client.records.TotalCaloriesBurnedRecord
import androidx.health.connect.client.records.metadata.DataOrigin
import androidx.health.connect.client.request.AggregateRequest
import androidx.health.connect.client.request.ReadRecordsRequest
import androidx.health.connect.client.time.TimeRangeFilter
import org.json.JSONArray
import org.json.JSONObject
import java.time.Instant
import kotlin.reflect.KClass

val RUN_TYPES = mapOf(
    ExerciseSessionRecord.EXERCISE_TYPE_RUNNING to "running",
    ExerciseSessionRecord.EXERCISE_TYPE_RUNNING_TREADMILL to "treadmill",
)

/** Permessi richiesti. Quelli "speciali" sono stringhe: se il telefono non li supporta vengono ignorati. */
val HC_PERMISSIONS = setOf(
    HealthPermission.getReadPermission(ExerciseSessionRecord::class),
    HealthPermission.getReadPermission(HeartRateRecord::class),
    HealthPermission.getReadPermission(DistanceRecord::class),
    HealthPermission.getReadPermission(SpeedRecord::class),
    HealthPermission.getReadPermission(StepsRecord::class),
    HealthPermission.getReadPermission(TotalCaloriesBurnedRecord::class),
    HealthPermission.getReadPermission(ElevationGainedRecord::class),
    "android.permission.health.READ_EXERCISE_ROUTES",
    "android.permission.health.READ_HEALTH_DATA_IN_BACKGROUND",
    "android.permission.health.READ_HEALTH_DATA_HISTORY",
)

class HealthConnectReader(private val client: HealthConnectClient) {

    suspend fun runningSessions(since: Instant, until: Instant): List<ExerciseSessionRecord> =
        readAll(ExerciseSessionRecord::class, since, until, null)
            .filter { it.exerciseType in RUN_TYPES }

    private suspend fun <T : Record> readAll(
        type: KClass<T>, start: Instant, end: Instant, origin: DataOrigin?,
    ): List<T> {
        val out = mutableListOf<T>()
        var token: String? = null
        do {
            val resp = client.readRecords(
                ReadRecordsRequest(
                    recordType = type,
                    timeRangeFilter = TimeRangeFilter.between(start, end),
                    dataOriginFilter = setOfNotNull(origin),
                    pageToken = token,
                )
            )
            out += resp.records
            token = resp.pageToken
        } while (token != null)
        return out
    }

    /** Prima prova con la stessa app che ha scritto la sessione (Samsung Health), poi con tutte. */
    private suspend fun <T : Record> readForSession(type: KClass<T>, s: ExerciseSessionRecord): List<T> =
        try {
            readAll(type, s.startTime, s.endTime, s.metadata.dataOrigin)
                .ifEmpty { readAll(type, s.startTime, s.endTime, null) }
        } catch (e: SecurityException) {
            emptyList() // permesso per questo tipo non concesso: lo saltiamo
        }

    /** Trasforma una sessione in JSON nel formato atteso da POST /api/ingest/runs. */
    suspend fun toPayload(s: ExerciseSessionRecord): JSONObject {
        val json = JSONObject()
            .put("external_id", "hc:${s.metadata.id}")
            .put("source", "health_connect")
            .put("start_time", s.startTime.toString())
            .put("end_time", s.endTime.toString())
            .put("exercise_type", RUN_TYPES[s.exerciseType] ?: "running")
        s.title?.let { json.put("title", it) }

        // totali aggregati, filtrati per l'app d'origine per non contare doppio
        try {
            val agg = client.aggregate(
                AggregateRequest(
                    metrics = setOf(
                        DistanceRecord.DISTANCE_TOTAL,
                        StepsRecord.COUNT_TOTAL,
                        TotalCaloriesBurnedRecord.ENERGY_TOTAL,
                        ElevationGainedRecord.ELEVATION_GAINED_TOTAL,
                    ),
                    timeRangeFilter = TimeRangeFilter.between(s.startTime, s.endTime),
                    dataOriginFilter = setOf(s.metadata.dataOrigin),
                )
            )
            agg[DistanceRecord.DISTANCE_TOTAL]?.let { json.put("distance_m", it.inMeters) }
            agg[StepsRecord.COUNT_TOTAL]?.let { json.put("steps", it) }
            agg[TotalCaloriesBurnedRecord.ENERGY_TOTAL]?.let { json.put("calories", it.inKilocalories) }
            agg[ElevationGainedRecord.ELEVATION_GAINED_TOTAL]?.let { json.put("elevation_gain_m", it.inMeters) }
        } catch (e: SecurityException) {
            // manca qualche permesso: proseguiamo con quello che abbiamo
        }

        val hr = JSONArray()
        readForSession(HeartRateRecord::class, s).flatMap { it.samples }
            .filter { it.time >= s.startTime && it.time <= s.endTime }
            .sortedBy { it.time }
            .forEach { hr.put(JSONObject().put("t", it.time.toString()).put("bpm", it.beatsPerMinute)) }
        json.put("hr", hr)

        val speed = JSONArray()
        readForSession(SpeedRecord::class, s).flatMap { it.samples }
            .filter { it.time >= s.startTime && it.time <= s.endTime }
            .sortedBy { it.time }
            .forEach { speed.put(JSONObject().put("t", it.time.toString()).put("mps", it.speed.inMetersPerSecond)) }
        json.put("speed", speed)

        val route = JSONArray()
        val routeResult = s.exerciseRouteResult
        if (routeResult is ExerciseRouteResult.Data) {
            routeResult.exerciseRoute.route.forEach { p ->
                val pt = JSONObject().put("t", p.time.toString()).put("lat", p.latitude).put("lon", p.longitude)
                p.altitude?.let { pt.put("alt", it.inMeters) }
                route.put(pt)
            }
        }
        json.put("route", route)
        json.put("route_status", routeResult.javaClass.simpleName) // diagnostica: Data / NoData / ConsentRequired
        return json
    }
}
