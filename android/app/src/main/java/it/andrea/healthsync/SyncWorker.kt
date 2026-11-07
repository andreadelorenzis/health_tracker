package it.andrea.healthsync

import android.content.Context
import androidx.health.connect.client.HealthConnectClient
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
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import java.io.IOException
import java.time.Duration
import java.time.Instant
import java.util.concurrent.TimeUnit

/**
 * Legge le corse nuove da Health Connect e le manda al server.
 * Se il server non è raggiungibile (fuori casa, PC spento o avviato su Windows) riprova più tardi:
 * i dati restano su Health Connect, quindi non si perde niente.
 */
class SyncWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {

    override suspend fun doWork(): Result {
        val prefs = Prefs(applicationContext)
        if (prefs.serverUrl.isBlank() || prefs.token.isBlank()) {
            prefs.setStatus("Configura URL del server e token")
            return Result.failure()
        }
        if (HealthConnectClient.getSdkStatus(applicationContext) != HealthConnectClient.SDK_AVAILABLE) {
            prefs.setStatus("Health Connect non disponibile su questo telefono")
            return Result.failure()
        }
        val reader = HealthConnectReader(HealthConnectClient.getOrCreate(applicationContext))
        val api = ApiClient(prefs.serverUrl, prefs.token)

        return try {
            val until = Instant.now()
            val last = withContext(Dispatchers.IO) { api.lastSync() }
            // 7 giorni di sovrapposizione: copre le corse sincronizzate in ritardo dall'orologio.
            // Il server fa upsert, quindi rimandare una corsa non crea duplicati.
            val since = last?.minus(OVERLAP) ?: until.minus(FIRST_SYNC)
            val sessions = reader.runningSessions(since, until)

            var created = 0
            var withGps = 0
            sessions.chunked(BATCH).forEach { chunk ->
                val runs = JSONArray()
                chunk.forEach { s ->
                    val p = reader.toPayload(s)
                    if (p.getJSONArray("route").length() > 0) withGps++
                    runs.put(p)
                }
                val res = withContext(Dispatchers.IO) { api.postRuns(runs) }
                created += res.optInt("created") + res.optInt("merged")
            }
            prefs.setStatus(
                if (sessions.isEmpty()) "OK, nessuna corsa nuova"
                else "OK: ${sessions.size} corse inviate, $created nuove, $withGps con GPS"
            )
            Result.success()
        } catch (e: SecurityException) {
            prefs.setStatus("Permessi Health Connect mancanti (lettura in background?): ${e.message}")
            Result.failure()
        } catch (e: ApiException) {
            prefs.setStatus(if (e.code == 401) "Token non valido" else "Errore server: ${e.message}")
            if (e.code >= 500) Result.retry() else Result.failure()
        } catch (e: IOException) {
            prefs.setStatus("Server non raggiungibile, riprovo più tardi (${e.message})")
            Result.retry()
        }
    }

    companion object {
        private val OVERLAP: Duration = Duration.ofDays(7)
        private val FIRST_SYNC: Duration = Duration.ofDays(3650) // Health Connect restituisce solo ciò che è consentito
        private const val BATCH = 3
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
                .build()
            WorkManager.getInstance(context).enqueueUniqueWork(NOW, ExistingWorkPolicy.REPLACE, req)
        }

        fun nowWorkFlow(context: Context) =
            WorkManager.getInstance(context).getWorkInfosForUniqueWorkFlow(NOW)
    }
}
