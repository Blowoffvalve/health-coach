package coach.app

import java.time.Instant
import org.junit.Assert.assertEquals
import org.junit.Test

class UnlockThrottleTest {
    private val t0 = Instant.parse("2026-12-08T13:10:00Z")

    @Test
    fun `the first unlock is reported, then at most one every 5 minutes`() {
        val throttle = UnlockThrottle()
        val reported = listOf(0L, 60, 299, 300, 310, 900).filter { throttle.report(t0.plusSeconds(it)) }
        assertEquals(listOf(0L, 300, 900), reported)
    }

    @Test
    fun `an unlock that couldn't be sent doesn't hold back the next`() {
        val throttle = UnlockThrottle()
        assertEquals(true, throttle.report(t0))
        throttle.failed()
        assertEquals(true, throttle.report(t0.plusSeconds(30)))
    }
}
