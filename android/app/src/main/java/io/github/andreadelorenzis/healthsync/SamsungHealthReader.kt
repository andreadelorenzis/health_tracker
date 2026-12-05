package io.github.andreadelorenzis.healthsync

import com.samsung.android.sdk.health.data.HealthDataStore
import com.samsung.android.sdk.health.data.data.HealthDataPoint
import com.samsung.android.sdk.health.data.data.entries.ExerciseSession
import com.samsung.android.sdk.health.data.permission.AccessType
import com.samsung.android.sdk.health.data.permission.Permission
import com.samsung.android.sdk.health.data.request.DataType
import com.samsung.android.sdk.health.data.request.DataType.ExerciseType.PredefinedExerciseType
import com.samsung.android.sdk.health.data.request.DataTypes
import com.samsung.android.sdk.health.data.request.InstantTimeFilter
import com.samsung.android.sdk.health.data.request.Ordering
import org.json.JSONArray
import org.json.JSONObject
import java.time.Instant
import kotlin.math.roundToInt

/** Source name on the server (runsource table): different from "samsung_export" of the ZIP import. */
const val SOURCE = "samsung_health"

val PERM_EXERCISE: Permission = Permission.of(DataTypes.EXERCISE, AccessType.READ)
val PERM_ROUTE: Permission = Permission.of(DataTypes.EXERCISE_LOCATION, AccessType.READ)
val SHD_PERMISSIONS: Set<Permission> = setOf(PERM_EXERCISE, PERM_ROUTE)

private const val PAGE_SIZE = 10   // workouts with GPS are heavy: small pages
private const val MAX_PAGES = 100  // safety limit against anomalous page tokens

/** Samsung Health type -> server type (same names as the ZIP export import). */
private val STRENGTH = setOf<PredefinedExerciseType?>(
    PredefinedExerciseType.WEIGHT_MACHINE, PredefinedExerciseType.CIRCUIT_TRAINING,
    PredefinedExerciseType.BENCH_PRESS, PredefinedExerciseType.SQUATS, PredefinedExerciseType.DEADLIFTS,
    PredefinedExerciseType.LUNGES, PredefinedExerciseType.LEG_PRESSES, PredefinedExerciseType.LEG_EXTENSIONS,
    PredefinedExerciseType.LEG_CURLS, PredefinedExerciseType.BACK_EXTENSIONS, PredefinedExerciseType.LAT_PULLDOWNS,
    PredefinedExerciseType.SHOULDER_PRESSES, PredefinedExerciseType.FRONT_RAISES, PredefinedExerciseType.LATERAL_RAISES,
    PredefinedExerciseType.ARM_CURLS, PredefinedExerciseType.ARM_EXTENSIONS, PredefinedExerciseType.PUSH_UPS,
    PredefinedExerciseType.PULL_UPS, PredefinedExerciseType.SIT_UPS, PredefinedExerciseType.CRUNCH,
    PredefinedExerciseType.LEG_RAISES, PredefinedExerciseType.PLANK, PredefinedExerciseType.BURPEES,
)

fun typeName(t: PredefinedExerciseType?): String = when (t) {
    PredefinedExerciseType.RUNNING, PredefinedExerciseType.TRACK_RUNNING -> "running"
    PredefinedExerciseType.TREADMILL -> "treadmill"
    PredefinedExerciseType.WALKING -> "walking"
    PredefinedExerciseType.HIKING, PredefinedExerciseType.BACKPACKING -> "hiking"
    PredefinedExerciseType.BIKING, PredefinedExerciseType.MOUNTAIN_BIKING,
    PredefinedExerciseType.STATIONARY_BIKING -> "cycling"
    PredefinedExerciseType.POOL_SWIMMING, PredefinedExerciseType.OPEN_WATER_SWIMMING -> "swimming"
    PredefinedExerciseType.YOGA, PredefinedExerciseType.PILATES -> "yoga"
    PredefinedExerciseType.ELLIPTICAL -> "elliptical"
    in STRENGTH -> "strength"
    else -> "other"
}

/**
 * Reads workouts directly from Samsung Health (Samsung Health Data SDK, developer mode).
 * Each workout already contains totals, heart rate, speed and route: one read per page,
 * not one per data type as with Health Connect.
 */
class SamsungHealthReader(private val store: HealthDataStore) {

    suspend fun workouts(since: Instant, until: Instant): List<HealthDataPoint> {
        val out = mutableListOf<HealthDataPoint>()
        var token: String? = null
        var pages = 0
        do {
            val builder = DataTypes.EXERCISE.readDataRequestBuilder
                .setInstantTimeFilter(InstantTimeFilter.of(since, until))
                .setOrdering(Ordering.ASC)
                .setPageSize(PAGE_SIZE)
            token?.let { builder.setPageToken(it) }
            val resp = store.readData(builder.build())
            out += resp.dataList
            val next = resp.pageToken
            if (next.isNullOrEmpty() || next == token) break
            token = next
        } while (++pages < MAX_PAGES)
        return out
    }

