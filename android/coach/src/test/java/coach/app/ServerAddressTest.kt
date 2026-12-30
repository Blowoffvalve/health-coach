package coach.app

import java.io.IOException
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class ServerAddressTest {
    @Test
    fun `an address works with or without https in front`() {
        for (typed in listOf("coach.example", " https://coach.example/ ", "https://coach.example"))
            assertEquals(typed, "https://coach.example", serverAddress(typed))
        assertEquals("https://coach.example:8443", serverAddress("coach.example:8443"))
    }

    @Test
    fun `plain http is only for a server on the laptop`() {
        assertEquals("http://localhost:8765", serverAddress("http://localhost:8765"))
        assertEquals("the server's address has to start with https://",
            assertThrows(IOException::class.java) { serverAddress("http://coach.example") }.message)
    }

    @Test
    fun `the page with the app says which server it is`() {
        assertEquals("https://coach.example", linkedServer("coach://pair?server=https%3A%2F%2Fcoach.example"))
        for (other in listOf(null, "coach://pair", "coach://pair?server=", "coach://pair?server=http%3A%2F%2Fcoach.example", "coach://pair?server=%",
            "coach://move?server=https%3A%2F%2Fcoach.example&code=x", "https://pair?server=https%3A%2F%2Fcoach.example", "not a url"))
            assertEquals(other, null, linkedServer(other))
    }

    @Test
    fun `anything else is refused`() {
        for (typed in listOf("", "https://", "file:///x", "two words", "ftp://coach.example"))
            assertThrows(typed, IOException::class.java) { serverAddress(typed) }
    }
}
