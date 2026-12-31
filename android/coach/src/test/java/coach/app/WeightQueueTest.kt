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

    /** The queue as a fresh start of the app opens it, on a phone paired for [circle]. */
    private fun queue(circle: String? = "rose") = WeightQueue(dir, circle)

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
        val typed = queue().add(88.4, morning)
        val server = FakeServer { IOException("failed to connect") }

        assertEquals("failed to connect", queue().send(server::send).problem)
        assertEquals(listOf(typed), queue().pending())
        assertTrue(queue().has(typed.id))

        server.fail = { null }
        queue().send(server::send)
        queue().send(server::send)
        assertEquals(listOf(PendingWeight(typed.id, morning, 88.4)), server.sent)
        assertFalse(queue().has(typed.id))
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
        val queue = queue()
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
        val queue = queue()
        val typed = queue.add(88.4, morning)
        assertEquals(NotAgreedException().message, queue.send(FakeServer { NotAgreedException() }::send).problem)
        assertThrows(NotPairedException::class.java) { runBlocking { queue.send(FakeServer { NotPairedException() }::send) } }
        assertEquals(listOf(typed), queue.pending())
    }

    @Test
    fun `one refused for good isn't sent again, and is kept until the user knows`() = runTest {
        val refused = queue().add(88.4, morning)
        val result = queue().send(FakeServer { ServerError(400, "can't be in the future") }::send)

        assertEquals(listOf(refused), result.dropped)
        assertNull(result.problem)
        assertEquals(emptyList<PendingWeight>(), queue().pending())
        assertEquals(listOf(refused), queue().refused())
        queue().told(refused.id)
        assertEquals(emptyList<PendingWeight>(), queue().refused())
    }

    @Test
    fun `the screen learns of a refusal the background job got, also once a notification has told it`() = runTest {
        for (canNotify in listOf(false, true)) {
            val typed = queue().add(88.4, morning)
            queue().send(FakeServer { ServerError(400, "can't be in the future") }::send)  // the background job
            if (canNotify) queue().notified(typed.id)

            // The screen is made again and tries to send: nothing is left to, so its own try refuses nothing.
            assertEquals(emptyList<PendingWeight>(), queue().send(FakeServer()::send).dropped)
            assertFalse(queue().has(typed.id))
            assertTrue(queue().wasRefused(typed.id))
            // Home and the next notification say it only if no notification has.
            assertEquals(if (canNotify) emptyList() else listOf(typed), queue().refused())

            queue().told(typed.id)
            assertFalse(queue().wasRefused(typed.id))
            assertEquals(0, dir.listFiles().orEmpty().size)
        }
    }

    @Test
    fun `a weight the server has wasn't refused`() = runTest {
        val typed = queue().add(88.4, morning)
        assertFalse(queue().wasRefused(typed.id))
        queue().send(FakeServer()::send)
        assertFalse(queue().wasRefused(typed.id))
    }

    @Test
    fun `a refusal told in a notification is forgotten with the next weight`() = runTest {
        val typed = queue().add(88.4, morning)
        queue().send(FakeServer { ServerError(400, "no") }::send)
        queue().notified(typed.id)
        queue().add(88.0, morning)
        assertEquals(1, dir.listFiles().orEmpty().size)
    }

    @Test
    fun `a waiting weight never goes to another owner's circle`() = runTest {
        val refused = queue("rose").add(89.0, morning.minusDays(1))
        queue("rose").send(FakeServer { ServerError(400, "no") }::send)
        queue("rose").add(88.4, morning)
        val server = FakeServer()
        // Paired again, before the server has said for whom, and then for someone else.
        for (circle in listOf(null, "john")) {
            assertEquals(emptyList<PendingWeight>(), queue(circle).pending())
            assertEquals(emptyList<PendingWeight>(), queue(circle).refused())
            queue(circle).send(server::send)
        }
        assertEquals(emptyList<PendingWeight>(), server.sent)

        val his = queue("john").add(70.0, morning)
        queue("john").dropOthers()
        assertEquals(listOf(his), queue("john").pending())
        assertEquals(emptyList<PendingWeight>(), queue("rose").pending())
        assertFalse(queue("rose").wasRefused(refused.id))
    }

    @Test
    fun `it survives pairing the phone again for the same owner`() = runTest {
        val typed = queue("rose").add(88.4, morning)
        queue(null).dropUnnamed()  // pairing
        queue("rose").dropOthers()  // the server says whose phone it is
        val server = FakeServer()
        queue("rose").send(server::send)
        assertEquals(listOf(typed), server.sent)
    }

    @Test
    fun `one typed before the server said whose phone it is goes with this pairing only`() {
        val typed = queue(null).add(88.4, morning)
        queue("rose").dropOthers()
        assertEquals(listOf(typed), queue("rose").pending())
        queue(null).dropUnnamed()
        assertEquals(emptyList<PendingWeight>(), queue("rose").pending())
    }

    @Test
    fun `turning off coach drops everything`() = runTest {
        val queue = queue()
        queue.add(88.4, morning)
        queue.send(FakeServer { ServerError(400, "no") }::send)
        queue.add(88.0, morning)
        queue.clear()
        assertEquals(0, dir.listFiles().orEmpty().size)
    }

    @Test
    fun `the background job and the screen sending at the same moment send it once`() = runTest {
        queue().add(88.4, morning)
        val server = FakeServer()
        val gate = CompletableDeferred<Unit>()
        val slow: suspend (PendingWeight) -> LoggedWeight = { gate.await(); server.send(it) }

        val worker = async { queue().send(slow) }
        val screen = async { queue().send(slow) }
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