    /** A workout can contain several sessions (e.g. multisport): one activity per session. */
    fun toPayloads(p: HealthDataPoint): List<JSONObject> {
        val sessions: List<ExerciseSession> = p.getValue(DataType.ExerciseType.SESSIONS) ?: emptyList()
        val pointType: PredefinedExerciseType? = p.getValue(DataType.ExerciseType.EXERCISE_TYPE)
        val pointTitle: String? = p.getValue(DataType.ExerciseType.CUSTOM_TITLE)
        return sessions.mapIndexed { i, s ->
            val id = if (sessions.size > 1) "shd:${p.uid}:$i" else "shd:${p.uid}"
            payload(id, s, s.exerciseType ?: pointType, s.customTitle ?: pointTitle)
        }
    }

    private fun payload(id: String, s: ExerciseSession, type: PredefinedExerciseType?, title: String?): JSONObject {
        val json = JSONObject()
            .put("external_id", id)
            .put("source", SOURCE)
            .put("start_time", s.startTime.toString())
            .put("end_time", s.endTime.toString())
            .put("exercise_type", typeName(type))
            .put("auto_detected", s.autoDetected == true)
        title?.takeIf { it.isNotBlank() }?.let { json.put("title", it) }
        s.distance?.takeIf { it > 0 }?.let { json.put("distance_m", it.toDouble()) }
        s.calories.takeIf { it > 0 }?.let { json.put("calories", it.toDouble()) }
        s.altitudeGain?.let { json.put("elevation_gain_m", it.toDouble()) }
        s.duration?.let { json.put("duration_s", it.seconds.toDouble()) }
        s.meanHeartRate?.takeIf { it > 0 }?.let { json.put("avg_hr", it.toDouble()) }
        s.maxHeartRate?.takeIf { it > 0 }?.let { json.put("max_hr", it.toDouble()) }
        // steps (the strides counted by the watch) and average cadence, the same one Samsung Health shows
        if (s.countType == DataType.ExerciseType.CountType.STRIDE) s.count?.takeIf { it > 0 }?.let { json.put("steps", it) }
        s.meanCadence?.takeIf { it > 0 && it < 300 }?.let { json.put("avg_cadence", it.toDouble()) }

        // same validation limits as the server: an out-of-range value would get the whole batch rejected
        val log = s.log ?: emptyList()
        val hr = JSONArray()
        log.forEach { l ->
            val bpm = l.heartRate?.roundToInt() ?: return@forEach
            if (bpm in 21..259) hr.put(JSONObject().put("t", l.timestamp.toString()).put("bpm", bpm))
        }
        json.put("hr", hr)

        val speed = JSONArray()
        log.forEach { l ->
            val mps = l.speed ?: return@forEach
            if (mps >= 0f && mps < 15f) speed.put(JSONObject().put("t", l.timestamp.toString()).put("mps", mps.toDouble()))
        }
        json.put("speed", speed)

        val cadence = JSONArray()
        log.forEach { l ->
            val spm = l.cadence ?: return@forEach
            if (spm > 0f && spm < 300f) cadence.put(JSONObject().put("t", l.timestamp.toString()).put("spm", spm.toDouble()))
        }
        json.put("cadence", cadence)

        // extra metrics (same keys as the export import; running technique and VO2max are not exposed by the SDK)
        val extra = JSONObject()
        fun put(key: String, v: Float?) { if (v != null && v != 0f && !v.isNaN()) extra.put(key, v.toDouble()) }
        put("max_cadence", s.maxCadence)
        put("max_speed_mps", s.maxSpeed)
        put("min_hr", s.minHeartRate)
        put("altitude_loss_m", s.altitudeLoss)
        put("max_altitude_m", s.maxAltitude)
        put("min_altitude_m", s.minAltitude)
        put("incline_distance_m", s.inclineDistance)
        put("decline_distance_m", s.declineDistance)
        put("mean_power_w", s.meanPower)
        put("max_power_w", s.maxPower)
        json.put("extra_metrics", extra)

        val route = JSONArray()
        (s.route ?: emptyList()).forEach { p ->
            val pt = JSONObject().put("t", p.timestamp.toString())
                .put("lat", p.latitude.toDouble()).put("lon", p.longitude.toDouble())
            p.altitude?.let { pt.put("alt", it.toDouble()) }
            route.put(pt)
        }
        json.put("route", route)
        return json
    }
}
