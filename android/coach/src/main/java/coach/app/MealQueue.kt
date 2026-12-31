package coach.app

import java.io.File
import java.time.OffsetDateTime
import java.time.ZoneId
import java.util.Properties
import java.util.UUID
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

/**
 * A meal waiting to be sent: [id] is chosen here, so the server stores it once however often it arrives. It has a
 * photo, or only its [caption] (a few words, when the plate is gone), or [sameAs]: an earlier meal's id, logged again.
 * [kcal]: its calories as the owner typed them, with the [caption] for a name: nothing is estimated.
 * [marked]: the photo is the copy with the user's marks on it, saying which food they ate.
 */
data class PendingMeal(
    val id: String,
    val time: OffsetDateTime,
    val zone: String,
    val caption: String?,
    val sameAs: String? = null,
    val marked: Boolean = false,
    val kcal: Int? = null,
)

/**
 * Meals logged but not yet on the server, kept in [dir] (app-private storage) until the server has them.
 * Each meal is `<id>.properties` and, if it has a photo, `<id>.jpg`; the properties file is written last, so a meal
 * is in the queue only once its photo is whole.
 */
class MealQueue(private val dir: File) {

    /**
     * Saves a meal to send: a photo ([jpeg], [marked] if the user's marks are drawn on it), a [caption] alone, or the same as meal [sameAs]. Call before trying the
     * network, so a failed upload loses nothing.
     */
    fun add(
        jpeg: ByteArray?,
        caption: String?,
        time: OffsetDateTime,
        zone: ZoneId,
        sameAs: String? = null,
        marked: Boolean = false,
        kcal: Int? = null,
    ): PendingMeal {
        dir.mkdirs()
        val meal = PendingMeal(UUID.randomUUID().toString(), time, zone.id, caption?.trim()?.ifEmpty { null }, sameAs, marked, kcal)
        jpeg?.let { File(dir, "${meal.id}.jpg").writeBytes(it) }
        val props = Properties().apply {
            setProperty("time", meal.time.toString())
            setProperty("zone", meal.zone)
            meal.caption?.let { setProperty("caption", it) }
            meal.sameAs?.let { setProperty("same_as", it) }
            meal.kcal?.let { setProperty("kcal", it.toString()) }
            if (meal.marked) setProperty("marked", "true")
        }
        val tmp = File(dir, "${meal.id}.properties.tmp")
        tmp.outputStream().use { props.store(it, null) }
        check(tmp.renameTo(File(dir, "${meal.id}.properties"))) { "couldn't save the meal to send later" }
        return meal
    }

    /** Meals still to send, oldest first. */
    fun pending(): List<PendingMeal> =
        dir.listFiles { f -> f.name.endsWith(".properties") }.orEmpty().map { file ->
            val props = Properties().apply { file.inputStream().use { load(it) } }
            PendingMeal(file.name.removeSuffix(".properties"), OffsetDateTime.parse(props.getProperty("time")),
                props.getProperty("zone"), props.getProperty("caption"), props.getProperty("same_as"),
                marked = props.getProperty("marked") == "true", kcal = props.getProperty("kcal")?.toInt())
        }.sortedBy { it.time.toInstant() }

    /** Sends pending meals through [upload] (with the photo, null for a meal without one), oldest first: see [sendWaiting]. */
    suspend fun send(upload: suspend (PendingMeal, ByteArray?) -> LoggedMeal): SendResult<PendingMeal, LoggedMeal> = lock.withLock {
        sendWaiting(pending(), { meal -> upload(meal, File(dir, "${meal.id}.jpg").takeIf { it.exists() }?.readBytes()) }) { meal, _ -> remove(meal.id) }
    }

    /** Whether meal [id] is still waiting to be sent. */
    fun has(id: String) = File(dir, "$id.properties").exists()

    /** Drops a meal from the queue: sent, or discarded by the user. */
    fun remove(id: String) {
        File(dir, "$id.properties").delete()
        File(dir, "$id.jpg").delete()
    }

    /** Drops every meal still waiting: the owner turned off coach. */
    suspend fun clear() = lock.withLock { pending().forEach { remove(it.id) } }

    private companion object {
        /** One send at a time in the process (not per [dir]): the background job and the capture screen share it. */
        val lock = Mutex()
    }
}
