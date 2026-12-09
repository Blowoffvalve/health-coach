package coach.app

import android.content.Context
import java.time.Instant

/** Pairing and sync state, in app-private storage. */
class Settings(context: Context) : TokenStore, WatchdogState {
    private val prefs = context.getSharedPreferences("coach", Context.MODE_PRIVATE)

    val serverUrl: String? get() = prefs.getString(SERVER_URL, null)
    val appToken: String? get() = prefs.getString(APP_TOKEN, null)
    val paired: Boolean get() = serverUrl != null && appToken != null

    /** A new pairing starts a fresh Health Connect history, so the new server gets the full backfill. */
    fun pair(serverUrl: String, appToken: String) {
        prefs.edit().putString(SERVER_URL, serverUrl).putString(APP_TOKEN, appToken)
            .remove(CHANGES_TOKEN).remove(CHANGES_TYPES).remove(CHANGES_PENDING).remove(LAST_SYNC).commit()
    }

    fun unpair() {
        prefs.edit().remove(APP_TOKEN).remove(CHANGES_TOKEN).remove(CHANGES_TYPES).remove(CHANGES_PENDING).commit()
    }

    override var changes: ChangesToken?
        get() {
            val token = prefs.getString(CHANGES_TOKEN, null) ?: return null
            // Tokens saved before all eight types were synced have no types: they followed steps only.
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

    /** When this phone last finished a sync with the server. */
    var lastSync: Instant?
        get() = prefs.getString(LAST_SYNC, null)?.let(Instant::parse)
        set(value) { prefs.edit().putString(LAST_SYNC, value?.toString()).commit() }

    override var alertedFor: String?
        get() = prefs.getString(ALERTED_FOR, null)
        set(value) { prefs.edit().putString(ALERTED_FOR, value).commit() }

    private companion object {
        const val SERVER_URL = "server_url"
        const val APP_TOKEN = "app_token"
        const val CHANGES_TOKEN = "hc_changes_token"
        const val CHANGES_TYPES = "hc_changes_types"
        const val CHANGES_PENDING = "hc_backfill_pending"
        const val LAST_SYNC = "last_sync"
        const val ALERTED_FOR = "glucose_stall_alerted_for"
    }
}
