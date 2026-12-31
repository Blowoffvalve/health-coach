package coach.app

import java.io.IOException
import java.nio.file.Files
import java.time.OffsetDateTime
import java.time.ZoneId
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.async
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.yield
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** Weights typed in offline wait on disk and reach the server once, with the time they were measured. */
class WeightQueueTest {
    private val dir = Files.createTempDirectory("weight-queue").toFile()
    private val morning = OffsetDateTime.parse("2026-12-08T07:10:00-06:00")

    /** Stands in for the server: records what it was sent, and answers or fails as told. */
    private class FakeServer(var fail: (PendingWeight) -> Exception? = { null }) {
        val sent = mutableListOf<PendingWeight>()

        fun send(weight: PendingWeight): LoggedWeight {
            fail(weight)?.let { throw it }
            sent += weight
            return LoggedWeight(Weight(weight.id, weight.kg, weight.time), Budget(0, 1726, 1726))
        }
    }

    @Test
    fun `a weight typed offline survives a restart and is sent once, with its id and the time it was measured`() = runTest {
        val typed = WeightQueue(dir).add(88.4, morning)
        val server = FakeServer { IOException("failed to connect") }

        assertEquals("failed to connect", WeightQueue(dir).send(server::send).problem)
        assertEquals(listOf(typed), WeightQueue(dir).pending())
        assertTrue(WeightQueue(dir).has(typed.id))

        server.fail = { null }
        WeightQueue(dir).send(server::send)
        WeightQueue(dir).send(server::send)
        assertEquals(listOf(PendingWeight(typed.id, morning, 88.4)), server.sent)
        assertFalse(WeightQueue(dir).has(typed.id))
    }

    @Test
    fun `the server is told when it was measured, and the zone the phone is in now`() {
        val body = PendingWeight("w", morning, 88.4).toJson(ZoneId.of("Africa/Lagos"))
        assertEquals("w", body.getString("id"))
        assertEquals(88.4, body.getDouble("weight_kg"), 0.0)
        assertEquals(morning, OffsetDateTime.parse(body.getString("time")))
        assertEquals("Africa/Lagos", body.getString("zone"))
    }

    @Test
    fun `a busy or failing server keeps the weight without holding up the next`() = runTest {
        val queue = WeightQueue(dir)
        val stuck = queue.add(88.4, morning)
        for (status in listOf(403, 408, 429, 500, 503)) {
            val next = queue.add(88.0, morning.plusDays(1))
            val server = FakeServer { if (it == stuck) ServerError(status, "try later") else null }
            val result = queue.send(server::send)
            assertEquals("try later", result.problem)
            assertEquals(listOf(next), server.sent)
            assertEquals(listOf(stuck), queue.pending())
        }
    }

    @Test
    fun `it waits while the owner hasn't agreed, or the phone isn't paired`() = runTest {
        val queue = WeightQueue(dir)
        val typed = queue.add(88.4, morning)
        assertEquals(NotAgreedException().message, queue.send(FakeServer { NotAgreedException() }::send).problem)
        assertThrows(NotPairedException::class.java) { runBlocking { queue.send(FakeServer { NotPairedException() }::send) } }
        assertEquals(listOf(typed), queue.pending())
    }

    @Test
    fun `one refused for good isn't sent again, and is kept until the user knows`() = runTest {
        val refused = WeightQueue(dir).add(88.4, morning)
        val result = WeightQueue(dir).send(FakeServer { ServerError(400, "can't be in the future") }::send)

        assertEquals(listOf(refused), result.dropped)
        assertNull(result.problem)
        assertEquals(emptyList<PendingWeight>(), WeightQueue(dir).pending())
        assertEquals(listOf(refused), WeightQueue(dir).refused())
        WeightQueue(dir).told(refused.id)
        assertEquals(emptyList<PendingWeight>(), WeightQueue(dir).refused())
    }

    @Test
    fun `turning off coach drops everything`() = runTest {
        val queue = WeightQueue(dir)
        queue.add(88.4, morning)
        queue.send(FakeServer { ServerError(400, "no") }::send)
        queue.add(88.0, morning)
        queue.clear()
        assertEquals(0, dir.listFiles().orEmpty().size)
    }

    @Test
    fun `the background job and the screen sending at the same moment send it once`() = runTest {
        WeightQueue(dir).add(88.4, morning)
        val server = FakeServer()
        val gate = CompletableDeferred<Unit>()
        val slow: suspend (PendingWeight) -> LoggedWeight = { gate.await(); server.send(it) }

        val worker = async { WeightQueue(dir).send(slow) }
        val screen = async { WeightQueue(dir).send(slow) }
        yield()
        gate.complete(Unit)

        assertEquals(1, worker.await().logged.size + screen.await().logged.size)
        assertEquals(1, server.sent.size)
    }

    @Test
    fun `the last weight is the newest measured, waiting or not`() {
        val server = Weight("s", 90.0, morning, "com.withings.wiscale2")
        // An hour later by the clock, though its local time reads earlier.
        val later = PendingWeight("p", OffsetDateTime.parse("2026-12-08T06:10:00-08:00"), 88.4)
        val earlier = PendingWeight("e", morning.minusDays(1), 89.0)

        assertNull(WeightQueue.last(null, emptyList()))
        assertEquals(server, WeightQueue.last(server, emptyList()))
        assertEquals(server, WeightQueue.last(server, listOf(earlier)))
        assertEquals(Weight("p", 88.4, later.time), WeightQueue.last(server, listOf(earlier, later)))
        assertEquals("p", WeightQueue.last(null, listOf(later))!!.id)
    }

    @Test
    fun `a weight kept for offline reads back as it was`() {
        for (weight in listOf(Weight("s", 90.0, morning, "com.withings.wiscale2"), Weight("t", 88.4, morning))) {
            assertEquals(weight, Weight.of(org.json.JSONObject(weight.toJson().toString())))
        }
    }
}
