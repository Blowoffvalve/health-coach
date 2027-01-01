package coach.app

import android.content.Context
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.OutOfQuotaPolicy
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkInfo
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlin.coroutines.cancellation.CancellationException
import kotlinx.coroutines.flow.first

/**
 * Uploads Health Connect changes every ~15 minutes (Android's minimum), and once on demand when the app opens
 * ([syncNow]). WorkManager keeps the schedule across reboots on its own. The background run also updates the app
 * ([AppUpdates]).
 */
class SyncWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    private val once get() = inputData.getBoolean(ONCE, false)

    override suspend fun doWork(): Result {
        val result = sync()
        // Last, as installing ends the app, and whatever became of the sync: a new version may be what mends it.
        if (!once) AppUpdates.run(applicationContext)
        return result
    }

    private suspend fun sync(): Result = try {
        // If Android killed the notification stream's service, bring it back (no-op while it runs).
        ConnectionService.start(applicationContext)
        // Weights typed in offline first: they take a moment, and a meal's estimate can take a minute.
        try {
            WeightUploads.send(applicationContext)
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            // As with the meals.
        }
        // Meals captured offline go before the rest and on their own, so they arrive within ~15 min of the server being reachable
        // again even when the health sync fails (a Health Connect error, say). Their own job retries the rest.
        try {
            MealUploads.send(applicationContext)
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            // The sync below reports an unreachable server or a refused token (and unpairs); a stuck meal stays queued.
        }
        // Whatever became of the medicines' own sync; it also sets their alarms again, should they have been lost.
        DoseReminders.refresh(applicationContext)
        try {
            DoseSync.run(applicationContext)
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            // Kept, and sent by the next one.
        }
        // The glucose alert goes by them, also while the app stays closed.
        try {
            Settings(applicationContext).let { if (it.active) it.modules = CoachApi(it.serverUrl!!, it.appToken).modules() }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            // As last seen, then: the sync below reports what's wrong.
        }
        // Home switched while offline, for caregivers' pages; the screen asks again when it is next opened.
        try {
            Settings(applicationContext).let { if (it.active && it.homeToSend != null) homeNow(CoachApi(it.serverUrl!!, it.appToken), it) }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            // Kept, and sent by the next one.
        }
        PhoneReport.first({ PhoneReport.send(applicationContext) }) { Sync.run(applicationContext) }
        // The app was opened: the last weight, for when the weight screen is opened offline. A failure leaves the one it has.
        if (once && Module.WEIGH_IN in Settings(applicationContext).modules) try {
            WeightUploads.refreshLast(applicationContext)
        } catch (e: CancellationException) {
            throw e
        } catch (e: NotPairedException) {
            throw e
        } catch (e: Exception) {
        }
        Result.success()
    } catch (e: CancellationException) {
        throw e
    } catch (e: NotPairedException) {
        Result.failure(workDataOf(UNPAIRED to true))
    } catch (e: Exception) {
        // Server unreachable, or Health Connect refused the read. A sync the app is waiting on reports
        // the problem; the periodic job just tries again next period. Not Result.retry(): its backoff doubles per
        // failure up to 5 h (seen 2026-12-10: after 15 failed syncs with the server out of reach, the job ran every 5 h, and the
        // glucose watchdog, then part of this job, alerted 2 h late).
        if (once) Result.failure(workDataOf(ERROR to e.reason(), OUT_OF_REACH to (e is OutOfReachException))) else Result.success()
    }

    companion object {
        private const val PERIODIC = "step-sync"
        private const val NOW = "sync-now"
        private const val ONCE = "once"
        private const val UNPAIRED = "unpaired"
        private const val ERROR = "error"
        private const val OUT_OF_REACH = "out_of_reach"

        /** Also starts the glucose watchdog's own schedule. */
        fun schedule(context: Context) {
            GlucoseWatchWorker.schedule(context)
            val request = PeriodicWorkRequestBuilder<SyncWorker>(15, TimeUnit.MINUTES)
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .build()
            WorkManager.getInstance(context)
                .enqueueUniquePeriodicWork(PERIODIC, ExistingPeriodicWorkPolicy.KEEP, request)
        }

        /**
         * Syncs now as background work and waits for it. The work carries on if the app is left or the screen
         * locks (a sync run inside the screen would be cancelled then), so a first sync always finishes.
         * Throws [NotPairedException], [OutOfReachException], or an IOException with the reason the sync failed.
         */
        suspend fun syncNow(context: Context) {
            val work = WorkManager.getInstance(context)
            val request = OneTimeWorkRequestBuilder<SyncWorker>()
                .setExpedited(OutOfQuotaPolicy.RUN_AS_NON_EXPEDITED_WORK_REQUEST)
                .setInputData(workDataOf(ONCE to true))
                .build()
            // KEEP: if a sync started on an earlier open is still running, wait for that one.
            work.enqueueUniqueWork(NOW, ExistingWorkPolicy.KEEP, request)
            val done = work.getWorkInfosForUniqueWorkFlow(NOW).first { infos -> infos.isNotEmpty() && infos.all { it.state.isFinished } }
            val failed = done.firstOrNull { it.state == WorkInfo.State.FAILED } ?: return
            if (failed.outputData.getBoolean(UNPAIRED, false)) throw NotPairedException()
            if (failed.outputData.getBoolean(OUT_OF_REACH, false)) throw OutOfReachException()
            throw IOException(failed.outputData.getString(ERROR) ?: "sync failed")
        }
    }
}
