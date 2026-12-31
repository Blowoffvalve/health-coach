package coach.app

import android.content.Context
import java.time.Instant
import java.time.LocalDate
import java.time.LocalTime
import org.json.JSONObject

/** Pairing and sync state, in app-private storage. */
class Settings(private val context: Context) : TokenStore, WatchdogState, UnlockState {
    private val prefs = context.getSharedPreferences("coach", Context.MODE_PRIVATE)

    val serverUrl: String? get() = prefs.getString(SERVER_URL, null)
    val appToken: String? get() = prefs.getString(APP_TOKEN, null)
    val paired: Boolean get() = serverUrl != null && appToken != null

    /** Whether the owner has agreed to their data being stored ([Consent]). True for a phone paired before the app asked. */
    var agreed: Boolean
        get() = prefs.getBoolean(AGREED, true)
        set(value) { prefs.edit().putBoolean(AGREED, value).commit() }

    /** Whose circle this phone is paired for ([Consent.circle]); null until the server has said since pairing. */
    var circle: String?
        get() = prefs.getString(CIRCLE, null)
        private set(value) { prefs.edit().putString(CIRCLE, value).commit() }

    /** The day the data is deleted while the owner has coach turned off, as last seen on the server, so that it's known offline; null while it is on. */
    var deletedOn: LocalDate?
        get() = prefs.getString(DELETED_ON, null)?.let(LocalDate::parse)
        set(value) { prefs.edit().putString(DELETED_ON, value?.toString()).commit() }

    /** What the server says about the owner's answers and whether coach is on, kept for when it can't be reached. */
    fun keep(consent: Consent) {
        // Before `agreed`, which lets things be sent.
        consent.circle?.let {
            circle = it
            WeightUploads.queue(context).dropOthers()
        }
        agreed = consent.agreed
        aiPhotos = consent.allows(Consent.AI_PHOTOS)
        deletedOn = consent.deletedOn
    }

    /** Whether the server may have something to say: also while coach is off, that the data is about to be deleted. */
    val listens: Boolean get() = active || paired && deletedOn != null

    /** Paired and agreed: only then does anything about the owner leave the phone. */
    val active: Boolean get() = paired && agreed

    /** Whether the owner lets AI read photos and write messages, as last seen on the server, so that it's known offline. */
    var aiPhotos: Boolean
        get() = prefs.getBoolean(AI_PHOTOS, true)
        set(value) { prefs.edit().putBoolean(AI_PHOTOS, value).commit() }

    /** The modules switched on, as last seen on the server, so that it's known offline and in the background. */
    var modules: Modules
        get() = prefs.getStringSet(MODULES_OFF, null)?.let { off -> Modules(Module.entries.filter { it.wire !in off }.toSet()) } ?: Modules.ALL
        set(value) { prefs.edit().putStringSet(MODULES_OFF, Module.entries.filter { it !in value }.map { it.wire }.toSet()).commit() }

    /** Which Home to show, as last seen on the server. A phone paired before there were two keeps the one it had. */
    var home: HomeChoice
        get() = HomeChoice(prefs.getBoolean(SIMPLE_HOME, false), prefs.getString(OWNER_NAME, null))
        set(value) { prefs.edit().putBoolean(SIMPLE_HOME, value.simple).putString(OWNER_NAME, value.name).commit() }

    /** A new pairing starts a fresh Health Connect history, so the new server gets the full backfill. */
    fun pair(serverUrl: String, appToken: String) {
        prefs.edit().putString(SERVER_URL, serverUrl).putString(APP_TOKEN, appToken)
            .remove(CHANGES_TOKEN).remove(CHANGES_TYPES).remove(CHANGES_PENDING).remove(LAST_SYNC).remove(LAST_MESSAGE)
            .remove(USUAL_WAKE).remove(REPORTED_UNLOCK).remove(BACKFILL_FROM).remove(DELETED_ON).remove(LAST_WEIGHT).remove(CIRCLE).putBoolean(AGREED, false).remove(AI_PHOTOS).remove(MODULES_OFF)
            // As new circles start, until the server says.
            .putBoolean(SIMPLE_HOME, true).remove(OWNER_NAME)
            .remove(MOVE_SERVER).remove(MOVE_CODE).remove(MOVE_TOKEN).commit()
        WeightUploads.queue(context).dropUnnamed()
        DoseReminders.clear(context)
    }

    /** The move to this phone that waits for the old one, so closing the app doesn't lose its number. */
    var move: PendingMove?
        get() {
            val link = MoveLink(prefs.getString(MOVE_SERVER, null) ?: return null, prefs.getString(MOVE_CODE, null) ?: return null)
            return PendingMove(link, prefs.getString(MOVE_TOKEN, null) ?: return null)
        }
        set(value) {
            prefs.edit().putString(MOVE_SERVER, value?.link?.server).putString(MOVE_CODE, value?.link?.code)
                .putString(MOVE_TOKEN, value?.token).commit()
        }

