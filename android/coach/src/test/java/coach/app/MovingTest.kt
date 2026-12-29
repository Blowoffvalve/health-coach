package coach.app

import java.time.Instant
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class MovingTest {
    @Test
    fun `the page's link says which server and code`() {
        assertEquals(MoveLink("http://my-server:8765", "a-b_c"), MoveLink.parse("coach://move?server=http%3A%2F%2Fmy-server%3A8765&code=a-b_c"))
        for (other in listOf(null, "coach://share?text=x", "coach://move", "coach://move?code=x", "coach://move?server=http%3A%2F%2Fmy-server",
            "coach://move?server=file%3A%2F%2F%2Fx&code=x", "coach://move?server=my-server&code=x", "https://move?server=http%3A%2F%2Fa&code=x", "not a url"))
            assertEquals(other, null, MoveLink.parse(other))
    }

    @Test
    fun `the old phone's square leads to the server's page`() {
        assertEquals("https://coach.example/move/a-b_c", MoveLink("https://coach.example/", "a-b_c").page)
    }

    @Test
    fun `only another server than the app's own is asked about`() {
        assertTrue(MoveLink("https://coach.example", "x").isFrom("https://coach.example/"))
        for (own in listOf("", "https://other.example", "http://coach.example")) assertEquals(own, false, MoveLink("https://coach.example", "x").isFrom(own))
    }

    @Test
    fun `a move the server knows of has numbers once the code is scanned`() {
        assertEquals(MoveState(null, null), MoveState.parse(JSONObject("""{"numbers": null, "expires": null}""")))
        assertEquals(MoveState(null, Instant.parse("2026-12-27T10:00:00Z")),
            MoveState.parse(JSONObject("""{"numbers": null, "expires": "2026-12-27T10:00:00.000Z"}""")))
        assertEquals(listOf(82, 47, 15), MoveState.parse(JSONObject("""{"numbers": [82, 47, 15], "expires": "2026-12-27T10:00:00.000Z"}""")).numbers)
    }

    @Test
    fun `each move makes a token of its own, as the server expects them`() {
        val link = MoveLink("https://coach.example", "x")
        val token = PendingMove(link).token
        assertTrue(token, Regex("[A-Za-z0-9_-]{43}").matches(token))
        assertTrue(token != PendingMove(link).token)
    }

    @Test
    fun `the square is a QR code`() {
        val square = qrSquare("https://coach.example/move/" + "x".repeat(43))
        assertTrue(square.size >= 21 && square.all { it.size == square.size })
        // The three corners' finder patterns.
        val finder = listOf("1111111", "1000001", "1011101", "1011101", "1011101", "1000001", "1111111")
        fun corner(row: Int, column: Int) = (0..6).map { r -> (0..6).joinToString("") { c -> if (square[row + r][column + c]) "1" else "0" } }
        val far = square.size - 7
        for ((row, column) in listOf(0 to 0, 0 to far, far to 0)) assertEquals(finder, corner(row, column))
    }
}
