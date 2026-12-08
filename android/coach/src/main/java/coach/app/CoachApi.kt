package coach.app

import java.io.IOException
import java.net.HttpURLConnection
import java.net.URI
import java.net.URLEncoder
import java.time.ZoneId
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

/** The server refused the app token: the app needs pairing again. */
class NotPairedException : IOException("The server no longer accepts this phone. Pair again.")

data class Today(val date: String, val steps: Long)

/** JSON over HTTP to the coach server on the NAS (Tailscale only). */
class CoachApi(private val baseUrl: String, private val token: String? = null) {

    /** Exchanges the one-time code shown by `python -m coach pair-code` for an app token. */
    suspend fun pair(code: String): String =
        call("POST", "/pair", JSONObject().put("code", code)).getString("token")

    suspend fun upload(batch: SampleBatch) {
        val samples = JSONArray()
        batch.samples.forEach {
            samples.put(JSONObject()
                .put("id", it.id).put("type", "steps").put("source", it.source)
                .put("start", it.start.toString()).put("end", it.end.toString())
                .put("start_offset", it.startOffsetSeconds ?: JSONObject.NULL)
                .put("end_offset", it.endOffsetSeconds ?: JSONObject.NULL)
                .put("count", it.count))
        }
        call("POST", "/samples", JSONObject().put("samples", samples).put("deleted", JSONArray(batch.deleted)))
    }

    /** Today's totals, with "today" taken in the phone's current zone. */
    suspend fun today(zone: ZoneId = ZoneId.systemDefault()): Today {
        val body = call("GET", "/today?zone=" + URLEncoder.encode(zone.id, Charsets.UTF_8), null)
        return Today(body.getString("date"), body.getLong("steps"))
    }

    private suspend fun call(method: String, path: String, body: JSONObject?): JSONObject = withContext(Dispatchers.IO) {
        val conn = URI(baseUrl.trimEnd('/') + path).toURL().openConnection() as HttpURLConnection
        try {
            conn.requestMethod = method
            conn.connectTimeout = 15_000
            conn.readTimeout = 30_000
            token?.let { conn.setRequestProperty("Authorization", "Bearer $it") }
            if (body != null) {
                conn.doOutput = true
                conn.setRequestProperty("Content-Type", "application/json")
                conn.outputStream.use { it.write(body.toString().toByteArray()) }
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
