package coach.app

import java.io.File
import java.time.OffsetDateTime
import java.time.ZoneId
import java.util.Properties
import java.util.UUID
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONObject

/** A typed weight waiting to be sent: [id] is chosen here, so the server stores it once however often it arrives. [time]: when they weighed. */
data class PendingWeight(val id: String, val time: OffsetDateTime, val kg: Double) {
    /**
     * As `POST /weights` takes it. [zone] is where the phone is now, not where they weighed: the server takes it for the owner's time zone,
     * and [time] has its own offset.
     */
    fun toJson(zone: ZoneId): JSONObject = JSONObject().put("id", id).put("weight_kg", kg).put("time", time.toString()).put("zone", zone.id)
}

/**
 * Weights typed in but not yet on the server, kept in [dir] (app-private storage) until the server has them, by the same rules as meals
 * ([sendWaiting]). One the server refuses for good is kept aside ([refused]) until the user has been told.
 */
class WeightQueue(private val dir: File) {
    /** Saves a weight to send. Call before trying the network, so a failed upload loses nothing. */
    fun add(kg: Double, time: OffsetDateTime): PendingWeight {
        dir.mkdirs()
        val weight = PendingWeight(UUID.randomUUID().toString(), time, kg)
        val props = Properties().apply {
            setProperty("time", time.toString())
            setProperty("kg", kg.toString())
        }
        val tmp = File(dir, "${weight.id}.tmp")
        tmp.outputStream().use { props.store(it, null) }
        check(tmp.renameTo(file(weight.id, WAITING))) { "couldn't save the weight to send later" }
        return weight
    }

    /** Weights still to send, oldest first. */
    fun pending(): List<PendingWeight> = kept(WAITING)

    /** Those the server refused for good, which the user hasn't been told about. */
    fun refused(): List<PendingWeight> = kept(REFUSED)

    /** Whether weight [id] is still waiting to be sent. */
    fun has(id: String) = file(id, WAITING).exists()

    /** Sends what waits through [upload], oldest first: see [sendWaiting]. */
    suspend fun send(upload: suspend (PendingWeight) -> LoggedWeight): SendResult<PendingWeight, LoggedWeight> = lock.withLock {
        sendWaiting(pending(), upload) { weight, refused ->
            val sent = file(weight.id, WAITING)
            if (refused) sent.renameTo(file(weight.id, REFUSED)) else sent.delete()
        }
    }

    /** The user knows that weight [id] was refused. */
    fun told(id: String) {
        file(id, REFUSED).delete()
    }

    /** Drops everything: the owner turned off coach. */
    suspend fun clear() = lock.withLock { dir.listFiles().orEmpty().forEach { it.delete() } }

    private fun file(id: String, state: String) = File(dir, id + state)

    private fun kept(state: String) = dir.listFiles { f -> f.name.endsWith(state) }.orEmpty().map { file ->
        val props = Properties().apply { file.inputStream().use { load(it) } }
        PendingWeight(file.name.removeSuffix(state), OffsetDateTime.parse(props.getProperty("time")), props.getProperty("kg").toDouble())
    }.sortedBy { it.time.toInstant() }

    companion object {
        private const val WAITING = ".properties"
        private const val REFUSED = ".refused"

        /** One send at a time in the process: the background job and the weight screen share it. */
        private val lock = Mutex()

        /** The last weight, by when it was measured: the newest the server had, or one still [waiting]. */
        fun last(server: Weight?, waiting: List<PendingWeight>): Weight? =
            (listOfNotNull(server) + waiting.map { Weight(it.id, it.kg, it.time) }).sortedBy { it.time.toInstant() }.lastOrNull()
    }
}
