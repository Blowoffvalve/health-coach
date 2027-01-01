package coach.app

import java.io.File
import java.io.IOException
import java.time.Duration
import java.time.Instant
import java.time.OffsetDateTime
import java.time.ZoneId
import java.util.Properties
import java.util.UUID
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONArray
import org.json.JSONObject

/**
 * A meal waiting to be sent: [id] is chosen here, so the server stores it once however often it arrives. It has a
 * photo, or only its [caption] (a few words, when the plate is gone), or [sameAs]: an earlier meal's id, logged again.
 * [kcal]: its calories, if they are known: as the owner gave them, so that nothing is estimated, or those of the meal it is the [sameAs], whose
 * name the [caption] is then. [items] and [notEaten]: likewise what was in it, if that is known.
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
    val items: List<MealItem>? = null,
    val notEaten: List<MealItem>? = null,
) {
    /** The calories the owner gave this meal itself, which no estimate replaces. */
    val givenKcal: Int? get() = kcal.takeIf { sameAs == null }

    /** As the server will have it, as far as the phone can tell. */
    fun asMeal() = Meal(id, time, caption, items ?: listOf(MealItem(caption ?: DayOfMeals.PHOTO, (kcal ?: 0).coerceAtMost(ITEM_KCAL_MAX))), kcal ?: 0,
        notEaten = notEaten.orEmpty())

    /** With what the owner changed: if that is the food or its calories, it is no longer the same as another meal. */
    fun with(edit: MealEdit): PendingMeal {
        val moved = copy(time = edit.time ?: time)
        if (!edit.isAboutFood) return moved
        return moved.copy(sameAs = null, kcal = edit.applyTo(asMeal()).totalKcal, items = edit.items ?: items, notEaten = edit.notEaten ?: notEaten)
    }

    private companion object {
        /** The most the server takes for one item (`ITEM_KCAL`). */
        const val ITEM_KCAL_MAX = 5_000
    }
}

/**
 * Meals logged but not yet on the server, kept in [dir] (app-private storage) until the server has them, and what the owner changed about meals
 * that it does have ([Correction]), or may have: a try whose answer was lost can have reached it.
 * Each meal is `<id>.properties` and, if it has a photo, `<id>.jpg`; the properties file is written last, so a meal
 * is in the queue only once its photo is whole. `<id>.untried` is there until the first try at sending it. A correction is `<id>.correction`; one
 * the server refused is `<id>.refused`, and `<id>.notified` once a notification said so.
 *
 * [circle]: whose phone it is now ([Settings.circle]); corrections of another's meals are never shown or sent.
 */
