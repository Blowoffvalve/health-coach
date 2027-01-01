package coach.app

import java.io.File
import java.io.IOException
import java.nio.file.Files
import java.time.OffsetDateTime
import java.time.ZoneId
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.async
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.yield
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

/** Meals captured offline wait on disk and reach the server exactly once, whatever the network does. */
class MealQueueTest {
    private val dir = Files.createTempDirectory("meal-queue").toFile()
    private val chicago = ZoneId.of("America/Chicago")
    private val lunch = OffsetDateTime.parse("2026-12-08T12:10:00-06:00")
    private val plate = byteArrayOf(-1, -40, 1, 2, 3)

    private fun plain(o: JSONObject): Map<String, Any?> = o.keys().asSequence().associateWith { o.get(it) }

    /** Stands in for the server: records what it was sent, and answers or fails as told. */
    private inner class FakeServer {
        val sent = mutableListOf<Pair<PendingMeal, ByteArray?>>()
        var fail: ((PendingMeal) -> Exception?) = { null }

        suspend fun send(meal: PendingMeal, jpeg: ByteArray?): LoggedMeal {
            fail(meal)?.let { throw it }
            sent += meal to jpeg
            return logged(meal.id, estimate)
        }

        /** What it makes of a photo; it already has this meal, or takes long enough for the owner to do something meanwhile. */
        var estimate = 650
        val corrected = mutableListOf<Pair<String, Int>>()

        fun logged(id: String, kcal: Int) = LoggedMeal(Meal(id, lunch, null, listOf(MealItem("egusi", 650)), kcal), Budget(kcal, 1726, 1726 - kcal))

        val takenBack = mutableListOf<String>()

        suspend fun takeBack(id: String) { takenBack += id }

        suspend fun correct(id: String, kcal: Int): LoggedMeal = logged(id, kcal).also { corrected += id to kcal }
    }

    @Test
    fun `a queued meal is sent once, with its photo and the time it was eaten, then leaves the queue`() = runTest {
        val queue = MealQueue(dir)
        val meal = queue.add(plate, "egusi and semo", lunch, chicago)
        val server = FakeServer()

        val result = queue.send(server::send, FakeServer()::correct, FakeServer()::takeBack)

        assertEquals(listOf(meal), server.sent.map { it.first })
        assertArrayEquals(plate, server.sent.single().second)
        assertEquals(PendingMeal(meal.id, lunch, "America/Chicago", "egusi and semo"), meal.copy(added = null))
        assertEquals(listOf(meal.id), result.logged.map { it.meal.id })
        assertEquals(emptyList<PendingMeal>(), queue.pending())
        queue.send(server::send, FakeServer()::correct, FakeServer()::takeBack)
        assertEquals(1, server.sent.size)
    }

    @Test
    fun `turning off coach drops what is waiting, photos too`() = runTest {
        val queue = MealQueue(dir)
        queue.add(plate, "egusi", lunch, chicago)
        queue.add(null, "rice", lunch, chicago)
        queue.clear()
        assertEquals(emptyList<PendingMeal>(), queue.pending())
        assertEquals(0, dir.listFiles().orEmpty().size)
    }

    @Test
    fun `a meal described in words, or the same as an earlier one, is queued and sent without a photo`() = runTest {
        val described = MealQueue(dir).add(null, "  2 wraps of eba with egusi ", lunch, chicago)
        val again = MealQueue(dir).add(null, null, lunch.plusHours(1), chicago, sameAs = "earlier-meal")
        val server = FakeServer()

        // A new queue (the app restarted while offline) still has both, as they were.
        assertEquals(listOf(described, again), MealQueue(dir).pending())
        assertEquals(PendingMeal(described.id, lunch, "America/Chicago", "2 wraps of eba with egusi"), described.copy(added = null))
        assertEquals("earlier-meal", again.sameAs)
        MealQueue(dir).send(server::send, FakeServer()::correct, FakeServer()::takeBack)

        assertEquals(listOf(described to null, again to null), server.sent)
        assertEquals(emptyList<PendingMeal>(), MealQueue(dir).pending())
    }

