package coach.app

import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlinx.coroutines.test.runTest
import org.json.JSONObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SayReadingTest {
    private val done = mutableListOf<String>()
    private val reading = SpokenReading(135, 82, "2027-01-14T14:40:00.000Z", "I heard 135 over 82. Is that right?")

    private suspend fun listen(allowed: Boolean = true, microphone: Boolean = true, recording: ByteArray? = byteArrayOf(1), heard: SpokenReading? = reading) =
        Listened.once({ allowed }, { done += "microphone"; microphone }, { done += "record"; recording }, { done += "send"; heard })

    @Test
    fun `after a no to voice nothing is recorded or sent`() = runTest {
        assertEquals(Listened.NotAllowed, listen(allowed = false))
        assertEquals(emptyList<String>(), done)
    }

    @Test
    fun `without the microphone nothing is recorded or sent`() = runTest {
        assertEquals(Listened.NoMicrophone, listen(microphone = false))
        assertEquals(listOf("microphone"), done)
    }

    @Test
    fun `what was heard is there to check, and what wasn't clear is no reading`() = runTest {
        assertEquals(Listened.Heard(reading), listen())
        assertEquals(Listened.Unclear, listen(heard = null))
        done.clear()
        assertEquals(Listened.Unclear, listen(recording = null))
        assertFalse("send" in done)
    }

    @Test
    fun `the server's answer is read, and sent back once the owner says yes`() {
        val answer = JSONObject("""{"heard": {"systolic": 135, "diastolic": 82, "at": "2027-01-14T14:40:00.000Z"}, "say": "I heard 135 over 82. Is that right?"}""")
        assertEquals(reading, SpokenReading.parse(answer))
        assertEquals(null, SpokenReading.parse(answer.put("say", JSONObject.NULL))!!.say)
        assertEquals(null, SpokenReading.parse(JSONObject("""{"heard": null, "say": null}""")))
        val sent = reading.toJson()
        assertEquals(mapOf("systolic" to 135, "diastolic" to 82, "at" to "2027-01-14T14:40:00.000Z"), sent.keys().asSequence().associateWith(sent::get))
    }

    @Test
    fun `a recording is a WAV file`() {
        val wav = Microphone.wav(byteArrayOf(1, 2, 3, 4))
        val header = ByteBuffer.wrap(wav).order(ByteOrder.LITTLE_ENDIAN)
        assertEquals("RIFF", wav.decodeToString(0, 4))
        assertEquals("WAVEfmt ", wav.decodeToString(8, 16))
        assertEquals(listOf(40, 16_000, 32_000, 4), listOf(4, 24, 28, 40).map(header::getInt))
        assertArrayEquals(byteArrayOf(1, 2, 3, 4), wav.copyOfRange(44, wav.size))
    }

    @Test
    fun `the page to say a reading opens the app's own screen, on the paired server only`() {
        val server = "https://coach.example"
        assertTrue(FeaturePages.isSayReading(server, "$server/people/2/blood-pressure/readings/say"))
        for (other in listOf("$server/people/2/blood-pressure/readings/add", "$server/people/2/blood-pressure/readings", "https://evil.example/people/2/blood-pressure/readings/say"))
            assertFalse(other, FeaturePages.isSayReading(server, other))
        assertTrue(FeaturePages.isMine(FeaturePages.SAY_READING))
    }
}
