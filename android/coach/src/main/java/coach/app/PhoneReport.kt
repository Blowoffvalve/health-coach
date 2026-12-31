package coach.app

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.PowerManager
import android.provider.Settings as AndroidSettings
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.permission.HealthPermission
import kotlin.coroutines.cancellation.CancellationException
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONObject

/** What the coach may read in Health Connect: each type it asks for, and whether also in the [background]. */
data class HealthAccess(val types: Map<SampleType, Boolean>, val background: Boolean) {
    companion object {
        fun of(modules: Modules, granted: Set<String>): HealthAccess {
            val asked = Sync.permissions(modules)
            return HealthAccess(SampleType.entries.filter { it.permission in asked }.associateWith { it.permission in granted },
                HealthPermission.PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND in granted)
        }

        /** As it is now; null when Health Connect doesn't answer. */
        suspend fun read(context: Context, modules: Modules): HealthAccess? = try {
            of(modules, HealthConnectClient.getOrCreate(context).permissionController.getGrantedPermissions())
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            null
        }
    }
}

/**
 * How this phone is set up, for the admin page: settings and versions, never a reading. [health] is null when Health Connect
 * didn't answer. [update]: how the app's last update went. [setup]: the steps of the guided setup that only some phones have, and
 * whether each is done; the settings before it tell the others. [number]: rises with each report, so that the server can tell which is
 * the newer of two that arrive in the wrong order.
 */
data class PhoneReport(
    val number: Long,
    val health: HealthAccess?,
    val batteryExempt: Boolean,
    val canNotify: Boolean,
    val canInstall: Boolean,
    val version: Int,
    val update: UpdateResult?,
    val maker: String,
    val model: String,
    val android: String,
    val setup: Map<SetupStep, Boolean>,
) {
    /** `server/tests/fixtures/phone_report.json`, which the server's tests take in too. */
    fun toJson(): JSONObject = JSONObject().put("number", number)
        .put("health", health?.types?.let { types -> JSONObject(types.mapKeys { it.key.wire }) } ?: JSONObject.NULL)
        .put("background", health?.background ?: JSONObject.NULL)
        .put("battery_exempt", batteryExempt).put("notifications", canNotify).put("installs", canInstall)
        .put("version", version)
        .put("update", update?.takeIf { it.version != null && it.outcome != null }?.let {
            JSONObject().put("version", it.version).put("outcome", it.outcome!!.wire).put("at", it.at.toString())
        } ?: JSONObject.NULL)
        .put("phone", JSONObject().put("maker", maker).put("model", model).put("android", android))
        .put("setup", JSONObject(setup.mapKeys { it.key.wire }))

    companion object {
        /**
         * Runs [report], then [sync] whatever became of it: a phone that may read nothing has nothing to sync, but still says why,
         * and a report that fails holds nothing up.
         */
        suspend fun first(report: suspend () -> Unit, sync: suspend () -> Unit) {
            tried(report)
            sync()
        }

        /** Runs [report]; one that fails is left for the next. */
        suspend fun tried(report: suspend () -> Unit) = try {
            report()
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            // The next sync sends it. That also says what's wrong, if the server is out of reach or refuses the phone.
        }

        /** As [send]; one that fails is sent with the next sync. */
        suspend fun trySend(context: Context) = tried { send(context) }

        private val making = Mutex()

        /** Makes a report with the [next] number. One at a time, so that a higher number always means settings read later. */
        suspend fun numbered(next: () -> Long, make: suspend (Long) -> PhoneReport): PhoneReport = making.withLock { make(next()) }

        /** Sends how this phone is set up now. Nothing until it is paired and the owner has agreed. Doesn't wait for a sync that runs. */
        suspend fun send(context: Context) {
            val settings = Settings(context)
            if (!settings.active) return
            CoachApi(settings.serverUrl!!, settings.appToken).reportPhone(numbered(settings::nextReport) { of(context, it, settings.modules) })
        }

        private suspend fun of(context: Context, number: Long, modules: Modules) = of(context, number, PhoneSetup.of(context, modules))

        private fun of(context: Context, number: Long, now: PhoneSetup) = PhoneReport(
            number = number,
            health = now.health,
            batteryExempt = now.batteryExempt,
            canNotify = now.canNotify,
            canInstall = now.canInstall,
            version = BuildConfig.VERSION_CODE,
            update = UpdatePrefs(context).result,
            maker = said(Build.MANUFACTURER),
            model = said(Build.MODEL),
            android = said(Build.VERSION.RELEASE),
            setup = now.steps.filterKeys { !it.always },
        )

        /** Exempt from battery optimisation: Android then runs the sync job on schedule instead of deferring it. */
        fun isBatteryExempt(context: Context): Boolean =
            context.getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(context.packageName)

        /** Android's own question about that. The app isn't from Google Play, which restricts asking directly to some kinds of app. */
        fun askBatteryExemption(context: Context) =
            Intent(AndroidSettings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:${context.packageName}"))

        /** As the server takes it: 1 to 80 characters. */
        private fun said(text: String) = text.trim().take(80).ifEmpty { "unknown" }
    }
}