class MealQueue(private val dir: File, private val circle: String? = null) {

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
        items: List<MealItem>? = null,
        notEaten: List<MealItem>? = null,
    ): PendingMeal {
        dir.mkdirs()
        val meal = PendingMeal(UUID.randomUUID().toString(), time, zone.id, caption?.trim()?.ifEmpty { null }, sameAs, marked, kcal, now, items, notEaten)
        jpeg?.let { File(dir, "${meal.id}.jpg").writeBytes(it) }
        File(dir, meal.id + UNTRIED).createNewFile()
        write(meal)
        return meal
    }

    private fun write(meal: PendingMeal) = synchronized(files) {
        val props = Properties().apply {
            setProperty("time", meal.time.toString())
            setProperty("zone", meal.zone)
            meal.caption?.let { setProperty("caption", it) }
            meal.sameAs?.let { setProperty("same_as", it) }
            meal.kcal?.let { setProperty("kcal", it.toString()) }
            if (meal.marked) setProperty("marked", "true")
            meal.added?.let { setProperty("added", it.toString()) }
            meal.items?.let { setProperty("items", it.toJson().toString()) }
            meal.notEaten?.let { setProperty("not_eaten", it.toJson().toString()) }
        }
        replace(meal.id + WAITING) { file -> file.outputStream().use { props.store(it, null) } }
    }

    /** Writes the file [name] whole, or leaves it as it was. */
    private fun replace(name: String, fill: (File) -> Unit) {
        dir.mkdirs()
        val tmp = File(dir, "$name.tmp")
        fill(tmp)
        if (!tmp.renameTo(File(dir, name))) throw IOException("couldn't save it")
    }

    /**
     * The owner gave the calories of [meal]: typed, or those of another meal, whose name [like] is. They stay, whatever the server makes of the
     * photo, or has made of it.
     */
    fun giveCalories(meal: PendingMeal, kcal: Int, like: String? = null, now: Instant = Instant.now(), here: ZoneId = ZoneId.systemDefault()) =
        edit(meal.asMeal(), MealEdit(totalKcal = kcal.coerceAtMost(CoachApi.MEAL_KCAL_MAX)), now, here, like)

    /**
     * The owner changed [meal], as they saw it. One that still waits is changed itself. If the server may have it, the change is sent too.
     * [like]: what to call a waiting meal without words.
     */
    fun edit(meal: Meal, edit: MealEdit, now: Instant = Instant.now(), here: ZoneId = ZoneId.systemDefault(), like: String? = null): Unit = synchronized(files) {
        val change = edit.on(meal)
        val waiting = find(meal.id)
        if (waiting != null) write(waiting.with(change).let { it.copy(caption = it.caption ?: like) })
        // Also one of a meal nobody tried to send: a new estimate that waits with it may have to go.
        if (isOnlyHere(meal.id) && correction(meal.id) == null) return
        keep(correctionOf(meal).edited(change, now, here))
    }

    /** The owner says what is wrong with [meal]'s estimate. The old one stays until the new one is there. Answers the request's id. */
    fun estimateAgain(meal: Meal, note: String, now: Instant = Instant.now()): String = synchronized(files) {
        correctionOf(meal).estimateAgain(note.trim(), now).also(::keep).newEstimate!!.id
    }

    /** The owner deleted [meal]. One that can't have reached the server is simply gone. */
    fun delete(meal: Meal, now: Instant = Instant.now()): Unit = synchronized(files) {
        val onlyHere = isOnlyHere(meal.id)
        remove(meal.id)
        if (onlyHere) file(meal.id, CORRECTION).delete() else keep(correctionOf(meal).deleted(now))
    }

    private fun correctionOf(meal: Meal): Correction {
        // The one before was refused, and this is the answer to that.
        told(meal.id)
        return correction(meal.id) ?: Correction(meal, circle)
    }

    /** Whether meal [id] waits and was never tried, so that the server can't have it. */
    private fun isOnlyHere(id: String) = has(id) && file(id, UNTRIED).exists()

    private fun keep(correction: Correction) {
        if (correction.isDone) file(correction.id, CORRECTION).delete()
        else replace(correction.id + CORRECTION) { it.writeText(correction.toJson().toString()) }
    }

    /** What waits to be changed about meal [id]. */
    fun correction(id: String): Correction? = synchronized(files) { read(file(id, CORRECTION), Correction::parse)?.takeIf { it.circle.isMine() } }

    /** All that waits to be changed, also about meals that wait themselves; the change made first comes first. */
    fun corrections(): List<Correction> = synchronized(files) { all(CORRECTION, Correction::parse) { it.circle } }
        .sortedBy { it.deleted ?: it.edited ?: it.newEstimate?.made }

    /** Changes the server refused, which the owner hasn't been told of. */
    fun refused(): List<RefusedChange> = synchronized(files) { all(REFUSED, RefusedChange::parse) { it.circle } }.sortedBy { it.meal.time.toInstant() }

    /** The change to meal [id] that was refused, also once a notification said so. */
    fun refusedChange(id: String): RefusedChange? = synchronized(files) {
        (read(file(id, REFUSED), RefusedChange::parse) ?: read(file(id, NOTIFIED), RefusedChange::parse))?.takeIf { it.circle.isMine() }
    }

    /** The server has the meal of a refused change as [now]. */
    fun isNow(now: Meal): Unit = synchronized(files) {
        val refused = read(file(now.id, REFUSED), RefusedChange::parse) ?: return
        replace(now.id + REFUSED) { it.writeText(refused.copy(meal = now).toJson().toString()) }
    }

    /** A notification said that the change to meal [id] was refused; what it opens is kept for a week. */
    fun notified(id: String): Unit = synchronized(files) {
        file(id, REFUSED).renameTo(file(id, NOTIFIED))
        file(id, NOTIFIED).setLastModified(System.currentTimeMillis())
    }

    /** The owner knows that the change to meal [id] was refused. */
    fun told(id: String): Unit = synchronized(files) {
        file(id, REFUSED).delete()
        file(id, NOTIFIED).delete()
    }

    private fun String?.isMine() = this == null || this == circle

    private fun file(id: String, kind: String) = File(dir, id + kind)

    /** Null also for one that can't be read, so that it can't hold up the rest. */
    private fun <T> read(file: File, parse: (JSONObject) -> T): T? =
        if (file.exists()) runCatching { parse(JSONObject(file.readText())) }.getOrNull() else null

    private fun <T> all(kind: String, parse: (JSONObject) -> T, whose: (T) -> String?): List<T> =
        dir.listFiles { f -> f.name.endsWith(kind) }.orEmpty().mapNotNull { read(it, parse) }.filter { whose(it).isMine() }

    /** Meal [id], while it waits. */
    fun find(id: String): PendingMeal? = synchronized(files) { file(id, WAITING).takeIf { it.exists() }?.let(::read) }

    /** Its photo, null if it was logged in words. */
    fun photo(id: String): ByteArray? = File(dir, "$id.jpg").takeIf { it.exists() }?.readBytes()

    private fun read(file: File): PendingMeal {
        val props = Properties().apply { file.inputStream().use { load(it) } }
        fun items(name: String) = props.getProperty(name)?.let { mealItems(JSONArray(it)) }
        return PendingMeal(file.name.removeSuffix(WAITING), OffsetDateTime.parse(props.getProperty("time")),
            props.getProperty("zone"), props.getProperty("caption"), props.getProperty("same_as"),
            marked = props.getProperty("marked") == "true", kcal = props.getProperty("kcal")?.toInt(), added = props.getProperty("added")?.let(Instant::parse),
            items = items("items"), notEaten = items("not_eaten"))
    }

    /** Meals still to send, oldest first. */
    fun pending(): List<PendingMeal> = synchronized(files) {
        dir.listFiles { f -> f.name.endsWith(WAITING) }.orEmpty().map(::read).sortedBy { it.time.toInstant() }
    }

    /**
     * Sends pending meals through [upload] (with the photo, null for a meal without one), oldest first: see [sendWaiting]. Then, through [sender],
     * the corrections of meals that don't wait themselves. Without a connection it stops at once.
     */
    suspend fun send(upload: suspend (PendingMeal, ByteArray?) -> LoggedMeal, sender: CorrectionSender): SendResult<PendingMeal, LoggedMeal> = lock.withLock {
        synchronized(files) {
            val cutoff = System.currentTimeMillis() - NOTIFIED_KEPT.toMillis()
            dir.listFiles { f -> f.name.endsWith(NOTIFIED) }.orEmpty().filter { it.lastModified() < cutoff }.forEach { it.delete() }
        }
        var outOfReach = false
        val meals = sendWaiting(pending(), { listed ->
            val meal = synchronized(files) {
                // As it is now: the owner may have changed it while the ones before it were sent. From here on the server may have it.
                file(listed.id, UNTRIED).delete()
                find(listed.id)
            } ?: throw TAKEN_BACK
            try {
                upload(meal, photo(meal.id))
            } catch (e: IOException) {
                outOfReach = e !is ServerError
                throw e
            }
        }) { meal, refused ->
            // What the owner changed while it was on its way is a correction by now. One refused meanwhile may be taken as it is now.
            synchronized(files) { if (!refused || find(meal.id) == meal) remove(meal.id) }
        }
        if (outOfReach) return@withLock meals
        val (corrected, problem) = sendCorrections(sender)
        SendResult(meals.logged + corrected, meals.dropped, problem ?: meals.problem)
    }

    private suspend fun sendCorrections(sender: CorrectionSender): Pair<List<LoggedMeal>, String?> {
        val logged = mutableListOf<LoggedMeal>()
        val stuck = mutableSetOf<String>()
        var problem: String? = null
        while (true) {
            // Read again each time: the owner may be changing more.
            val next = corrections().firstOrNull { it.id !in stuck && !has(it.id) } ?: return logged to problem
            try {
                if (next.deleted != null) sender.delete(next, next.deleted)
                else logged += if (next.edit != null) sender.edit(next, next.edit) else sender.estimate(next, next.newEstimate!!)
                finished(next, now = logged.lastOrNull()?.meal?.takeIf { it.id == next.id })
            } catch (e: NotPairedException) {
                throw e
            } catch (e: ServerError) {
                if (e.isForNow && !hasFailedForGood(next, e)) {
                    problem = e.message
                    stuck += next.id
                } else refused(next, isGone = e.status == 404)
            } catch (e: IOException) {
                return logged to (e.message ?: e.javaClass.simpleName)
            }
        }
    }

    /** The part of [sent] that went first is done; what the owner has changed since stays. [now]: the meal as the server has it. */
    private fun finished(sent: Correction, now: Meal?): Boolean = synchronized(files) {
        val kept = correction(sent.id) ?: return false
        val left = when {
            sent.deleted != null -> kept.takeIf { it.deleted != sent.deleted } ?: kept.copy(deleted = null)
            sent.edit != null -> if (kept.edit == sent.edit && kept.edited == sent.edited) kept.copy(edit = null, edited = null, timeSet = null, zone = null) else kept
            else -> if (kept.newEstimate?.id == sent.newEstimate?.id) kept.copy(newEstimate = null) else kept
        }
        keep(left.copy(meal = now ?: left.meal))
        return left != kept
    }

    private fun refused(sent: Correction, isGone: Boolean): Unit = synchronized(files) {
        // Deleted already is what they wanted.
        val isTold = !isGone || correction(sent.id)?.let { it.deleted == null } == true
        // Of a meal that is gone nothing is left to change. Otherwise, if the owner has changed it again since, that is still to be tried.
        if (isGone) file(sent.id, CORRECTION).delete()
        else if (!finished(sent, null)) return
        if (isTold) replace(sent.id + REFUSED) { it.writeText(RefusedChange(sent.meal, isGone, circle).toJson().toString()) }
    }

    /** Whether the model has now failed so often at a new estimate that another try isn't worth what it costs. */
    private fun hasFailedForGood(sent: Correction, e: ServerError): Boolean = synchronized(files) {
        val asked = sent.newEstimate?.takeIf { sent.deleted == null && sent.edit == null && e.status == 502 && e.isCoachs } ?: return false
        if (asked.failed + 1 >= ESTIMATE_TRIES) return true
        correction(sent.id)?.takeIf { it.newEstimate?.id == asked.id }?.let { keep(it.copy(newEstimate = it.newEstimate?.copy(failed = asked.failed + 1))) }
        return false
    }

    /** Whether meal [id] is still waiting to be sent. */
    fun has(id: String) = file(id, WAITING).exists()

    private fun remove(id: String) {
        for (kind in listOf(WAITING, ".jpg", UNTRIED)) file(id, kind).delete()
    }

    /** Drops what was changed about another owner's meals, once it's known whose phone this is. */
    fun dropOthers() = drop { it != null && it != circle }

    /** Drops changes that can't be told whose they are: the phone is being paired, perhaps for someone else. */
    fun dropUnnamed() = drop { it == null }

    private fun drop(which: (String?) -> Boolean): Unit = synchronized(files) {
        dir.listFiles().orEmpty().filter { f -> listOf(CORRECTION, REFUSED, NOTIFIED).any(f.name::endsWith) }
            .filter { f -> which(read(f) { o -> if (o.isNull("circle")) null else o.getString("circle") }) }.forEach { it.delete() }
    }

    /** Drops everything: the owner turned off coach. */
    suspend fun clear(): Unit = lock.withLock { synchronized(files) { dir.listFiles().orEmpty().forEach { it.delete() } } }

    private companion object {
        const val WAITING = ".properties"
        const val UNTRIED = ".untried"
        const val CORRECTION = ".correction"
        const val REFUSED = ".refused"
        const val NOTIFIED = ".notified"

        val NOTIFIED_KEPT: Duration = Duration.ofDays(7)

        /** Each costs a call of the model. They take most of an hour. */
        const val ESTIMATE_TRIES = 10

        /** One send at a time in the process (not per [dir]): the background job and the capture screen share it. */
        val lock = Mutex()

        /** Held for moments only: the owner can change a meal while it is being sent. */
        val files = Any()

        /** Nothing left to send: as final as a refusal. */
        val TAKEN_BACK = ServerError(410, "the owner took it back")
    }
}
