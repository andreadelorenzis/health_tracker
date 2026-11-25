package io.github.andreadelorenzis.healthsync

import android.content.Context
import android.util.Log
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.samsung.android.sdk.health.data.HealthDataService
import com.samsung.android.sdk.health.data.error.ErrorCode
import com.samsung.android.sdk.health.data.error.HealthDataException
import com.samsung.android.sdk.health.data.error.ResolvablePlatformException
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import java.io.IOException
import java.time.Duration
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Legge le attività nuove (corse, camminate, allenamenti) da Samsung Health e le manda al server.
 * Se il server non è raggiungibile (fuori casa, PC spento o avviato su Windows) riprova più tardi:
 * i dati restano su Samsung Health, quindi non si perde niente.
 */
class SyncWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {

    override suspend fun doWork(): Result {
        // periodica, rientro sul Wi-Fi e "Sincronizza ora" sono job diversi: se partono insieme, il secondo lascia perdere
        if (!running.compareAndSet(false, true)) {
            Log.i(TAG, "sincronizzazione già in corso, salto")
            return Result.success()
        }
        try {
            val result = sync()
            val trigger = when {
                TAG_MANUAL in tags -> "manuale"
                TAG_WIFI in tags -> "rientro sul Wi-Fi"
                else -> "periodica"
            }
            Prefs(applicationContext).let { it.addHistory(trigger, result is Result.Success, it.status) }
            return result
        } finally {
            running.set(false)
        }
    }

