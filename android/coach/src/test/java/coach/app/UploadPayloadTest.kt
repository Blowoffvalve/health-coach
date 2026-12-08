package coach.app

import java.io.File
import java.time.Instant
import org.junit.Assert.assertEquals
import org.junit.Test

/** The server's tests ingest the same fixture file, so the app and server can't drift apart on field names. */
class UploadPayloadTest {
    @Test
    fun `a batch encodes to the JSON the server ingests`() {
        val batch = SampleBatch(
            samples = listOf(
                StepSample("hc-1", "com.google.android.apps.fitness", Instant.parse("2026-12-08T14:00:00Z"),
                    Instant.parse("2026-12-08T14:15:00Z"), -21600, -21600, 1200),
                StepSample("hc-2", "com.android.healthconnect.phone", Instant.parse("2026-12-08T15:00:00.250Z"),
                    Instant.parse("2026-12-08T15:01:00Z"), null, null, 30),
            ),
            deleted = listOf("hc-0"),
        )

        val expected = File("../../server/tests/fixtures/steps_upload.json").readText()
        assertEquals(expected, batch.toJson(zone = "America/Chicago"))
    }

    @Test
    fun `text is escaped`() {
        val batch = SampleBatch(emptyList(), deleted = listOf("a\"b\\c\n"))
        assertEquals("""{"zone":"UTC","samples":[],"deleted":["a\"b\\c\n"]}""", batch.toJson(zone = "UTC"))
    }
}
