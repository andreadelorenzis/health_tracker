package it.andrea.gymtracker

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
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.IOException
import java.util.concurrent.TimeUnit

/**
 * Sincronizzazione con il server quando è raggiungibile (a casa, PC acceso su Linux):
 * 1. carica le sessioni non ancora inviate (PUT idempotente per UUID: rimandarle non crea doppioni);
 * 2. scarica workout e libreria esercizi (per i workout vince il server);
 * 3. mette in cache le immagini degli esercizi dei workout, per vederle anche offline.
 * Fuori casa il server non risponde: riprova più tardi, i dati restano sul telefono.
 */
class SyncWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {
    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        val prefs = Prefs(applicationContext)
        if (prefs.serverUrl.isBlank() || prefs.token.isBlank()) {
            prefs.setStatus("Configura server e token")
            return@withContext Result.failure()
        }
        val store = Store(applicationContext)
        val api = Api(prefs.serverUrl, prefs.token)
        try {
            val res = sync(store, api)
            prefs.setStatus(res)
            PhoneWearService.pushTemplates(applicationContext, store)   // workout aggiornati anche sull'orologio
            Result.success()
        } catch (e: ApiException) {
            prefs.setStatus(if (e.code == 401) "Token non valido" else "Errore server: ${e.message}")
            if (e.code >= 500) Result.retry() else Result.failure()
        } catch (e: IOException) {
            prefs.setStatus("Server non raggiungibile: i dati restano sul telefono")
            Result.retry()
        }
    }

    companion object {
        private const val TAG = "GymSync"

        /** Usata anche dal pulsante "Sincronizza". Ritorna il messaggio di stato. */
        fun sync(store: Store, api: Api): String {
            var sent = 0
            var failed = 0
            store.sessions().filter { !it.optBoolean("synced") }.forEach { s ->
                try {
                    api.putSession(s.getString("id"), Plan.toServer(s))
                    store.markSynced(s.getString("id"))
                    sent++
                } catch (e: ApiException) {
                    // 409: c'è già un altro allenamento in corso sul server; 4xx: dati rifiutati. Le altre vanno avanti.
                    Log.w(TAG, "sessione ${s.optString("id")} rifiutata: ${e.message}")
                    failed++
                    if (e.code == 401 || e.code >= 500) throw e
                }
            }
            val templates = api.templates()
            store.saveTemplates(templates)
            store.saveExercises(api.exercises())
            var images = 0
            for (i in 0 until templates.length()) {
                val blocks = templates.getJSONObject(i).getJSONArray("blocks")
                for (b in 0 until blocks.length()) {
                    val exs = blocks.getJSONObject(b).getJSONArray("exercises")
                    for (e in 0 until exs.length()) {
                        val id = exs.getJSONObject(e).getString("exercise_id")
                        val f = store.image(id)
                        if (f.exists() || id.startsWith("custom-")) continue
                        runCatching { f.writeBytes(api.image(id, 0)); images++ }
                    }
                }
            }
            return buildString {
                append("OK: ${templates.length()} workout")
                if (sent > 0) append(", $sent allenamenti inviati")
                if (failed > 0) append(", $failed rifiutati dal server")
                if (images > 0) append(", $images immagini salvate")
            }
        }

        fun schedule(context: Context) {
            val req = PeriodicWorkRequestBuilder<SyncWorker>(1, TimeUnit.HOURS)
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.UNMETERED).build())
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 15, TimeUnit.MINUTES).build()
            WorkManager.getInstance(context).enqueueUniquePeriodicWork("gym-periodic", ExistingPeriodicWorkPolicy.KEEP, req)
        }

        /** Dopo ogni allenamento: prova a caricarlo appena c'è rete. */
        fun soon(context: Context) {
            val req = OneTimeWorkRequestBuilder<SyncWorker>()
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 15, TimeUnit.MINUTES).build()
            WorkManager.getInstance(context).enqueueUniqueWork("gym-now", ExistingWorkPolicy.REPLACE, req)
        }
    }
}
