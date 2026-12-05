package io.github.andreadelorenzis.gymtracker

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.os.Build
import android.os.IBinder
import android.os.SystemClock
import android.os.VibrationEffect
import android.os.Vibrator
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import androidx.health.services.client.ExerciseUpdateCallback
import androidx.health.services.client.HealthServices
import androidx.health.services.client.data.Availability
import androidx.health.services.client.data.DataType
import androidx.health.services.client.data.ExerciseConfig
import androidx.health.services.client.data.ExerciseLapSummary
import androidx.health.services.client.data.ExerciseTrackedStatus
import androidx.health.services.client.data.ExerciseType
import androidx.health.services.client.data.ExerciseUpdate
import androidx.health.services.client.clearUpdateCallback
import androidx.health.services.client.endExercise
import androidx.health.services.client.getCapabilities
import androidx.health.services.client.getCurrentExerciseInfo
import androidx.health.services.client.pauseExercise
import androidx.health.services.client.resumeExercise
import androidx.health.services.client.startExercise
import androidx.wear.ongoing.OngoingActivity
import androidx.wear.ongoing.Status
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.time.Instant

/**
 * Foreground service during the workout:
 * - Wear OS "ongoing activity": the icon on the watch face and in the app list leads back to the workout,
 *   as for a run;
 * - measures heart rate and calories with Health Services ("weights" exercise), like the Samsung Health Exercise app, even
 *   with the screen off: average and max HR of each set, Data page, final summary, alert above the threshold.
 *   If Health Services is missing, or another app (e.g. Samsung Health) already has a workout in progress, it reads heart rate
 *   from the sensor, without calories;
 * - after a crash Android restarts it (START_STICKY): it resumes the Health Services exercise still active, or
 *   starts a new one adding the calories already saved. Heart rate stays in hr/<id>.csv, calories in the preferences.
 */
