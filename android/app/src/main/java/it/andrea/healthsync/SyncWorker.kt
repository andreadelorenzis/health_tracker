package it.andrea.healthsync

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
        // job orario e "Sincronizza ora" sono due job diversi: se partono insieme, il secondo lascia perdere
        if (!running.compareAndSet(false, true)) {
            Log.i(TAG, "sincronizzazione già in corso, salto")
            return Result.success()
        }
        try {
            return sync()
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
                // gli allenamenti a cavallo tra due blocchi arrivano in entrambi: li tengo nel blocco in cui iniziano
                val workouts = reader.workouts(ws, we).filter { it.startTime >= ws }.sortedBy { it.startTime }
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
            prefs.setStatus(
                if (sent == 0) "OK, nessuna attività nuova"
                else "OK: $sent attività inviate, $created nuove, $withGps con GPS"
            )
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

    companion object {
        private const val TAG = "HealthSync"
        private val running = AtomicBoolean(false)
        private val OVERLAP: Duration = Duration.ofDays(7)
        private val FIRST_SYNC: Duration = Duration.ofDays(30)
        private val WINDOW: Duration = Duration.ofDays(7)
        private const val BATCH = 3
        private val DAY_FMT = DateTimeFormatter.ofPattern("dd/MM")
        private fun day(t: Instant) = t.atZone(ZoneId.systemDefault()).format(DAY_FMT)
        private const val PERIODIC = "healthsync-periodic"
        private const val NOW = "healthsync-now"

        fun schedulePeriodic(context: Context) {
            val req = PeriodicWorkRequestBuilder<SyncWorker>(1, TimeUnit.HOURS)
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.UNMETERED).build())
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 10, TimeUnit.MINUTES)
                .build()
            WorkManager.getInstance(context)
                .enqueueUniquePeriodicWork(PERIODIC, ExistingPeriodicWorkPolicy.KEEP, req)
        }

        fun syncNow(context: Context) {
            val req = OneTimeWorkRequestBuilder<SyncWorker>()
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 10, TimeUnit.MINUTES)
                .build()
            WorkManager.getInstance(context).enqueueUniqueWork(NOW, ExistingWorkPolicy.REPLACE, req)
        }

        fun nowWorkFlow(context: Context) =
            WorkManager.getInstance(context).getWorkInfosForUniqueWorkFlow(NOW)
    }
}
