package coach.app

import java.time.Instant
import org.junit.Assert.assertEquals
import org.junit.Test

class OutageWatchTest {
    private val t0 = Instant.parse("2026-12-22T20:00:00Z")
    private fun at(minutes: Long) = t0.plusSeconds(minutes * 60)

    @Test
    fun `the notice shows once the server has been unreachable for 30 minutes, and only once`() {
        val watch = OutageWatch()
        val shown = listOf(0L, 5, 15, 29, 30, 35, 60).filter { watch.failed(at(it), online = true) }
        assertEquals(listOf(30L), shown)
    }

    @Test
    fun `a good connection ends the outage and takes the notice down`() {
        val watch = OutageWatch()
        watch.failed(at(0), online = true)
        assertEquals(true, watch.failed(at(30), online = true))
        assertEquals(true, watch.connected())
        assertEquals(false, watch.connected())
        // A new outage starts its own 30 minutes.
        assertEquals(false, watch.failed(at(40), online = true))
        assertEquals(false, watch.failed(at(69), online = true))
        assertEquals(true, watch.failed(at(70), online = true))
    }

    @Test
    fun `a brief drop says nothing`() {
        val watch = OutageWatch()
        watch.failed(at(0), online = true)
        assertEquals(false, watch.connected())
        assertEquals(false, watch.failed(at(31), online = true))
    }

    @Test
    fun `time with no network at all doesn't count`() {
        val watch = OutageWatch()
        watch.failed(at(0), online = true)
        assertEquals(false, watch.failed(at(20), online = false))
        assertEquals(false, watch.failed(at(45), online = true))
        assertEquals(true, watch.failed(at(75), online = true))
    }

    @Test
    fun `a notice already up stays up when the network goes`() {
        val watch = OutageWatch()
        watch.failed(at(0), online = true)
        watch.failed(at(30), online = true)
        watch.failed(at(40), online = false)
        assertEquals(true, watch.noticeUp)
    }

    @Test
    fun `Tailscale addresses are recognised, others aren't`() {
        assertEquals(true, OutageWatch.onTailnet("http://box.tail1234.ts.net:8000"))
        assertEquals(true, OutageWatch.onTailnet("http://100.101.102.103:8000/"))
        assertEquals(false, OutageWatch.onTailnet("http://100.200.1.1:8000"))
        assertEquals(false, OutageWatch.onTailnet("https://coach.example.com"))
        assertEquals(false, OutageWatch.onTailnet("http://192.168.1.10:8000"))
        assertEquals(false, OutageWatch.onTailnet("not a url"))
    }
}
