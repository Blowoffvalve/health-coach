package coach.spike

import java.time.Duration
import java.time.Instant
import org.junit.Assert.assertEquals
import org.junit.Test

class FreshnessReportTest {
    private val now = Instant.parse("2026-12-08T18:00:00Z")
    private val lingo = "com.abbott.lingo.wellness"
    private val fitbit = "com.fitbit.FitbitMobile"

    @Test
    fun `a glucose reading shows its source, time and age`() {
        val reading = Sample(DataType.BLOOD_GLUCOSE, lingo,
            start = Instant.parse("2026-12-08T15:00:00Z"), end = null,
            writtenAt = Instant.parse("2026-12-08T17:55:00Z"))

        val row = freshnessReport(listOf(reading), now).single { it.type == DataType.BLOOD_GLUCOSE }

        assertEquals("Lingo", row.source)
        assertEquals(Instant.parse("2026-12-08T15:00:00Z"), row.newest)
        assertEquals(Duration.ofHours(3), row.age)
    }

    @Test
    fun `keeps only the newest reading per source, and sources apart`() {
        fun glucose(pkg: String, at: String) =
            Sample(DataType.BLOOD_GLUCOSE, pkg, Instant.parse(at), null, Instant.parse(at))
        val samples = listOf(
            glucose(lingo, "2026-12-08T14:00:00Z"),
            glucose(lingo, "2026-12-08T15:00:00Z"),
            glucose("com.example.other", "2026-12-08T16:00:00Z"),
            glucose(lingo, "2026-12-08T13:00:00Z"),
        )

        val rows = freshnessReport(samples, now).filter { it.type == DataType.BLOOD_GLUCOSE }

        assertEquals(
            listOf("Lingo" to Instant.parse("2026-12-08T15:00:00Z"),
                "com.example.other" to Instant.parse("2026-12-08T16:00:00Z")).toSet(),
            rows.map { it.source to it.newest }.toSet(),
        )
    }

    @Test
    fun `a sleep session counts from when it ended`() {
        val sleep = Sample(DataType.SLEEP, fitbit,
            start = Instant.parse("2026-12-07T23:30:00Z"), end = Instant.parse("2026-12-08T07:00:00Z"),
            writtenAt = Instant.parse("2026-12-08T09:00:00Z"))

        val row = freshnessReport(listOf(sleep), now).single { it.type == DataType.SLEEP }

        assertEquals("Fitbit", row.source)
        assertEquals(Instant.parse("2026-12-08T07:00:00Z"), row.newest)
        assertEquals(Duration.ofHours(11), row.age)
    }

    @Test
    fun `reports the typical delay between a reading and its arrival`() {
        fun glucose(at: String, written: String) =
            Sample(DataType.BLOOD_GLUCOSE, lingo, Instant.parse(at), null, Instant.parse(written))
        val samples = listOf(
            glucose("2026-12-08T12:00:00Z", "2026-12-08T14:50:00Z"), // 2 h 50 min
            glucose("2026-12-08T12:05:00Z", "2026-12-08T15:15:00Z"), // 3 h 10 min
            glucose("2026-12-08T12:10:00Z", "2026-12-08T15:10:00Z"), // 3 h
        )

        val row = freshnessReport(samples, now).single { it.type == DataType.BLOOD_GLUCOSE }

        assertEquals(Duration.ofHours(3), row.arrivalDelay)
    }

    @Test
    fun `a type with no data still gets a row`() {
        val reading = Sample(DataType.BLOOD_GLUCOSE, lingo,
            Instant.parse("2026-12-08T15:00:00Z"), null, Instant.parse("2026-12-08T15:00:00Z"))

        val rows = freshnessReport(listOf(reading), now)

        val sleep = rows.single { it.type == DataType.SLEEP }
        assertEquals(Row(DataType.SLEEP, "no data", null, null, null, null), sleep)
        assertEquals(DataType.entries.toSet(), rows.map { it.type }.toSet())
    }

    @Test
    fun `reports how long the newest reading took to arrive, apart from older backfilled ones`() {
        fun glucose(at: String, written: String) =
            Sample(DataType.BLOOD_GLUCOSE, lingo, Instant.parse(at), null, Instant.parse(written))
        val samples = listOf(
            glucose("2026-12-06T15:00:00Z", "2026-12-08T10:00:00Z"), // backfilled when sync was switched on
            glucose("2026-12-07T15:00:00Z", "2026-12-08T10:00:00Z"),
            glucose("2026-12-08T14:00:00Z", "2026-12-08T17:05:00Z"), // newest: arrived 3 h 05 min later
        )

        val row = freshnessReport(samples, now).single { it.type == DataType.BLOOD_GLUCOSE }

        assertEquals(Duration.ofMinutes(185), row.newestDelay)
    }
}