    private suspend fun sync(): Result {
        val prefs = Prefs(applicationContext)
        if (prefs.serverUrl.isBlank() || prefs.token.isBlank()) {
            prefs.setStatus("Configura URL del server e token")
            return Result.failure()
        }
        val store = HealthDataService.getStore(applicationContext)
        val reader = SamsungHealthReader(store)
        val api = ApiClient(prefs.serverUrl, prefs.token)
        // se l'attesa dell'uscita dal Wi-Fi è andata persa la riarma (non fa nulla se c'è già)
        WifiWatch.arm(applicationContext)
        // allenamenti dell'orologio rimasti in attesa (es. fatti senza rete)
        runCatching { GymRelay.flush(applicationContext) }

        return try {
            if (PERM_EXERCISE !in store.getGrantedPermissions(SHD_PERMISSIONS)) {
                prefs.setStatus("Concedi il permesso \"Allenamenti\" di Samsung Health")
                return Result.failure()
            }
            val until = Instant.now()
            val last = withContext(Dispatchers.IO) { api.lastSync(SOURCE) }
            // - sincronizzazione interrotta: riprende da dove era rimasta;
            // - altrimenti 7 giorni prima dell'ultima attività ricevuta, per coprire quelle arrivate in ritardo
            //   dall'orologio (il server fa upsert, rimandarle non crea duplicati);
            // - prima volta: ultimi 30 giorni, lo storico arriva dall'import dell'export Samsung.
            val resume = prefs.resumeFrom
            val since = when {
                resume > 0 -> Instant.ofEpochMilli(resume)
                last != null -> last.minus(OVERLAP)
                else -> until.minus(FIRST_SYNC)
            }
            Log.i(TAG, "last-sync=$last, resume=$resume, leggo allenamenti da $since a $until")

            // A blocchi di WINDOW; ogni gruppo inviato fa avanzare resumeFrom, così un'interruzione
            // (server spento, job fermato dal sistema) non fa ripartire da zero.
            var sent = 0
            var created = 0
            var withGps = 0
            var ws = since
            while (ws < until) {
                val we = minOf(ws.plus(WINDOW), until)
                prefs.setStatus("Leggo le attività fino al ${day(we)}…")
                // ogni allenamento va nel blocco in cui inizia. Leggo fino a un giorno oltre la fine del blocco, perché
                // il filtro di Samsung non restituisce quelli che finiscono proprio sul bordo: l'ultima attività
                // ricevuta finisce sempre lì (since = sua fine - 7 giorni) e veniva saltata a ogni sincronizzazione.
                val workouts = reader.workouts(ws, we.plus(EDGE))
                    .filter { it.startTime >= ws && it.startTime < we }.sortedBy { it.startTime }
                Log.i(TAG, "${day(ws)}–${day(we)}: ${workouts.size} allenamenti")
                workouts.chunked(BATCH).forEach { chunk ->
                    val runs = JSONArray()
                    chunk.flatMap { reader.toPayloads(it) }.forEach { p ->
                        val pts = p.getJSONArray("route").length()
                        if (pts > 0) withGps++
                        Log.i(TAG, "  ${p.getString("start_time")} ${p.getString("exercise_type")} " +
                            "auto=${p.getBoolean("auto_detected")} fc=${p.getJSONArray("hr").length()} gps=$pts")
                        runs.put(p)
                        sent++
                    }
                    if (runs.length() > 0) {
                        val res = withContext(Dispatchers.IO) { api.postRuns(runs) }
                        created += res.optInt("created") + res.optInt("merged")
                        Log.i(TAG, "inviate ${runs.length()}: $res")
                    }
                    prefs.resumeFrom = chunk.last().startTime.plusMillis(1).toEpochMilli()
                }
                prefs.resumeFrom = we.toEpochMilli()
                ws = we
            }
            prefs.resumeFrom = 0
            val workoutsMsg = if (sent == 0) "nessuna attività nuova" else "$sent attività inviate, $created nuove, $withGps con GPS"
            val healthMsg = syncHealth(store, api, prefs, until)
            prefs.setStatus("OK: $workoutsMsg$healthMsg")
            Result.success()
        } catch (e: ResolvablePlatformException) {
            // es. Samsung Health da aggiornare o condizioni da accettare: serve l'app aperta
            Log.w(TAG, "Samsung Health richiede un'azione", e)
            prefs.setStatus("Samsung Health richiede un'azione: apri HealthSync e premi \"Concedi permessi\" (${e.errorMessage})")
            Result.failure()
        } catch (e: HealthDataException) {
            Log.w(TAG, "errore Samsung Health ${e.errorCode}", e)
            when (e.errorCode) {
                ErrorCode.ERR_NO_USER_PERMISSION -> {
                    prefs.setStatus("Concedi i permessi di Samsung Health")
                    Result.failure()
                }
                ErrorCode.ERR_PLATFORM_NOT_INSTALLED, ErrorCode.ERR_OLD_VERSION_PLATFORM, ErrorCode.ERR_PLATFORM_DISABLED -> {
                    prefs.setStatus("Samsung Health non installato, disattivato o da aggiornare")
                    Result.failure()
                }
                else -> {
                    prefs.setStatus("Errore Samsung Health (${e.errorCode}): ${e.errorMessage}")
                    Result.retry()
                }
            }
        } catch (e: ApiException) {
            prefs.setStatus(if (e.code == 401) "Token non valido" else "Errore server: ${e.message}")
            if (e.code >= 500) Result.retry() else Result.failure()
        } catch (e: IOException) {
            Log.w(TAG, "server non raggiungibile", e)
            prefs.setStatus("Server non raggiungibile, riprovo più tardi (${e.message})")
            Result.retry()
        } catch (e: CancellationException) {
            throw e // job annullato da WorkManager: non è un errore
        } catch (e: Exception) {
            Log.e(TAG, "sincronizzazione fallita", e)
            prefs.setStatus("Errore: ${e.javaClass.simpleName}: ${e.message}")
            Result.retry()
        }
    }