    @Test
    fun `a meal with its calories typed keeps them while it waits`() = runTest {
        val typed = MealQueue(dir).add(null, "jollof rice", lunch, chicago, kcal = 700)
        val server = FakeServer()

        MealQueue(dir).send(server::send, FakeServer()::correct, FakeServer()::takeBack)

        assertEquals(listOf(typed to 700), server.sent.map { it.first to it.first.kcal })
    }

    @Test
    fun `a photo taken before AI was switched off isn't thrown away, nor is anything before the owner agrees`() = runTest {
        val queue = MealQueue(dir)
        val meal = queue.add(plate, null, lunch, chicago)
        for (refusal in listOf(ServerError(403, "AI is off"), NotAgreedException())) {
            val result = queue.send(FakeServer().apply { fail = { refusal } }::send, FakeServer()::correct, FakeServer()::takeBack)
            assertEquals(refusal.message, result.problem)
            assertEquals(listOf(meal), queue.pending())
        }
    }

    @Test
    fun `a photo the user marked is still known as marked after waiting offline`() = runTest {
        val marked = MealQueue(dir).add(plate, null, lunch, chicago, marked = true)
        val plain = MealQueue(dir).add(plate, null, lunch.plusHours(1), chicago)
        val server = FakeServer()

        MealQueue(dir).send(server::send, FakeServer()::correct, FakeServer()::takeBack)

        assertEquals(listOf(marked to true, plain to false), server.sent.map { it.first to it.first.marked })
    }

    @Test
    fun `while the server can't be reached meals wait, across a restart, and are sent once when it's back`() = runTest {
        val first = MealQueue(dir).add(plate, null, lunch, chicago)
        val second = MealQueue(dir).add(plate, null, lunch.plusHours(1), chicago)
        val server = FakeServer().apply { fail = { IOException("failed to connect") } }
        var tries = 0
        val offline: suspend (PendingMeal, ByteArray?) -> LoggedMeal = { m, j -> tries++; server.send(m, j) }

        val result = MealQueue(dir).send(offline, FakeServer()::correct, FakeServer()::takeBack)

        assertEquals(1, tries)  // unreachable once means unreachable for the rest: don't try each meal
        assertEquals(emptyList<LoggedMeal>(), result.logged)
        assertEquals(listOf(first, second), MealQueue(dir).pending())  // a new queue (app restarted) still has them

        server.fail = { null }
        MealQueue(dir).send(server::send, FakeServer()::correct, FakeServer()::takeBack)
        MealQueue(dir).send(server::send, FakeServer()::correct, FakeServer()::takeBack)
        assertEquals(listOf(first.id, second.id), server.sent.map { it.first.id })
    }

    @Test
    fun `a meal the server refuses for good is dropped so it can't hold up the rest`() = runTest {
        val queue = MealQueue(dir)
        val deleted = queue.add(plate, null, lunch, chicago)
        val fine = queue.add(plate, null, lunch.plusHours(1), chicago)
        val server = FakeServer().apply {
            fail = { if (it == deleted) ServerError(409, "this meal was deleted") else null }
        }

        val result = queue.send(server::send, FakeServer()::correct, FakeServer()::takeBack)

        assertEquals(listOf(fine.id), server.sent.map { it.first.id })
        assertEquals(listOf(deleted), result.dropped)
        assertEquals(emptyList<PendingMeal>(), queue.pending())
    }

    @Test
    fun `a meal the server couldn't estimate waits for the next try without holding up newer ones`() = runTest {
        val queue = MealQueue(dir)
        val stuck = queue.add(plate, null, lunch, chicago)
        val fine = queue.add(plate, null, lunch.plusHours(1), chicago)
        val server = FakeServer().apply {
            fail = { if (it == stuck) ServerError(502, "couldn't estimate the meal: the model found no food") else null }
        }

        val result = queue.send(server::send, FakeServer()::correct, FakeServer()::takeBack)

        assertEquals("couldn't estimate the meal: the model found no food", result.problem)
        assertEquals(listOf(fine.id), server.sent.map { it.first.id })
        assertEquals(listOf(stuck), queue.pending())
    }

    @Test
    fun `a server that is busy or timed out is tried again later, not taken as a refusal`() = runTest {
        val queue = MealQueue(dir)
        val meal = queue.add(plate, null, lunch, chicago)
        for (status in listOf(408, 429)) {
            val result = queue.send(FakeServer().apply { fail = { ServerError(status, "try later") } }::send, FakeServer()::correct, FakeServer()::takeBack)
            assertEquals(emptyList<PendingMeal>(), result.dropped)
            assertEquals(listOf(meal), queue.pending())
        }
    }

