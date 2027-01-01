package coach.app

import java.io.File
import java.time.Instant
import java.time.OffsetDateTime
import java.time.ZoneId
import java.util.Properties
import java.util.UUID
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

/**
 * A meal waiting to be sent: [id] is chosen here, so the server stores it once however often it arrives. It has a
 * photo, or only its [caption] (a few words, when the plate is gone), or [sameAs]: an earlier meal's id, logged again.
 * [kcal]: its calories, if they are known: as the owner gave them, so that nothing is estimated, or those of the meal it is the [sameAs], whose
 * name the [caption] is then.
 * [marked]: the photo is the copy with the user's marks on it, saying which food they ate. [added]: when it was logged; null for one an older app
 * queued.
 */
data class PendingMeal(
    val id: String,
    val time: OffsetDateTime,
    val zone: String,
    val caption: String?,
    val sameAs: String? = null,
    val marked: Boolean = false,
    val kcal: Int? = null,
    val added: Instant? = null,
) {
    /** The calories the owner gave this meal itself, which no estimate replaces. */
    val givenKcal: Int? get() = kcal.takeIf { sameAs == null }
}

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
        now: Instant = Instant.now(),
    ): PendingMeal {
        dir.mkdirs()
        val meal = PendingMeal(UUID.randomUUID().toString(), time, zone.id, caption?.trim()?.ifEmpty { null }, sameAs, marked, kcal, now)
        jpeg?.let { File(dir, "${meal.id}.jpg").writeBytes(it) }
        write(meal)
        return meal
    }

    private fun write(meal: PendingMeal) = synchronized(files) {
        dir.mkdirs()
        val props = Properties().apply {
            setProperty("time", meal.time.toString())
            setProperty("zone", meal.zone)
            meal.caption?.let { setProperty("caption", it) }
            meal.sameAs?.let { setProperty("same_as", it) }
            meal.kcal?.let { setProperty("kcal", it.toString()) }
            if (meal.marked) setProperty("marked", "true")
            meal.added?.let { setProperty("added", it.toString()) }
        }
        val tmp = File(dir, "${meal.id}.properties.tmp")
        tmp.outputStream().use { props.store(it, null) }
        check(tmp.renameTo(File(dir, "${meal.id}.properties"))) { "couldn't save the meal to send later" }
    }

    /**
     * The owner gave the calories of [meal]: typed, or those of another meal, whose name [like] is. They stay, whatever the server makes of the
     * photo. Should it have been sent meanwhile, it goes once more, only to say so.
     */
    fun giveCalories(meal: PendingMeal, kcal: Int, like: String? = null) = synchronized(files) {
        val waiting = find(meal.id)
        val now = waiting ?: meal.copy(marked = false)
        val name = now.caption ?: like
        write(now.copy(kcal = kcal.coerceAtMost(CoachApi.MEAL_KCAL_MAX), sameAs = null, caption = name ?: DayOfMeals.PHOTO.takeIf { waiting == null }))
    }

    /** Meal [id], while it waits. */
    fun find(id: String): PendingMeal? = synchronized(files) { File(dir, "$id.properties").takeIf { it.exists() }?.let(::read) }

    /** Its photo, null if it was logged in words. */
    fun photo(id: String): ByteArray? = File(dir, "$id.jpg").takeIf { it.exists() }?.readBytes()

    private fun read(file: File): PendingMeal {
        val props = Properties().apply { file.inputStream().use { load(it) } }
        return PendingMeal(file.name.removeSuffix(".properties"), OffsetDateTime.parse(props.getProperty("time")),
            props.getProperty("zone"), props.getProperty("caption"), props.getProperty("same_as"),
            marked = props.getProperty("marked") == "true", kcal = props.getProperty("kcal")?.toInt(), added = props.getProperty("added")?.let(Instant::parse))
    }

    /** Meals still to send, oldest first. */
    fun pending(): List<PendingMeal> = synchronized(files) {
        dir.listFiles { f -> f.name.endsWith(".properties") }.orEmpty().map(::read).sortedBy { it.time.toInstant() }
    }

    /**
     * Sends pending meals through [upload] (with the photo, null for a meal without one), oldest first: see [sendWaiting]. The server answers with
     * an estimate if the owner gave the calories only while the photo was on its way, or after a try whose answer was lost: [correct] then sets
     * its total to theirs. [takeBack] deletes one on the server that the owner discarded while it was on its way.
     */
    suspend fun send(
        upload: suspend (PendingMeal, ByteArray?) -> LoggedMeal,
        correct: suspend (id: String, kcal: Int) -> LoggedMeal,
        takeBack: suspend (id: String) -> Unit,
    ): SendResult<PendingMeal, LoggedMeal> = lock.withLock {
        sendWaiting(pending(), { listed ->
            // As it is now: the owner may have changed it while the ones before it were sent.
            val meal = find(listed.id) ?: throw TAKEN_BACK
            var logged = upload(meal, photo(meal.id))
            if (synchronized(files) { meal.id in discarded }) {
                takeBack(meal.id)
                throw TAKEN_BACK
            }
            var total = logged.meal.totalKcal
            while (true) {
                val now = find(meal.id) ?: break
                val given = now.givenKcal
                if (given != null && given != total) {
                    logged = correct(meal.id, given)
                    total = given
                } else if (removeIfStill(now)) break
            }
            logged
        }) { meal, refused ->
            // One refused while the owner gave its calories may be taken with those.
            if (refused) removeIfStill(meal)
        }
    }

    /** False if the owner has changed it since [meal] was read. */
    private fun removeIfStill(meal: PendingMeal): Boolean = synchronized(files) { (find(meal.id) == meal).also { if (it) remove(meal.id) } }

    /** Whether meal [id] is still waiting to be sent. */
    fun has(id: String) = File(dir, "$id.properties").exists()

    /** The owner doesn't want meal [id] logged after all. */
    fun discard(id: String) = synchronized(files) {
        discarded += id
        remove(id)
    }

    /** Drops a meal from the queue: it was sent. */
    fun remove(id: String) {
        synchronized(files) {
            File(dir, "$id.properties").delete()
            File(dir, "$id.jpg").delete()
        }
    }

    /** Drops every meal still waiting: the owner turned off coach. */
    suspend fun clear() = lock.withLock { pending().forEach { remove(it.id) } }

    private companion object {
        /** One send at a time in the process (not per [dir]): the background job and the capture screen share it. */
        val lock = Mutex()

        /** Held for moments only: the owner can change a meal while it is being sent. */
        val files = Any()
        val discarded = mutableSetOf<String>()

        /** Nothing left to send: as final as a refusal. */
        val TAKEN_BACK = ServerError(410, "the owner took it back")
    }
}
