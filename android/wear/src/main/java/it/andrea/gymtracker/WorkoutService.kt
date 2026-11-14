package it.andrea.gymtracker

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
import androidx.wear.ongoing.OngoingActivity
import androidx.wear.ongoing.Status
import kotlinx.coroutines.flow.MutableStateFlow
import java.time.Instant

/**
 * Servizio in primo piano durante l'allenamento:
 * - "attività in corso" di Wear OS: l'icona sul quadrante e nella schermata delle app riporta all'allenamento,
 *   come per la corsa;
 * - legge il battito anche a schermo spento: FC media e massima di ogni serie, grafico del riepilogo finale e avviso
 *   con vibrazione sopra la soglia scelta nelle impostazioni.
 */
class WorkoutService : Service(), SensorEventListener {
    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val s = Store(this).active()
        if (s == null) { stopSelf(); return START_NOT_STICKY }
        sessionId = s.getString("id")
        goForeground(s.optString("name", "Allenamento"), Instant.parse(s.getString("started_at")))
        startHeartRate()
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

    private fun hasSensors() = ContextCompat.checkSelfPermission(this, HEART_RATE_PERMISSION) == PackageManager.PERMISSION_GRANTED

    private var listening = false
    private fun startHeartRate() {
        if (listening) return
        if (!hasSensors()) { Log.i(TAG, "battito: permesso $HEART_RATE_PERMISSION non concesso"); return }
        val sm = getSystemService(SensorManager::class.java) ?: return
        val sensor = sm.getDefaultSensor(Sensor.TYPE_HEART_RATE)
        if (sensor == null) { Log.i(TAG, "battito: nessun sensore"); return }
        listening = sm.registerListener(this, sensor, SensorManager.SENSOR_DELAY_NORMAL)
        Log.i(TAG, "battito: ${sensor.name} registrato=$listening")
    }

    override fun onSensorChanged(e: SensorEvent) {
        val bpm = e.values.firstOrNull()?.toInt() ?: return
        if (bpm !in 30..230) return
        heartRate.value = bpm
        val now = System.currentTimeMillis()
        synchronized(log) { log += now to bpm; if (log.size > 20_000) log.removeAt(0) }
        val store = Store(this)
        // un punto ogni 5 s per il grafico del riepilogo finale
        sessionId?.let { id -> if (now - lastSaved >= 5_000) { lastSaved = now; runCatching { store.appendHr(id, now, bpm) } } }
        val limit = store.hrAlert
        if (limit > 0 && bpm >= limit && now - lastAlert > 60_000) {
            lastAlert = now
            getSystemService(Vibrator::class.java)?.vibrate(VibrationEffect.createWaveform(longArrayOf(0, 300, 150, 300, 150, 300), -1))
        }
    }

    private var sessionId: String? = null
    private var lastSaved = 0L
    private var lastAlert = 0L

    override fun onAccuracyChanged(s: Sensor?, a: Int) {}

    override fun onDestroy() {
        getSystemService(SensorManager::class.java)?.unregisterListener(this)
        listening = false
        heartRate.value = null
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
        private val log = mutableListOf<Pair<Long, Int>>()

        /** FC media e massima tra due istanti (per la serie appena completata). */
        fun hrBetween(fromMs: Long, toMs: Long): Pair<Double, Int>? = synchronized(log) {
            val v = log.filter { it.first in fromMs..toMs }.map { it.second }
            if (v.isEmpty()) null else v.average() to v.max()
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