class WorkoutService : Service(), SensorEventListener {
    override fun onBind(intent: Intent?): IBinder? = null

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private var sessionId: String? = null
    private var measuring = false
    private var listening = false
    private var usingHs = false
    private var lastSaved = 0L
    private var lastAlert = 0L
    private var lastKcalSave = 0L
    private var polling = false

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val s = Store(this).active()
        if (s == null) { stopSelf(); return START_NOT_STICKY }
        val id = s.getString("id")
        if (id != sessionId) { sessionId = id; calories.value = Store(this).calories(id) }
        goForeground(s.optString("name", "Allenamento"), Instant.parse(s.getString("started_at")))
        startMeasuring(Plan.paused(s))
        startPolling()
        return START_STICKY
    }

    private fun goForeground(name: String, started: Instant) {
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(CHANNEL, "Allenamento in corso", NotificationManager.IMPORTANCE_LOW))
        val open = PendingIntent.getActivity(this, 0, Intent(this, WearActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val builder = NotificationCompat.Builder(this, CHANNEL)
            .setSmallIcon(R.drawable.ic_gym)
            .setContentTitle(name)
            .setContentText("Allenamento in corso")
            .setCategory(NotificationCompat.CATEGORY_WORKOUT)
            .setOngoing(true)
            .setSilent(true)
            .setContentIntent(open)
            .setForegroundServiceBehavior(NotificationCompat.FOREGROUND_SERVICE_IMMEDIATE)
        // the ongoing-activity timer starts from the beginning of the workout
        val base = SystemClock.elapsedRealtime() - (System.currentTimeMillis() - started.toEpochMilli()).coerceAtLeast(0)
        val status = Status.Builder()
            .addTemplate("#name# · #time#")
            .addPart("name", Status.TextPart(name))
            .addPart("time", Status.StopwatchPart(base))
            .build()
        OngoingActivity.Builder(applicationContext, NOTIFICATION_ID, builder)
            .setStaticIcon(R.drawable.ic_gym)
            .setTouchIntent(open)
            .setStatus(status)
            .build()
            .apply(applicationContext)
        val notification = builder.build()
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
                startForeground(NOTIFICATION_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_HEALTH)
            } else {
                startForeground(NOTIFICATION_ID, notification)
            }
        } catch (e: Exception) {
            Log.w(TAG, "servizio in primo piano non avviato", e)
        }
    }

    /** Every 5 s asks the phone whether the workout changed on the server (dashboard): so it updates by itself. */
    private fun startPolling() {
        if (polling) return
        polling = true
        scope.launch(Dispatchers.IO) {
            val store = Store(this@WorkoutService)
            while (isActive) {
                delay(5_000)
                if (store.active() == null) break
                runCatching { WearLink.poll(this@WorkoutService, store) }.onFailure { Log.w(TAG, "richiesta di aggiornamento non riuscita", it) }
            }
        }
    }

    private fun granted(p: String) = ContextCompat.checkSelfPermission(this, p) == PackageManager.PERMISSION_GRANTED

    private fun startMeasuring(paused: Boolean) {
        if (measuring) return
        if (!granted(HEART_RATE_PERMISSION)) { Log.i(TAG, "battito: permesso $HEART_RATE_PERMISSION non concesso"); return }
        measuring = true
        scope.launch {
            usingHs = runCatching { startHealthServices(paused) }.onFailure { Log.w(TAG, "Health Services non disponibile", it) }.getOrDefault(false)
            if (!usingHs) withContext(Dispatchers.Main) { startRawSensor() }
        }
    }

    // ---------- Health Services ----------

    private suspend fun startHealthServices(paused: Boolean): Boolean {
        val id = sessionId ?: return false
        val store = Store(this)
        val client = HealthServices.getClient(this).exerciseClient
        when (client.getCurrentExerciseInfo().exerciseTrackedStatus) {
            ExerciseTrackedStatus.OTHER_APP_IN_PROGRESS -> {
                Log.i(TAG, "un'altra app ha un allenamento in corso: non lo interrompo, uso il sensore")
                return false
            }
            ExerciseTrackedStatus.OWNED_EXERCISE_IN_PROGRESS -> {
                if (store.hasCaloriesBase(id)) {          // resume after a crash: the exercise is still active
                    client.setUpdateCallback(callback)
                    Log.i(TAG, "esercizio ripreso")
                    return true
                }
                client.endExercise()                      // left over from a previous workout
            }
        }
        val caps = client.getCapabilities()
        val type = listOf(ExerciseType.WEIGHTLIFTING, ExerciseType.STRENGTH_TRAINING, ExerciseType.WORKOUT)
            .firstOrNull { it in caps.supportedExerciseTypes } ?: return false
        val supported = caps.getExerciseTypeCapabilities(type).supportedDataTypes
        if (DataType.HEART_RATE_BPM !in supported) return false
        val types = buildSet<DataType<*, *>> {
            add(DataType.HEART_RATE_BPM)
            // calories require activity recognition
            if (DataType.CALORIES_TOTAL in supported && granted(Manifest.permission.ACTIVITY_RECOGNITION)) add(DataType.CALORIES_TOTAL)
        }
        store.saveCaloriesBase(id, store.calories(id) ?: 0.0)   // new exercise: the calories already counted are added
        client.setUpdateCallback(callback)
        client.startExercise(ExerciseConfig.builder(type).setDataTypes(types)
            .setIsAutoPauseAndResumeEnabled(false).setIsGpsEnabled(false).build())
        if (paused) client.pauseExercise()
        Log.i(TAG, "esercizio avviato: $type, dati $types")
        return true
    }

    private val callback = object : ExerciseUpdateCallback {
        override fun onExerciseUpdateReceived(update: ExerciseUpdate) {
            val boot = Instant.ofEpochMilli(System.currentTimeMillis() - SystemClock.elapsedRealtime())
            update.latestMetrics.getData(DataType.HEART_RATE_BPM).forEach { p ->
                onBpm(p.getTimeInstant(boot).toEpochMilli(), p.value.toInt())
            }
            update.latestMetrics.getData(DataType.CALORIES_TOTAL)?.let { onCalories(it.total) }
        }

        override fun onLapSummaryReceived(lapSummary: ExerciseLapSummary) {}
        override fun onRegistered() {}
        override fun onRegistrationFailed(throwable: Throwable) { Log.w(TAG, "callback non registrata", throwable) }
        override fun onAvailabilityChanged(dataType: DataType<*, *>, availability: Availability) {}
    }

    private fun onCalories(exerciseTotal: Double) {
        val id = sessionId ?: return
        val store = Store(this)
        val total = store.caloriesBase(id) + exerciseTotal
        calories.value = total
        val now = System.currentTimeMillis()
        if (now - lastKcalSave >= 30_000) { lastKcalSave = now; store.saveCalories(id, total) }
    }

    // ---------- sensor (fallback) ----------

    private fun startRawSensor() {
        if (listening) return
        val sm = getSystemService(SensorManager::class.java) ?: return
        val sensor = sm.getDefaultSensor(Sensor.TYPE_HEART_RATE)
        if (sensor == null) { Log.i(TAG, "battito: nessun sensore"); return }
        listening = sm.registerListener(this, sensor, SensorManager.SENSOR_DELAY_NORMAL)
        Log.i(TAG, "battito: ${sensor.name} registrato=$listening")
    }

    override fun onSensorChanged(e: SensorEvent) {
        val bpm = e.values.firstOrNull()?.toInt() ?: return
        onBpm(System.currentTimeMillis(), bpm)
    }

    override fun onAccuracyChanged(s: Sensor?, a: Int) {}

    // ---------- heart rate: sets, file, alert ----------

    private fun onBpm(ts: Long, bpm: Int) {
        if (bpm !in 30..230) return
        heartRate.value = bpm
        synchronized(log) { log += ts to bpm; if (log.size > 20_000) log.removeAt(0) }
        val store = Store(this)
        // one point every 5 s: chart, Data page and upload to the phone at the end of the workout
        sessionId?.let { id -> if (ts - lastSaved >= 5_000) { lastSaved = ts; runCatching { store.appendHr(id, ts, bpm) } } }
        val limit = store.hrAlert
        val now = System.currentTimeMillis()
        if (limit > 0 && bpm >= limit && now - lastAlert > 60_000) {
            lastAlert = now
            getSystemService(Vibrator::class.java)?.vibrate(VibrationEffect.createWaveform(longArrayOf(0, 300, 150, 300, 150, 300), -1))
        }
    }

    override fun onDestroy() {
        getSystemService(SensorManager::class.java)?.unregisterListener(this)
        listening = false
        sessionId?.let { id -> calories.value?.let { Store(this).saveCalories(id, it) } }
        if (usingHs) {
            val client = HealthServices.getClient(applicationContext).exerciseClient
            CoroutineScope(Dispatchers.Default).launch {
                runCatching { client.clearUpdateCallback(callback) }
                runCatching { client.endExercise() }.onFailure { Log.w(TAG, "fine esercizio non riuscita", it) }
            }
        }
        scope.cancel()
        heartRate.value = null
        calories.value = null
        super.onDestroy()
    }

    companion object {
        private const val TAG = "GymService"
        private const val CHANNEL = "workout"
        private const val NOTIFICATION_ID = 7

        /** Android 16 (Wear OS 6) replaces BODY_SENSORS with the health permission for heart rate. */
        val HEART_RATE_PERMISSION: String =
            if (Build.VERSION.SDK_INT >= 36) "android.permission.health.READ_HEART_RATE" else Manifest.permission.BODY_SENSORS

        val heartRate = MutableStateFlow<Int?>(null)
        /** Calories of the workout in progress; null if the watch does not measure them. */
        val calories = MutableStateFlow<Double?>(null)
        private val log = mutableListOf<Pair<Long, Int>>()

        /** Average and max HR between two instants (for the set just completed). */
        fun hrBetween(fromMs: Long, toMs: Long): Pair<Double, Int>? = synchronized(log) {
            val v = log.filter { it.first in fromMs..toMs }.map { it.second }
            if (v.isEmpty()) null else v.average() to v.max()
        }

        /** Saves the latest calories right away (before the final upload). */
        fun flushCalories(store: Store, id: String) { calories.value?.let { store.saveCalories(id, it) } }

        /** Pause and resume of the workout: the Health Services exercise too (if it is ours). */
        fun setPaused(context: Context, paused: Boolean) {
            val app = context.applicationContext
            CoroutineScope(Dispatchers.Default).launch {
                runCatching {
                    val client = HealthServices.getClient(app).exerciseClient
                    if (client.getCurrentExerciseInfo().exerciseTrackedStatus == ExerciseTrackedStatus.OWNED_EXERCISE_IN_PROGRESS) {
                        if (paused) client.pauseExercise() else client.resumeExercise()
                    }
                }.onFailure { Log.w(TAG, "pausa/ripresa non riuscita", it) }
            }
        }

        fun start(context: Context) {
            runCatching { ContextCompat.startForegroundService(context, Intent(context, WorkoutService::class.java)) }
                .onFailure { Log.w(TAG, "avvio non riuscito", it) }
        }

        fun stop(context: Context) {
            context.stopService(Intent(context, WorkoutService::class.java))
        }
    }
}
