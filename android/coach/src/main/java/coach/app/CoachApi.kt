package coach.app

import java.io.IOException
import java.net.HttpURLConnection
import java.net.URI
import java.net.URLEncoder
import java.time.Instant
import java.time.ZoneId
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject

/** The server refused the app token: the app needs pairing again. */
class NotPairedException : IOException("The server no longer accepts this phone. Pair again.")

/** The newest glucose reading the server has, whenever it was taken. */
data class Glucose(val mgDl: Double, val time: Instant, val source: String)

data class Today(val date: String, val steps: Long, val glucose: Glucose?)

/** The newest sample the server holds for one type from one source app. */
data class SourceStatus(val type: String, val source: String, val newest: Instant, val count: Long)

data class SyncStatus(val lastUpload: Instant?, val sources: List<SourceStatus>)

/** JSON over HTTP to the coach server on the NAS (Tailscale only). */
class CoachApi(private val baseUrl: String, private val token: String? = null) {

    /** Exchanges the one-time code shown by `python -m coach pair-code` for an app token. */
    suspend fun pair(code: String): String =
        call("POST", "/pair", JSONObject().put("code", code).toString()).getString("token")

    suspend fun upload(batch: SampleBatch, zone: ZoneId = ZoneId.systemDefault()) {
        call("POST", "/samples", batch.toJson(zone.id))
    }

    /** Today's totals, with "today" taken in the phone's current zone. */
    suspend fun today(zone: ZoneId = ZoneId.systemDefault()): Today {
        val body = call("GET", "/today?zone=" + URLEncoder.encode(zone.id, Charsets.UTF_8), null)
        val glucose = body.optJSONObject("glucose")?.let {
            Glucose(it.getDouble("mg_dl"), Instant.parse(it.getString("time")), it.getString("source"))
        }
        return Today(body.getString("date"), body.getLong("steps"), glucose)
    }

    /** What the server has received: when the phone last uploaded, and the newest sample per type and source. */
    suspend fun status(): SyncStatus {
        val body = call("GET", "/status", null)
        val types = body.getJSONArray("types")
        return SyncStatus(
            lastUpload = if (body.isNull("last_upload")) null else Instant.parse(body.getString("last_upload")),
            sources = (0 until types.length()).map { i ->
                val t = types.getJSONObject(i)
                SourceStatus(t.getString("type"), t.getString("source"), Instant.parse(t.getString("newest")), t.getLong("count"))
            },
        )
    }

    private suspend fun call(method: String, path: String, body: String?): JSONObject = withContext(Dispatchers.IO) {
        val conn = URI(baseUrl.trimEnd('/') + path).toURL().openConnection() as HttpURLConnection
        try {
            conn.requestMethod = method
            conn.connectTimeout = 15_000
            conn.readTimeout = 30_000
            token?.let { conn.setRequestProperty("Authorization", "Bearer $it") }
            if (body != null) {
                conn.doOutput = true
                conn.setRequestProperty("Content-Type", "application/json")
                conn.outputStream.use { it.write(body.toByteArray()) }
            }
            val status = conn.responseCode
            val text = (if (status < 400) conn.inputStream else conn.errorStream)?.use { it.readBytes().decodeToString() }.orEmpty()
            when {
                status == 401 -> throw NotPairedException()
                status >= 400 -> throw IOException(
                    runCatching { JSONObject(text).getString("error") }.getOrDefault("server said $status")
                )
            }
            JSONObject(text.ifEmpty { "{}" })
        } finally {
            conn.disconnect()
        }
    }
}