    @Test
    fun `when the phone is no longer paired the meals stay queued`() = runTest {
        val queue = MealQueue(dir)
        val meal = queue.add(plate, null, lunch, chicago)
        val server = FakeServer().apply { fail = { NotPairedException() } }

        assertThrows(NotPairedException::class.java) { kotlinx.coroutines.runBlocking { queue.send(server::send, FakeServer()::correct, FakeServer()::takeBack) } }
        assertEquals(listOf(meal), queue.pending())
    }

    @Test
    fun `the background job and the screen sending at the same moment send each meal once`() = runTest {
        MealQueue(dir).add(plate, null, lunch, chicago)
        val server = FakeServer()
        val gate = CompletableDeferred<Unit>()
        val slow: suspend (PendingMeal, ByteArray?) -> LoggedMeal = { m, j -> gate.await(); server.send(m, j) }

        val worker = async { MealQueue(dir).send(slow, FakeServer()::correct, FakeServer()::takeBack) }
        val screen = async { MealQueue(dir).send(slow, FakeServer()::correct, FakeServer()::takeBack) }
        yield()
        gate.complete(Unit)

        assertEquals(1, worker.await().logged.size + screen.await().logged.size)
        assertEquals(1, server.sent.size)
    }

    @Test
    fun `calories the owner gives while it waits are sent as they are, with the photo, and survive a restart`() = runTest {
        val meal = MealQueue(dir).add(plate, null, lunch, chicago)
        MealQueue(dir).giveCalories(meal, 640, like = "Jollof rice")
        val given = MealQueue(dir).pending().single()
        assertEquals(meal.copy(kcal = 640, caption = "Jollof rice"), given)
        val server = FakeServer().apply { estimate = 640 }
        MealQueue(dir).send(server::send, server::correct, server::takeBack)
        assertEquals(given, server.sent.single().first)
        assertArrayEquals(plate, server.sent.single().second)
        assertEquals(emptyList<Any>(), server.corrected)
        assertEquals(emptyList<PendingMeal>(), MealQueue(dir).pending())
    }

    @Test
    fun `calories given while the photo is on its way replace the estimate`() = runTest {
        val queue = MealQueue(dir)
        val meal = queue.add(plate, null, lunch, chicago)
        val server = FakeServer()
        val result = queue.send({ m, j -> server.send(m, j).also { queue.giveCalories(meal, 500) } }, server::correct, server::takeBack)
        assertEquals(listOf(meal.id to 500), server.corrected)
        assertEquals(500, result.logged.single().meal.totalKcal)
        assertEquals(emptyList<PendingMeal>(), queue.pending())
    }

    @Test
    fun `calories given after a try whose answer was lost replace the estimate it left`() = runTest {
        val queue = MealQueue(dir)
        val meal = queue.add(plate, null, lunch, chicago)
        val server = FakeServer()
        queue.send({ m, j -> server.send(m, j); throw IOException("connection lost") }, server::correct, server::takeBack)
        queue.giveCalories(meal, 500)
        // The server answers with what it has, and the first try to correct it fails.
        queue.send(server::send, { _, _ -> throw IOException("connection lost") }, server::takeBack)
        assertEquals(500, queue.pending().single().kcal)
        queue.send(server::send, server::correct, server::takeBack)
        assertEquals(listOf(meal.id to 500), server.corrected)
        assertEquals(emptyList<PendingMeal>(), queue.pending())
    }

    @Test
    fun `calories given just after it was sent still count`() = runTest {
        val queue = MealQueue(dir)
        val meal = queue.add(plate, null, lunch, chicago)
        val server = FakeServer()
        queue.send(server::send, server::correct, server::takeBack)
        queue.giveCalories(meal, 500)
        assertEquals(DayOfMeals.PHOTO, queue.pending().single().caption)
        queue.send(server::send, server::correct, server::takeBack)
        assertEquals(listOf(meal.id to 500), server.corrected)
        assertEquals(emptyList<PendingMeal>(), queue.pending())
    }

