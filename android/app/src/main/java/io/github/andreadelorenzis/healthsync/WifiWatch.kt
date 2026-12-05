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
 * Sync as soon as the phone is back on a Wi-Fi.
 *
 * The system does not reliably wake a closed app on a network change (on MIUI the network request with a
 * PendingIntent is dropped). So two WorkManager jobs pass the baton to each other, because jobs
 * are run by the system even with the app closed and survive reboots:
 * - "away": fires when the active network is metered (mobile data), i.e. when Wi-Fi was left;
 * - "home": fires when the active network is unmetered again (Wi-Fi), starts the sync and re-arms "away".
 * Without mobile data away from home the switch is not seen: the periodic sync every 30 minutes remains.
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

        /** Queues the wait for leaving Wi-Fi; if a wait is already there nothing changes. */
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
