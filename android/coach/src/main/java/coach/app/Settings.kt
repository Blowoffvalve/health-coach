package coach.app

import android.content.Context

/** Pairing and sync state, in app-private storage. */
class Settings(context: Context) : TokenStore, WatchdogState {
    private val prefs = context.getSharedPreferences("coach", Context.MODE_PRIVATE)

    val serverUrl: String? get() = prefs.getString(SERVER_URL, null)
    val appToken: String? get() = prefs.getString(APP_TOKEN, null)
    val paired: Boolean get() = serverUrl != null && appToken != null

    /** A new pairing starts a fresh Health Connect history, so the new server gets the full backfill. */
    fun pair(serverUrl: String, appToken: String) {
        prefs.edit().putString(SERVER_URL, serverUrl).putString(APP_TOKEN, appToken).remove(CHANGES_TOKEN).commit()
    }

    fun unpair() {
        prefs.edit().remove(APP_TOKEN).remove(CHANGES_TOKEN).commit()
    }

    override var changesToken: String?
        get() = prefs.getString(CHANGES_TOKEN, null)
        // commit, not apply: the token must be on disk before the next run reads it.
        set(value) { prefs.edit().putString(CHANGES_TOKEN, value).commit() }

    override var alertedFor: String?
        get() = prefs.getString(ALERTED_FOR, null)
        set(value) { prefs.edit().putString(ALERTED_FOR, value).commit() }

    private companion object {
        const val SERVER_URL = "server_url"
        const val APP_TOKEN = "app_token"
        const val CHANGES_TOKEN = "hc_changes_token"
        const val ALERTED_FOR = "glucose_stall_alerted_for"
    }
}