    @Test
    fun `a meal changed or discarded while the one before it is sent goes as it is then, or not at all`() = runTest {
        val queue = MealQueue(dir)
        val first = queue.add(plate, null, lunch, chicago)
        val given = queue.add(plate, null, lunch.plusHours(1), chicago)
        val gone = queue.add(plate, null, lunch.plusHours(2), chicago)
        val server = FakeServer().apply { estimate = 500 }
        queue.send({ m, j ->
            if (m == first) { queue.giveCalories(given, 500); queue.discard(gone.id) }
            server.send(m, j)
        }, server::correct, server::takeBack)
        assertEquals(listOf(first.id to null, given.id to 500), server.sent.map { it.first.id to it.first.kcal })
        assertEquals(emptyList<Any>(), server.corrected + server.takenBack + queue.pending())
    }

    @Test
    fun `a meal discarded while it is on its way is deleted on the server too`() = runTest {
        val queue = MealQueue(dir)
        val meal = queue.add(plate, null, lunch, chicago)
        val server = FakeServer()
        val result = queue.send({ m, j -> server.send(m, j).also { queue.discard(m.id) } }, server::correct, server::takeBack)
        assertEquals(listOf(meal.id), server.takenBack)
        assertEquals(emptyList<Any>(), result.logged + queue.pending())
    }

    @Test
    fun `a photo refused while its calories were being given is kept to go with those`() = runTest {
        val queue = MealQueue(dir)
        val meal = queue.add(plate, null, lunch, chicago)
        queue.send({ _, _ -> queue.giveCalories(meal, 500); throw ServerError(400, "photo is not a picture") }, FakeServer()::correct, FakeServer()::takeBack)
        assertEquals(500, queue.pending().single().kcal)
    }

    @Test
    fun `the calories of a meal logged again are the server's to copy`() = runTest {
        val queue = MealQueue(dir)
        val again = queue.add(null, "Oats", lunch, chicago, sameAs = "earlier", kcal = 320)
        assertEquals(null, again.givenKcal)
        val server = FakeServer()
        queue.send(server::send, server::correct, server::takeBack)
        assertEquals(emptyList<Any>(), server.corrected)
    }

    @Test
    fun `a meal that adds up to more than the server takes goes as the most it does, and isn't lost`() = runTest {
        val queue = MealQueue(dir)
        queue.giveCalories(queue.add(plate, null, lunch, chicago), 12_000, like = "Party platter")
        assertEquals(10_000, queue.pending().single().kcal)
        // Logged again as typed calories, as when the meal it repeats was deleted since.
        StubServer { """{"meal": {"id": "m", "time": "$lunch", "caption": null, "items": [], "total_kcal": 10000}, "budget": {"eaten": 0, "target": null, "remaining": null}}""" }.use { server ->
            CoachApi(server.url, "t").logMeal(PendingMeal("m", lunch, chicago.id, "Party platter", kcal = 12_000), null)
            assertEquals(10_000, JSONObject(server.asked.single().second).getInt("total_kcal"))
        }
    }

    @Test
    fun `typed calories reach the server as its own test takes them`() = runTest {
        val cases = JSONArray(File("../../server/tests/fixtures/typed_calories.json").readText())
        for (i in 0 until cases.length()) {
            val case = cases.getJSONObject(i)
            fun text(name: String) = if (case.isNull(name)) null else case.getString(name)
            val queue = MealQueue(File(dir, "$i"))
            val meal = queue.add(plate, text("caption"), lunch, chicago)
            queue.giveCalories(meal, case.getInt("kcal"), text("like"))
            StubServer { """{"meal": {"id": "${meal.id}", "time": "$lunch", "caption": null, "items": [], "total_kcal": ${case.getInt("kcal")}},
                "budget": {"eaten": 0, "target": null, "remaining": null}}""" }.use { server ->
                val api = CoachApi(server.url, "t")
                val result = queue.send(api::logMeal, { id, kcal -> api.editMeal(id, totalKcal = kcal) }, { api.deleteMeal(it) })
                assertEquals(null, result.problem)
                val (request, body) = server.asked.single()
                assertEquals("POST /meals", request)
                assertEquals(case.getString("what"), plain(case.getJSONObject("sent").put("id", meal.id)), plain(JSONObject(body)))
            }
            assertEquals(emptyList<PendingMeal>(), queue.pending())
        }
    }
}
