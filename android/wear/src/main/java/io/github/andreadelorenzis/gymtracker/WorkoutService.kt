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
 * Servizio in primo piano durante l'allenamento:
 * - "attività in corso" di Wear OS: l'icona sul quadrante e nella schermata delle app riporta all'allenamento,
 *   come per la corsa;
 * - misura battito e calorie con Health Services (esercizio "pesi"), come l'app Allenamento di Samsung Health, anche
 *   a schermo spento: FC media e massima di ogni serie, pagina Dati, riepilogo finale, avviso sopra la soglia.
 *   Se Health Services non c'è, o un'altra app (es. Samsung Health) ha già un allenamento in corso, legge il battito
 *   dal sensore, senza calorie;
 * - dopo un crash Android lo riavvia (START_STICKY): riprende l'esercizio di Health Services ancora attivo, oppure ne
 *   avvia uno nuovo sommando le calorie già salvate. Il battito resta in hr/<id>.csv, le calorie nelle preferenze.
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
        // il cronometro dell'attività in corso parte dall'inizio dell'allenamento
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

    /** Ogni 5 s chiede al telefono se l'allenamento è cambiato sul server (dashboard): così si aggiorna da solo. */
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
                if (store.hasCaloriesBase(id)) {          // ripresa dopo un crash: l'esercizio è ancora attivo
                    client.setUpdateCallback(callback)
                    Log.i(TAG, "esercizio ripreso")
                    return true
                }
                client.endExercise()                      // rimasto da un allenamento precedente
            }
        }
        val caps = client.getCapabilities()
        val type = listOf(ExerciseType.WEIGHTLIFTING, ExerciseType.STRENGTH_TRAINING, ExerciseType.WORKOUT)
            .firstOrNull { it in caps.supportedExerciseTypes } ?: return false
        val supported = caps.getExerciseTypeCapabilities(type).supportedDataTypes
        if (DataType.HEART_RATE_BPM !in supported) return false
        val types = buildSet<DataType<*, *>> {
            add(DataType.HEART_RATE_BPM)
            // le calorie richiedono il riconoscimento attività
            if (DataType.CALORIES_TOTAL in supported && granted(Manifest.permission.ACTIVITY_RECOGNITION)) add(DataType.CALORIES_TOTAL)
        }
        store.saveCaloriesBase(id, store.calories(id) ?: 0.0)   // nuovo esercizio: le calorie già contate si sommano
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

    // ---------- sensore (riserva) ----------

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

    // ---------- battito: serie, file, avviso ----------

    private fun onBpm(ts: Long, bpm: Int) {
        if (bpm !in 30..230) return
        heartRate.value = bpm
        synchronized(log) { log += ts to bpm; if (log.size > 20_000) log.removeAt(0) }
        val store = Store(this)
        // un punto ogni 5 s: grafico, pagina Dati e invio al telefono a fine allenamento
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

        /** Android 16 (Wear OS 6) sostituisce BODY_SENSORS con il permesso health per il battito. */
        val HEART_RATE_PERMISSION: String =
            if (Build.VERSION.SDK_INT >= 36) "android.permission.health.READ_HEART_RATE" else Manifest.permission.BODY_SENSORS

        val heartRate = MutableStateFlow<Int?>(null)
        /** Calorie dell'allenamento in corso; null se l'orologio non le misura. */
        val calories = MutableStateFlow<Double?>(null)
        private val log = mutableListOf<Pair<Long, Int>>()

        /** FC media e massima tra due istanti (per la serie appena completata). */
        fun hrBetween(fromMs: Long, toMs: Long): Pair<Double, Int>? = synchronized(log) {
            val v = log.filter { it.first in fromMs..toMs }.map { it.second }
            if (v.isEmpty()) null else v.average() to v.max()
        }

        /** Salva subito le ultime calorie (prima dell'invio finale). */
        fun flushCalories(store: Store, id: String) { calories.value?.let { store.saveCalories(id, it) } }

        /** Pausa e ripresa dell'allenamento: anche l'esercizio di Health Services (se è nostro). */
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