    fun unpair() {
        prefs.edit().remove(APP_TOKEN).remove(CHANGES_TOKEN).remove(CHANGES_TYPES).remove(CHANGES_PENDING).remove(LAST_MESSAGE)
            .remove(BACKFILL_FROM).remove(DELETED_ON).remove(LAST_WEIGHT).commit()
        DoseReminders.clear(context)
    }

    /** The owner doesn't want to be asked again to put the next medicine on their home screen. */
    var noHomeScreen: Boolean
        get() = prefs.getBoolean(NO_HOME_SCREEN, false)
        set(value) { prefs.edit().putBoolean(NO_HOME_SCREEN, value).commit() }

    /** The id of the last message from the notification stream shown here: the server sends what came after it. */
    var lastMessageId: Long?
        get() = prefs.getLong(LAST_MESSAGE, -1).takeIf { it >= 0 }
        set(value) { prefs.edit().apply { if (value == null) remove(LAST_MESSAGE) else putLong(LAST_MESSAGE, value) }.commit() }

    override var changes: ChangesToken?
        get() {
            val token = prefs.getString(CHANGES_TOKEN, null) ?: return null
            // Tokens saved before the other types were synced have no types: they followed steps only.
            return ChangesToken(
                token,
                prefs.getString(CHANGES_TYPES, null) ?: "steps",
                prefs.getStringSet(CHANGES_PENDING, null).orEmpty().toSet(),
            )
        }
        // commit, not apply: the token must be on disk before the next run reads it.
        set(value) {
            prefs.edit().putString(CHANGES_TOKEN, value?.token).putString(CHANGES_TYPES, value?.types)
                .putStringSet(CHANGES_PENDING, value?.pending).commit()
        }

    override var backfillFrom: Instant?
        get() = prefs.getString(BACKFILL_FROM, null)?.let(Instant::parse)
        set(value) { prefs.edit().putString(BACKFILL_FROM, value?.toString()).commit() }

    override var wakeSetting: LocalTime?
        get() = prefs.getString(USUAL_WAKE, null)?.let(LocalTime::parse)
        set(value) { prefs.edit().putString(USUAL_WAKE, value?.toString()).commit() }

    override var reportedUnlock: Instant?
        get() = prefs.getString(REPORTED_UNLOCK, null)?.let(Instant::parse)
        set(value) { prefs.edit().putString(REPORTED_UNLOCK, value?.toString()).commit() }

    /** The newest weight the server had when last asked, so that it's known offline. */
    var lastWeight: Weight?
        get() = prefs.getString(LAST_WEIGHT, null)?.let { Weight.of(JSONObject(it)) }
        set(value) { prefs.edit().putString(LAST_WEIGHT, value?.toJson()?.toString()).commit() }

    /** When this phone last finished a sync with the server. */
    var lastSync: Instant?
        get() = prefs.getString(LAST_SYNC, null)?.let(Instant::parse)
        set(value) { prefs.edit().putString(LAST_SYNC, value?.toString()).commit() }

    // Before reminders, this held "none in the last day" when there was no recent reading: read as no stall.
    override var stallFrom: Instant?
        get() = prefs.getString(STALL_FROM, null)?.let { runCatching { Instant.parse(it) }.getOrNull() }
        set(value) { prefs.edit().putString(STALL_FROM, value?.toString()).commit() }

    override var notifiedAt: Instant?
        get() = prefs.getString(STALL_NOTIFIED_AT, null)?.let { runCatching { Instant.parse(it) }.getOrNull() }
        set(value) { prefs.edit().putString(STALL_NOTIFIED_AT, value?.toString()).commit() }

    private companion object {
        const val SERVER_URL = "server_url"
        const val APP_TOKEN = "app_token"
        const val MOVE_SERVER = "move_server"
        const val MOVE_CODE = "move_code"
        const val MOVE_TOKEN = "move_token"
        const val AGREED = "agreed"
        const val CIRCLE = "circle"
        const val AI_PHOTOS = "ai_photos"
        const val MODULES_OFF = "modules_off"
        const val SIMPLE_HOME = "simple_home"
        const val OWNER_NAME = "owner_name"
        const val CHANGES_TOKEN = "hc_changes_token"
        const val CHANGES_TYPES = "hc_changes_types"
        const val CHANGES_PENDING = "hc_backfill_pending"
        const val BACKFILL_FROM = "hc_backfill_from"
        const val DELETED_ON = "deleted_on"
        const val LAST_SYNC = "last_sync"
        const val LAST_WEIGHT = "last_weight"
        const val STALL_FROM = "glucose_stall_alerted_for"
        const val STALL_NOTIFIED_AT = "glucose_stall_notified_at"
        const val USUAL_WAKE = "usual_wake" // the set wake time, under its old name so phones keep theirs
        const val REPORTED_UNLOCK = "reported_unlock"
        const val NO_HOME_SCREEN = "no_home_screen"
        const val LAST_MESSAGE = "last_message_id"
    }
}
