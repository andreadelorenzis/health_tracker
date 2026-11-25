package io.github.andreadelorenzis.healthsync

import android.content.Context
import android.util.Log
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf

/**
 * Sincronizzazione appena il telefono torna su un Wi-Fi.
 *
 * Il sistema non sveglia in modo affidabile un'app chiusa al cambio di rete (su MIUI la richiesta di rete con
 * PendingIntent viene scartata). Si usano quindi due job di WorkManager che si passano il testimone, perché i job
 * li esegue il sistema anche ad app chiusa e sopravvivono ai riavvii:
 * - "fuori": scatta quando la rete attiva è a consumo (dati mobili), cioè quando si è lasciato il Wi-Fi;
 * - "a casa": scatta quando la rete attiva torna senza consumo (Wi-Fi), avvia la sincronizzazione e riarma "fuori".
 * Senza dati mobili fuori casa il passaggio non si vede: resta la sincronizzazione periodica ogni 30 minuti.
 */
class WifiWatch(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {

    override suspend fun doWork(): Result {
        if (inputData.getBoolean(KEY_HOME, false)) {
            Log.i(TAG, "di nuovo sul Wi-Fi: sincronizzo")
            SyncWorker.syncOnWifi(applicationContext)
            arm(applicationContext)
        } else {
            Log.i(TAG, "uscito dal Wi-Fi: sincronizzo al prossimo collegamento")
            enqueue(applicationContext, home = true)
        }
        return Result.success()
    }

    companion object {
        private const val TAG = "HealthSync"
        private const val KEY_HOME = "home"
        private const val AWAY = "healthsync-wifi-away"
        private const val HOME = "healthsync-wifi-home"

        /** Mette in attesa l'uscita dal Wi-Fi; se un'attesa c'è già non cambia nulla. */
        fun arm(context: Context) = enqueue(context, home = false)

        private fun enqueue(context: Context, home: Boolean) {
            val req = OneTimeWorkRequestBuilder<WifiWatch>()
                .setConstraints(Constraints.Builder()
                    .setRequiredNetworkType(if (home) NetworkType.UNMETERED else NetworkType.METERED).build())
                .setInputData(workDataOf(KEY_HOME to home))
                .build()
            WorkManager.getInstance(context).enqueueUniqueWork(if (home) HOME else AWAY, ExistingWorkPolicy.KEEP, req)
        }
    }
}
