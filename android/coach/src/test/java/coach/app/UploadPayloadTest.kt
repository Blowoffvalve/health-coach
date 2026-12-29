package coach.app

import java.io.File
import java.time.Instant
import org.junit.Assert.assertEquals
import org.junit.Test

/** The server's tests ingest the same fixture file, so the app and server can't drift apart on field names. */
class UploadPayloadTest {
    private val fitbit = "com.google.android.apps.fitness"
    private val chicago = -21600
    private fun t(s: String) = Instant.parse(s)

    private fun interval(id: String, type: SampleType, start: String, end: String, vararg fields: Pair<String, Any>, source: String = fitbit, device: String = "band", offset: Int? = chicago) =
        HealthSample(id, type, source, device, t(start), t(end), offset, offset, linkedMapOf(*fields))

    private fun instant(id: String, type: SampleType, at: String, vararg fields: Pair<String, Any>, source: String = fitbit, device: String = "band") =
        HealthSample(id, type, source, device, t(at), null, chicago, null, linkedMapOf(*fields))

    @Test
    fun `a batch of every type encodes to the JSON the server ingests`() {
        val batch = SampleBatch(
            samples = listOf(
                interval("hc-1", SampleType.STEPS, "2026-12-08T14:00:00Z", "2026-12-08T14:15:00Z", "count" to 1200L),
                interval("hc-2", SampleType.STEPS, "2026-12-08T15:00:00.250Z", "2026-12-08T15:01:00Z", "count" to 30L,
                    source = "com.android.healthconnect.phone", device = "phone", offset = null),
                interval("hc-3", SampleType.HEART_RATE, "2026-12-08T14:00:00Z", "2026-12-08T14:05:00Z", "series" to listOf(
                    linkedMapOf("time" to t("2026-12-08T14:00:00Z"), "bpm" to 72L),
                    linkedMapOf("time" to t("2026-12-08T14:05:00Z"), "bpm" to 80L),
                )),
                instant("hc-4", SampleType.RESTING_HEART_RATE, "2026-12-08T06:00:00Z", "bpm" to 61L),
                instant("hc-5", SampleType.HRV, "2026-12-08T10:00:00Z", "rmssd_ms" to 32.5),
                interval("hc-6", SampleType.SLEEP, "2026-12-08T05:00:00Z", "2026-12-08T12:30:00Z", "stages" to listOf(
                    linkedMapOf("start" to t("2026-12-08T05:00:00Z"), "end" to t("2026-12-08T05:20:00Z"), "stage" to "light"),
                    linkedMapOf("start" to t("2026-12-08T05:20:00Z"), "end" to t("2026-12-08T06:00:00Z"), "stage" to "deep"),
                )),
                interval("hc-7", SampleType.EXERCISE, "2026-12-08T16:00:00Z", "2026-12-08T16:30:00Z", "exercise_type" to 79),
                interval("hc-8", SampleType.CALORIES_BURNED, "2026-12-08T14:00:00Z", "2026-12-08T15:00:00Z", "kcal" to 95.5),
                instant("hc-9", SampleType.BLOOD_GLUCOSE, "2026-12-08T13:55:00Z", "mg_dl" to 200.0, source = "com.abbott.lingo.wellness", device = "unknown"),
                instant("hc-10", SampleType.BLOOD_PRESSURE, "2026-12-08T13:10:00Z", "systolic" to 138.0, "diastolic" to 84.0,
                    source = "com.sec.android.app.shealth", device = "watch"),
                instant("hc-11", SampleType.WEIGHT, "2026-12-08T13:05:00Z", "kg" to 80.4, source = "com.withings.wiscale2", device = "scale"),
                instant("hc-12", SampleType.SPO2, "2026-12-08T09:00:00Z", "percent" to 96.0, source = "com.sec.android.app.shealth", device = "watch"),
            ),
            deleted = listOf("hc-0"),
            follows = setOf(SampleType.HRV, SampleType.SLEEP),
        )

        val expected = File("../../server/tests/fixtures/upload.json").readText()
        assertEquals(expected, batch.toJson(zone = "America/Chicago"))
    }

    @Test
    fun `text is escaped`() {
        val batch = SampleBatch(emptyList(), deleted = listOf("a\"b\\c\n"))
        assertEquals("""{"zone":"UTC","samples":[],"deleted":["a\"b\\c\n"],"follows":[]}""", batch.toJson(zone = "UTC"))
    }
}
