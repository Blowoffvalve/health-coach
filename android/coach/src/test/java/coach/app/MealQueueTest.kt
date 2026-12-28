package coach.app

import java.io.IOException
import java.nio.file.Files
import java.time.OffsetDateTime
import java.time.ZoneId
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.async
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.yield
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

    /** Stands in for the server: records what it was sent, and answers or fails as told. */
    private inner class FakeServer {
        val sent = mutableListOf<Pair<PendingMeal, ByteArray?>>()
        var fail: ((PendingMeal) -> Exception?) = { null }

        suspend fun send(meal: PendingMeal, jpeg: ByteArray?): LoggedMeal {
            fail(meal)?.let { throw it }
            sent += meal to jpeg
            return LoggedMeal(Meal(meal.id, meal.time, meal.caption, listOf(MealItem("egusi", 650)), 650), Budget(650, 1726, 1076))
        }
    }

    @Test
    fun `a queued meal is sent once, with its photo and the time it was eaten, then leaves the queue`() = runTest {
        val queue = MealQueue(dir)
        val meal = queue.add(plate, "egusi and semo", lunch, chicago)
        val server = FakeServer()

        val result = queue.send(server::send)

        assertEquals(listOf(meal), server.sent.map { it.first })
        assertArrayEquals(plate, server.sent.single().second)
        assertEquals(PendingMeal(meal.id, lunch, "America/Chicago", "egusi and semo"), meal)
        assertEquals(listOf(meal.id), result.logged.map { it.meal.id })
        assertEquals(emptyList<PendingMeal>(), queue.pending())
        queue.send(server::send)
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
        assertEquals(PendingMeal(described.id, lunch, "America/Chicago", "2 wraps of eba with egusi"), described)
        assertEquals("earlier-meal", again.sameAs)
        MealQueue(dir).send(server::send)

        assertEquals(listOf(described to null, again to null), server.sent)
        assertEquals(emptyList<PendingMeal>(), MealQueue(dir).pending())
    }

    @Test
    fun `a meal with its calories typed keeps them while it waits`() = runTest {
        val typed = MealQueue(dir).add(null, "jollof rice", lunch, chicago, kcal = 700)
        val server = FakeServer()

        MealQueue(dir).send(server::send)

        assertEquals(listOf(typed to 700), server.sent.map { it.first to it.first.kcal })
    }

    @Test
    fun `a photo taken before AI was switched off isn't thrown away, nor is anything before the owner agrees`() = runTest {
        val queue = MealQueue(dir)
        val meal = queue.add(plate, null, lunch, chicago)
        for (refusal in listOf(ServerError(403, "AI is off"), NotAgreedException())) {
            val result = queue.send(FakeServer().apply { fail = { refusal } }::send)
            assertEquals(refusal.message, result.problem)
            assertEquals(listOf(meal), queue.pending())
        }
    }

    @Test
    fun `a photo the user marked is still known as marked after waiting offline`() = runTest {
        val marked = MealQueue(dir).add(plate, null, lunch, chicago, marked = true)
        val plain = MealQueue(dir).add(plate, null, lunch.plusHours(1), chicago)
        val server = FakeServer()

        MealQueue(dir).send(server::send)

        assertEquals(listOf(marked to true, plain to false), server.sent.map { it.first to it.first.marked })
    }

    @Test
    fun `while the server can't be reached meals wait, across a restart, and are sent once when it's back`() = runTest {
        val first = MealQueue(dir).add(plate, null, lunch, chicago)
        val second = MealQueue(dir).add(plate, null, lunch.plusHours(1), chicago)
        val server = FakeServer().apply { fail = { IOException("failed to connect") } }
        var tries = 0
        val offline: suspend (PendingMeal, ByteArray?) -> LoggedMeal = { m, j -> tries++; server.send(m, j) }

        val result = MealQueue(dir).send(offline)

        assertEquals(1, tries)  // unreachable once means unreachable for the rest: don't try each meal
        assertEquals(emptyList<LoggedMeal>(), result.logged)
        assertEquals(listOf(first, second), MealQueue(dir).pending())  // a new queue (app restarted) still has them

        server.fail = { null }
        MealQueue(dir).send(server::send)
        MealQueue(dir).send(server::send)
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

        val result = queue.send(server::send)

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

        val result = queue.send(server::send)

        assertEquals("couldn't estimate the meal: the model found no food", result.problem)
        assertEquals(listOf(fine.id), server.sent.map { it.first.id })
        assertEquals(listOf(stuck), queue.pending())
    }

    @Test
    fun `a server that is busy or timed out is tried again later, not taken as a refusal`() = runTest {
        val queue = MealQueue(dir)
        val meal = queue.add(plate, null, lunch, chicago)
        for (status in listOf(408, 429)) {
            val result = queue.send(FakeServer().apply { fail = { ServerError(status, "try later") } }::send)
            assertEquals(emptyList<PendingMeal>(), result.dropped)
            assertEquals(listOf(meal), queue.pending())
        }
    }

    @Test
    fun `when the phone is no longer paired the meals stay queued`() = runTest {
        val queue = MealQueue(dir)
        val meal = queue.add(plate, null, lunch, chicago)
        val server = FakeServer().apply { fail = { NotPairedException() } }

        assertThrows(NotPairedException::class.java) { kotlinx.coroutines.runBlocking { queue.send(server::send) } }
        assertEquals(listOf(meal), queue.pending())
    }

    @Test
    fun `the background job and the screen sending at the same moment send each meal once`() = runTest {
        MealQueue(dir).add(plate, null, lunch, chicago)
        val server = FakeServer()
        val gate = CompletableDeferred<Unit>()
        val slow: suspend (PendingMeal, ByteArray?) -> LoggedMeal = { m, j -> gate.await(); server.send(m, j) }

        val worker = async { MealQueue(dir).send(slow) }
        val screen = async { MealQueue(dir).send(slow) }
        yield()
        gate.complete(Unit)

        assertEquals(1, worker.await().logged.size + screen.await().logged.size)
        assertEquals(1, server.sent.size)
    }
}
