package coach.app

import java.io.File
import java.io.IOException
import java.security.DigestInputStream
import java.security.MessageDigest
import java.time.Clock
import java.time.Duration
import java.time.Instant

/** The build of this app the server has published. */
data class AppRelease(val versionCode: Long, val sha256: String)

/** The last try at installing a version: at most one a day for each. */
data class UpdateAttempt(val versionCode: Long, val at: Instant)

/** What became of an update. [wire]: the server's name for it, which has the words the admin reads. */
enum class UpdateOutcome(val wire: String) {
    INSTALLED("installed"),
    INSTALLING("installing"),
    WAITS_FOR_EXIT("waits_for_exit"),
    NOT_ALLOWED("not_allowed"),
    NEEDS_OK("needs_ok"),
    PLAY_PROTECT("play_protect"),
    CANCELLED("cancelled"),
    NOT_DOWNLOADED("not_downloaded"),
    DAMAGED("damaged"),
    FAILED("failed"),
}

/**
 * How the last update went: [text] for the sync status screen, [version] and [outcome] for the admin ([PhoneReport]). Those are
 * null for one kept by an app from before they were.
 */
data class UpdateResult(val text: String, val at: Instant, val version: Long? = null, val outcome: UpdateOutcome? = null)

/** What [AppUpdater] remembers between runs. */
interface UpdateState {
    var attempt: UpdateAttempt?
    var result: UpdateResult?

    /** The app was replaced and [running] is the version now: says so if that is what the last try was for. */
    fun replaced(running: Long, now: Instant) {
        if (attempt?.versionCode == running) result = UpdateResult("Version $running installed.", now, running, UpdateOutcome.INSTALLED)
    }

    /**
     * A few minutes after the last try. [pending]: Android has neither installed nor refused it. Something is then
     * waiting for the user, most likely a Google Play Protect dialog, which Android doesn't tell the app about. Says so,
     * and returns true if the user should be told.
     */
    fun stillWaiting(running: Long, pending: Boolean, now: Instant): Boolean {
        val version = attempt?.versionCode ?: return false
        if (!pending || version <= running) return false
        result = UpdateResult("Version $version is waiting for your answer. Look for a Google Play Protect question about Coach.", now,
            version, UpdateOutcome.PLAY_PROTECT)
        return true
    }
}

class InMemoryUpdateState(override var attempt: UpdateAttempt? = null, override var result: UpdateResult? = null) : UpdateState

/**
 * Fetches a newer version of the app from the server and hands it to Android to install. Runs with the 15-minute sync.
 *
 * A build waits, already downloaded, while the app is [inUse]. Each version is tried at most once in [RETRY_AFTER],
 * whatever became of the try: failed, never heard of again, or still waiting for the user to confirm it.
 */
class AppUpdater(
    private val running: Long,
    private val state: UpdateState,
    private val folder: File,
    private val clock: Clock,
    private val latest: suspend () -> AppRelease?,
    private val download: suspend (File) -> Unit,
    private val mayInstall: () -> Boolean,
    private val inUse: () -> Boolean,
    /** False if it stopped short because the app came into use meanwhile: that doesn't count as a try. */
    private val install: suspend (File, Long) -> Boolean,
) {
    /** Throws what [latest] and [download] do: the next sync tries again. */
    suspend fun run() {
        val release = latest()
        if (release == null || release.versionCode <= running) {
            folder.deleteRecursively()
            return
        }
        val version = release.versionCode
        if (triedLately(version)) return
        if (!mayInstall()) return say(version, UpdateOutcome.NOT_ALLOWED, "Version $version is waiting. Allow Coach to install updates, on Home.")
        val apk = File(folder, "$version.apk")
        // Checked again when kept from an earlier sync: a phone that lost power may have half of it.
        if (!apk.exists() || sha256(apk) != release.sha256) {
            folder.deleteRecursively()
            folder.mkdirs()
            val part = File(folder, "part")
            try {
                download(part)
            } catch (e: IOException) {
                say(version, UpdateOutcome.NOT_DOWNLOADED, "Version $version couldn't be downloaded. Trying again at the next sync.")
                throw e
            }
            if (sha256(part) != release.sha256) {
                part.delete()
                tried(version)
                return say(version, UpdateOutcome.DAMAGED, "Version $version arrived damaged. Trying again in a day.")
            }
            if (!part.renameTo(apk)) throw IOException("couldn't keep the download")
        }
        if (inUse()) return waitForExit(version)
        // Written first: installing ends this process.
        tried(version)
        say(version, UpdateOutcome.INSTALLING, "Installing version $version.")
        try {
            if (!install(apk, version)) {
                state.attempt = null
                waitForExit(version)
            }
        } catch (e: IOException) {
            say(version, UpdateOutcome.FAILED, "Version $version couldn't be installed: ${e.message ?: e.javaClass.simpleName}")
        }
    }

    private fun triedLately(version: Long): Boolean {
        val last = state.attempt?.takeIf { it.versionCode == version } ?: return false
        // A try "in the future" means the clock was set back: it doesn't count.
        return Duration.between(last.at, clock.instant()).let { !it.isNegative && it < RETRY_AFTER }
    }

    private fun tried(version: Long) {
        state.attempt = UpdateAttempt(version, clock.instant())
    }

    private fun waitForExit(version: Long) = say(version, UpdateOutcome.WAITS_FOR_EXIT, "Version $version is ready. It installs once you leave the app.")

    private fun say(version: Long, outcome: UpdateOutcome, text: String) {
        state.result = UpdateResult(text, clock.instant(), version, outcome)
    }

    companion object {
        val RETRY_AFTER: Duration = Duration.ofDays(1)
    }
}

/**
 * Whether the user is in the middle of something an update would end: the app is on screen, or a meal is being logged
 * and another app covers it, such as the camera (for up to [UNFINISHED]).
 */
class AppUse {
    @Volatile var loggingMeal = false
    @Volatile private var onScreen = false
    @Volatile private var hiddenAt: Instant? = null

    fun shown() {
        onScreen = true
    }

    fun hidden(now: Instant) {
        hiddenAt = now
        onScreen = false
    }

    fun inUse(now: Instant): Boolean =
        onScreen || loggingMeal && hiddenAt.let { it != null && Duration.between(it, now) < UNFINISHED }

    companion object {
        val UNFINISHED: Duration = Duration.ofMinutes(10)
    }
}

/** Lowercase hex. */
fun sha256(file: File): String {
    val digest = MessageDigest.getInstance("SHA-256")
    DigestInputStream(file.inputStream(), digest).use { input ->
        val buffer = ByteArray(64 * 1024)
        while (input.read(buffer) >= 0) Unit
    }
    return digest.digest().joinToString("") { "%02x".format(it) }
}