    /**
     * Sonno e metriche (frequenza cardiaca, passi, peso...). Riparte 2 giorni prima dell'ultimo dato ricevuto:
     * il server fa upsert, quindi rimandare non crea doppioni. Prima volta: ultimi 30 giorni.
     * Legge solo i tipi per cui c'è il permesso; se un tipo dà errore lo salta e prosegue.
     */
    private suspend fun syncHealth(
        store: com.samsung.android.sdk.health.data.HealthDataStore, api: ApiClient, prefs: Prefs, until: Instant,
    ): String {
        val granted = store.getGrantedPermissions(ALL_PERMISSIONS)
        if (HEALTH_PERMISSIONS.none { it.second in granted }) return " · sonno e metriche: permessi non concessi"
        val reader = HealthMetricsReader(store)
        val last = withContext(Dispatchers.IO) { api.lastSyncData(SOURCE) }
        val since = maxOf(last?.minus(HEALTH_OVERLAP) ?: until.minus(FIRST_SYNC), until.minus(FIRST_SYNC))
        Log.i(TAG, "sonno e metriche da $since")
        val parts = mutableListOf<String>()
        if (PERM_SLEEP in granted) {
            prefs.setStatus("Leggo il sonno…")
            try {
                val sleep = reader.sleep(since, until)
                for (i in 0 until sleep.length() step 100) {
                    val chunk = JSONArray()
                    for (j in i until minOf(i + 100, sleep.length())) chunk.put(sleep.get(j))
                    withContext(Dispatchers.IO) { api.postSleep(chunk) }
                }
                parts += "${sleep.length()} sonni"
            } catch (e: HealthDataException) {
                Log.w(TAG, "sonno non letto: ${e.errorCode}", e)
                parts += "sonno non letto"
            }
        }
        prefs.setStatus("Leggo le metriche…")
        val points = try {
            reader.metrics(since, until, granted)
        } catch (e: HealthDataException) {
            Log.w(TAG, "metriche non lette: ${e.errorCode}", e)
            parts += "metriche non lette (${e.errorCode})"
            JSONArray()
        }
        for (i in 0 until points.length() step METRIC_BATCH) {
            val chunk = JSONArray()
            for (j in i until minOf(i + METRIC_BATCH, points.length())) chunk.put(points.get(j))
            withContext(Dispatchers.IO) { api.postMetrics(chunk) }
        }
        if (points.length() > 0) parts += "${points.length()} valori di salute"
        return if (parts.isEmpty()) "" else " · " + parts.joinToString(", ")
    }

    companion object {
        private const val TAG = "HealthSync"
        private val HEALTH_OVERLAP: Duration = Duration.ofDays(2)
        private const val METRIC_BATCH = 5000
        private val running = AtomicBoolean(false)
        private val OVERLAP: Duration = Duration.ofDays(7)
        private val FIRST_SYNC: Duration = Duration.ofDays(30)
        private val WINDOW: Duration = Duration.ofDays(7)
        private val EDGE: Duration = Duration.ofDays(1)
        private const val BATCH = 3
        private val DAY_FMT = DateTimeFormatter.ofPattern("dd/MM")
        private fun day(t: Instant) = t.atZone(ZoneId.systemDefault()).format(DAY_FMT)
        private const val PERIODIC = "healthsync-periodic"
        private const val NOW = "healthsync-now"

        private const val ON_WIFI = "healthsync-wifi"
        // per lo storico in app: chi ha avviato la sincronizzazione
        private const val TAG_MANUAL = "trigger-manual"
        private const val TAG_WIFI = "trigger-wifi"

        /** Ogni 30 minuti sul Wi-Fi: raccoglie i dati che l'orologio passa al telefono quando è già connesso. */
        fun schedulePeriodic(context: Context) {
            val req = PeriodicWorkRequestBuilder<SyncWorker>(30, TimeUnit.MINUTES)
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.UNMETERED).build())
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 10, TimeUnit.MINUTES)
                .build()
            WorkManager.getInstance(context)
                .enqueueUniquePeriodicWork(PERIODIC, ExistingPeriodicWorkPolicy.UPDATE, req)
        }

        /** Il telefono è tornato su un Wi-Fi: sincronizza subito (non interrompe una sincronizzazione in corso). */
        fun syncOnWifi(context: Context) {
            val req = OneTimeWorkRequestBuilder<SyncWorker>()
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.UNMETERED).build())
                .addTag(TAG_WIFI)
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 10, TimeUnit.MINUTES)
                .build()
            WorkManager.getInstance(context).enqueueUniqueWork(ON_WIFI, ExistingWorkPolicy.KEEP, req)
        }

        fun syncNow(context: Context) {
            val req = OneTimeWorkRequestBuilder<SyncWorker>()
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .addTag(TAG_MANUAL)
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 10, TimeUnit.MINUTES)
                .build()
            WorkManager.getInstance(context).enqueueUniqueWork(NOW, ExistingWorkPolicy.REPLACE, req)
        }

        fun nowWorkFlow(context: Context) =
            WorkManager.getInstance(context).getWorkInfosForUniqueWorkFlow(NOW)
    }
}
