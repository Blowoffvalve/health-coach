package coach.app

import androidx.health.connect.client.records.BloodGlucoseRecord
import androidx.health.connect.client.records.HeartRateRecord
import androidx.health.connect.client.records.Record
import androidx.health.connect.client.records.RestingHeartRateRecord
import androidx.health.connect.client.records.SleepSessionRecord
import androidx.health.connect.client.records.StepsRecord
import androidx.health.connect.client.records.metadata.Device
import androidx.health.connect.client.records.metadata.Metadata
import androidx.health.connect.client.testing.FakeHealthConnectClient
import androidx.health.connect.client.units.BloodGlucose
import java.time.Clock
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.LocalTime
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.ZoneOffset
import kotlinx.coroutines.test.runTest
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ChartsTest {
    private val zone: ZoneId = ZoneId.of("UTC")
    private val today = LocalDate.of(2027, 1, 14)
    private val now = at("14:40")
    private val lingo = "com.abbott.lingo.wellness"
    private val clock = Clock.fixed(now, zone)
    private val allowed = SampleType.entries.map { it.permission }.toSet()

    private fun at(time: String, daysAgo: Long = 0): Instant = today.minusDays(daysAgo).atTime(LocalTime.parse(time)).toInstant(ZoneOffset.UTC)
    private fun every(minutes: Long, from: Instant, to: Instant) = generateSequence(from) { it.plus(Duration.ofMinutes(minutes)) }.takeWhile { it <= to }.toList()
    private fun metadata() = Metadata.autoRecorded(Device(type = Device.TYPE_WATCH))
    private fun steps(from: String, to: String, count: Long, daysAgo: Long = 0) =
        StepsRecord(at(from, daysAgo), ZoneOffset.UTC, at(to, daysAgo), ZoneOffset.UTC, count, metadata())
    private fun heart(from: Instant, to: Instant, bpm: Long = 70) =
        HeartRateRecord(from, ZoneOffset.UTC, to.plusSeconds(1), ZoneOffset.UTC, every(5, from, to).map { HeartRateRecord.Sample(it, bpm) }, metadata())
    private fun glucose(at: Instant, mgDl: Double) = BloodGlucoseRecord(at, ZoneOffset.UTC, metadata(), BloodGlucose.milligramsPerDeciliter(mgDl))

    private suspend fun reader(vararg records: Record, granted: Set<String> = allowed): ChartReader {
        val fake = FakeHealthConnectClient(clock = clock)
        fake.setPackageName("watch")
        fake.insertRecords(records.toList())
        return ChartReader(fake, granted, clock)
    }

    private fun glucoseChart(times: List<Instant>, from: Instant, to: Instant, now: Boolean = true) =
        Charts.glucose(times.map { Glucose(100.0, it, lingo) }, from, to, now, zone)

    // Gaps

    @Test
    fun `the time since the newest glucose is grey, and may still come`() {
        val chart = glucoseChart(every(5, at("02:00"), at("11:40")), at("02:40"), now)
        assertEquals(listOf(Span(at("11:40"), now)), chart.gaps)
        assertEquals("Not here yet", chart.said(chart.gaps.single()))
        assertEquals(1, chart.pieces.size)
    }

    @Test
    fun `the line is never drawn across a gap`() {
        val chart = glucoseChart(every(15, at("02:00"), at("06:00")) + every(15, at("08:00"), at("14:30")), at("02:40"), now)
        assertEquals(listOf(Span(at("06:00"), at("08:00"))), chart.gaps)
        assertEquals("No readings", chart.said(chart.gaps.single()))
        assertEquals(listOf(at("06:00"), at("14:30")), chart.pieces.map { it.last().at })
        assertNull(chart.read(at("07:00")))
        assertEquals(at("08:00"), chart.read(at("08:04"))?.at)
    }

    @Test
    fun `the newest reading is found again from where the marker is, whatever the rounding`() {
        for (second in 0L until 600) {
            val to = now.plusSeconds(second).plusMillis(second * 7 % 1000)
            for (hours in listOf(6L, 12L, 24L, 24L * 92)) {
                val newest = to.minus(Duration.ofMinutes(181))
                val chart = glucoseChart(listOf(newest.minus(Duration.ofMinutes(5)), newest), to.minus(Duration.ofHours(hours)), to)
                assertEquals(newest, chart.read(chart.timeAt(chart.along(newest)))?.at)
            }
        }
    }

    @Test
    fun `a reading alone between two gaps can be reached`() {
        val chart = glucoseChart(listOf(at("09:00")), at("02:40"), now)
        assertEquals(2, chart.gaps.size)
        assertEquals(listOf(at("09:00"), at("09:00"), null, null), listOf("08:55", "09:05", "08:30", "09:30").map { chart.read(at(it))?.at })
    }

    @Test
    fun `a gap that began before the chart is cut off at its edge, and nothing at all is one gap`() {
        assertEquals(listOf(Span(at("08:00"), at("09:00"))), Charts.gaps(listOf(at("07:00"), at("09:00"), at("09:20")), at("08:00"), at("09:30")))
        assertEquals(listOf(Span(at("08:00"), at("09:00"))), Charts.gaps(emptyList(), at("08:00"), at("09:00")))
        assertEquals(listOf(Span(at("08:00"), at("09:00"))), Charts.gaps(listOf(at("07:00")), at("08:00"), at("09:00")))
    }

    @Test
    fun `a chart of only old readings doesn't promise more`() {
        val chart = glucoseChart(emptyList(), at("02:40"), now)
        assertEquals("No readings", chart.said(chart.gaps.single()))
        assertNull(chart.read(at("05:00")))
    }

    @Test
    fun `a value outside the usual ones still fits`() {
        val chart = Charts.glucose(listOf(Glucose(320.0, at("14:30"), "other"), Glucose(48.0, at("14:35"), "other")), at("02:40"), now, true, zone)
        assertTrue(chart.low < 48 && chart.high > 320)
    }

    @Test
    fun `the hours under a chart are the clock's`() {
        fun ticks(hours: Long) = glucoseChart(emptyList(), now.minus(Duration.ofHours(hours)), now).ticks.map { it.word }
        assertEquals(listOf("10 am", "12 pm", "2 pm"), ticks(6))
        assertEquals(listOf("3 am", "6 am", "9 am", "12 pm"), ticks(12))
        assertEquals(listOf("6 pm", "12 am", "6 am", "12 pm"), ticks(24))
    }

    // Steps

    @Test
    fun `steps climb to the total Home says, and sitting still isn't a gap`() = runTest {
        val day = reader(steps("08:00", "08:30", 600), steps("12:00", "13:00", 1000)).steps(today)!!
        assertEquals(1600L, day.total)
        assertEquals(emptyList<Span>(), day.gaps)
        val chart = Charts.steps(day, null, zone)
        assertEquals(listOf(0.0, 600.0, 1100.0, 1600.0), listOf("07:00", "10:00", "12:30", "14:00").map { chart.read(at(it))!!.value })
        // Later today reads as now.
        assertEquals(Reading(now, 1600.0), chart.read(at("20:00")))
    }

    @Test
    fun `the marker on today's steps never goes past now, also without any steps yet`() = runTest {
        val none = Charts.steps(reader().steps(today)!!, null, zone)
        assertEquals(listOf(now, now), listOf(none.start, none.until))
        val some = Charts.steps(reader(steps("08:00", "08:30", 600)).steps(today)!!, null, zone)
        assertEquals(listOf(now, now), listOf(some.start, some.until))
        val yesterday = Charts.steps(reader(steps("08:00", "08:30", 600, daysAgo = 1)).steps(today.minusDays(1))!!, null, zone)
        assertEquals(listOf(at("00:00"), at("00:00")), listOf(yesterday.start, yesterday.until))
        // The other charts end now anyway, and start at the newest reading.
        val glucose = glucoseChart(every(5, at("03:00"), at("11:40")), at("02:40"), now)
        assertEquals(listOf(at("11:40"), now), listOf(glucose.start, glucose.until))
    }

    @Test
    fun `while the watch had no heart rate either, steps have a gap`() = runTest {
        val day = reader(steps("08:00", "08:30", 600), steps("13:30", "14:00", 400), heart(at("00:00"), at("10:00")), heart(at("13:00"), now)).steps(today)!!
        assertEquals(listOf(Span(at("10:00"), at("13:00"))), day.gaps)
        val chart = Charts.steps(day, null, zone)
        assertEquals(2, chart.pieces.size)
        assertEquals(at("10:00"), chart.pieces[0].last().at)
        assertEquals(Reading(at("13:00"), 600.0), chart.pieces[1].first())
        assertNull(chart.read(at("11:00")))
        assertEquals(1000L, day.total)
    }

    @Test
    fun `steps that haven't arrived aren't counted as none`() = runTest {
        val usual = UsualSteps(4800, true, (0..48).map { it * 100L })
        val day = reader(steps("08:00", "08:30", 600), heart(at("00:00"), at("10:00"))).steps(today)!!
        assertEquals(listOf(Span(at("10:00"), now)), day.gaps)
        val chart = Charts.steps(day, usual, zone)
        assertEquals(Reading(at("10:00"), 600.0), chart.inside.last())
        assertEquals(1, chart.pieces.size)
        assertEquals(listOf(at("10:00"), now), listOf(chart.start, chart.until))
        assertEquals(listOf(at("10:00"), null, null), listOf("10:00", "12:00", "14:40").map { chart.read(at(it))?.at })
        assertEquals("Steps today: 600 by 10 am. Usually 2,000 by then. Usually 4,800 in the whole day. No readings from 10 am to 2:40 pm.",
            Charts.stepsWords(day, usual, today, zone))
    }

    @Test
    fun `at the end of steps that haven't arrived there is no reading, whatever the rounding`() {
        val records = listOf(HealthSample("s", SampleType.STEPS, "watch", "watch", at("08:00"), at("08:30"), 0, 0, mapOf("count" to 600L)))
        val beats = every(5, at("00:00"), at("10:00")).map { mapOf("time" to it, "bpm" to 70L) }
        val heart = listOf(HealthSample("h", SampleType.HEART_RATE, "watch", "watch", at("00:00"), at("10:00"), 0, 0, mapOf("series" to beats)))
        for (n in 0L until 2_000) {
            // To the microsecond, as a phone's clock is.
            val until = at("11:00").plusSeconds(n * 23).plusNanos(n * 7_919_000 % 1_000_000_000)
            val chart = Charts.steps(Charts.stepsDay(today, records, heart, until, zone), null, zone)
            // As the slider goes to the end and comes back.
            val end = chart.timeAt(chart.along(chart.until))
            assertTrue("$until", end <= until)
            assertNull("$until", chart.read(end))
            assertNull("$until", chart.read(until.plusMillis(5)))
        }
    }

    @Test
    fun `nor on a day that ended without readings`() = runTest {
        val usual = UsualSteps(4800, true, (0..48).map { it * 100L })
        val day = reader(steps("08:00", "08:30", 600, daysAgo = 1), heart(at("00:00", 1), at("20:00", 1))).steps(today.minusDays(1))!!
        assertEquals(listOf(Span(at("20:00", 1), at("00:00"))), day.gaps)
        val chart = Charts.steps(day, usual, zone)
        assertEquals(listOf(at("20:00", 1), at("00:00")), listOf(chart.start, chart.until))
        assertNull(chart.read(at("00:00")))
        assertEquals("Steps yesterday: 600 by 8 pm. Usually 4,000 by then. Usually 4,800 in the whole day. No readings from 8 pm to 12 am.",
            Charts.stepsWords(day, usual, today, zone))
    }

    @Test
    fun `a day that began without readings has no zero before them`() = runTest {
        val day = reader(steps("08:00", "08:30", 600), heart(at("07:00"), now)).steps(today)!!
        assertEquals(listOf(Span(at("00:00"), at("07:00"))), day.gaps)
        val chart = Charts.steps(day, null, zone)
        assertEquals(Reading(at("07:00"), 0.0), chart.pieces.single().first())
        assertNull(chart.read(at("00:00")))
    }

    @Test
    fun `at the end of a glucose chart, past the newest reading, there is none`() {
        assertNull(glucoseChart(every(5, at("03:00"), at("11:40")), at("02:40"), now).read(now))
    }

    @Test
    fun `steps counted without a heart rate fill what they cover`() = runTest {
        val day = reader(steps("11:00", "12:00", 600), heart(at("00:00"), at("10:00")), heart(at("13:00"), now)).steps(today)!!
        assertEquals(listOf(Span(at("10:00"), at("11:00")), Span(at("12:00"), at("13:00"))), day.gaps)
        assertEquals(600.0, day.points.last().value, 0.0)
    }

    @Test
    fun `a day without any record of steps is all grey`() = runTest {
        val day = reader(steps("08:00", "08:30", 600)).steps(today.minusDays(2))!!
        assertNull(day.total)
        assertEquals(listOf(Span(at("00:00", 2), at("00:00", 1))), day.gaps)
    }

    @Test
    fun `a day of 23 hours has its usual climb on the clock`() {
        val chicago = ZoneId.of("America/Chicago")
        val spring = LocalDate.of(2027, 3, 14)
        val points = UsualSteps(480, true, (0..48).map { it * 10L }).on(spring, chicago)
        assertEquals(spring.atTime(12, 0).atZone(chicago).toInstant(), points[24].at)
        assertEquals(spring.plusDays(1).atStartOfDay(chicago).toInstant(), points.last().at)
        assertTrue(points.zipWithNext().all { (a, b) -> a.at <= b.at })
        assertEquals(480.0, Charts.between(points, points.last().at)!!.value, 0.0)
        assertFalse(Charts.between(points, spring.atTime(3, 0).atZone(chicago).toInstant())!!.value.isNaN())
    }

    @Test
    fun `a week of steps ends yesterday, with the usual of each day`() = runTest {
        val week = reader(steps("08:00", "08:30", 600), steps("08:00", "09:00", 3700, daysAgo = 1), steps("08:00", "09:00", 2000, daysAgo = 7)).stepsWeek()!!
        assertEquals(listOf(2000L, null, null, null, null, null, 3700L), week.map { it.second })
        val chart = Charts.stepsWeek(week, Usual(mapOf(today.minusDays(1) to UsualSteps(3900, true, emptyList())), null))
        assertEquals(listOf("Thu", "Fri", "Sat", "Sun", "Mon", "Tue", "Wed"), chart.bars.map { it.label })
        assertEquals("3,700" to 3900.0, chart.bars.last().let { it.top to it.usual })
        assertTrue(chart.bars[1].pieces.isEmpty())
    }

    // Two devices

    @Test
    fun `glucose is one sensor's line, the one with the most readings`() {
        val most = every(5, at("03:00"), at("11:40")).map { Glucose(100.0, it, lingo) }
        val fewer = every(15, at("03:00"), at("14:30")).map { Glucose(160.0, it, "other") }
        assertEquals(most.toSet(), Charts.glucose((most + fewer).shuffled(), at("02:40")).toSet())
        // Those from before the chart don't count.
        assertEquals("other", Charts.glucose(most + fewer, at("11:30")).first().source)
        assertEquals(emptyList<Glucose>(), Charts.glucose(emptyList(), at("02:40")))
    }

    @Test
    fun `a heart rate is one device's, and an hour with one every second isn't a day`() {
        fun record(source: String, bpm: Long, times: List<Instant>) = HealthSample(source, SampleType.HEART_RATE, source, "watch", times.first(), times.last(), 0, 0,
            mapOf("series" to times.map { mapOf("time" to it, "bpm" to bpm) }))
        val strap = record("strap", 140, (0L until 3600).map { at("10:00").plusSeconds(it) })
        val readings = Charts.heart(listOf(strap, record("watch", 70, every(10, at("00:00"), now))), at("00:00"), now)
        assertEquals(setOf(70.0), readings.map { it.value }.toSet())
    }

    @Test
    fun `the resting heart rate is of the device with the most days, today aside`() {
        fun rest(source: String, daysAgo: Long, bpm: Long) =
            HealthSample("$source$daysAgo", SampleType.RESTING_HEART_RATE, source, "watch", at("07:00", daysAgo), null, 0, null, mapOf("bpm" to bpm))
        val records = listOf(rest("watch", 1, 60), rest("watch", 2, 62), rest("band", 0, 80), rest("band", 1, 80))
        assertEquals(mapOf(today.minusDays(1) to 60.0, today.minusDays(2) to 62.0), Charts.resting(records, today, zone))
        // As many days: the newest before today, or the line would be another device's than the server's range (test_home.py has the same).
        val tie = (1L..5L).flatMap { listOf(rest("watch", it, 60), rest("band", it, 80)) }
        assertEquals(setOf(60.0), Charts.resting(tie + rest("band", 0, 80), today, zone).values.toSet())
        val later = rest("band", 1, 80).copy(start = at("08:00", 1))
        assertEquals(setOf(80.0), Charts.resting(tie + later + rest("watch", 0, 60), today, zone).values.toSet())
    }

    @Test
    fun `the heart rate on Home comes with the resting one`() = runTest {
        val rest = RestingHeartRateRecord(at("07:00", 1), ZoneOffset.UTC, 66, metadata())
        val home = reader(heart(at("08:00"), at("14:30")), rest).home(withGlucose = false)
        assertEquals(66.0, home.resting!!, 0.0)
        val chart = Charts.heart(home.heart!!, now.minus(ChartReader.DAY), now, home.resting, zone)
        assertEquals(66.0, chart.level!!, 0.0)
        assertTrue(Charts.heartWords(chart, today, zone).contains("Resting: 66."))
        assertNull(reader(heart(at("08:00"), at("14:30"))).home(withGlucose = false).resting)
        // Without the chart there is nothing to draw it on.
        assertNull(reader(rest).home(withGlucose = false).resting)
    }

    // Heart rate, sleep and weight

    @Test
    fun `a heart rate is one for every 5 minutes, also from a record that runs past the chart`() = runTest {
        val seconds = (0L until 600).map { HeartRateRecord.Sample(at("09:00").plusSeconds(it), if (it < 300) 60 else 80) }
        val long = HeartRateRecord(at("09:00"), ZoneOffset.UTC, at("09:10"), ZoneOffset.UTC, seconds, metadata())
        assertEquals(listOf(60.0, 80.0), reader(long).heart(at("08:00"), at("10:00"))!!.map { it.value })
        val readings = reader(heart(at("06:00"), at("14:00"))).heart(at("08:00"), at("10:00"))!!
        assertEquals(emptyList<Span>(), Charts.heart(readings, at("08:00"), at("10:00"), 64.0, zone).gaps)
    }

    @Test
    fun `the resting heart rate is that day's, or the last one before it`() = runTest {
        val reader = reader(*listOf(2L to 60L, 5L to 66L).map { (ago, bpm) -> RestingHeartRateRecord(at("07:00", ago), ZoneOffset.UTC, bpm, metadata()) }.toTypedArray())
        assertEquals(listOf(60.0, 60.0, 66.0, null), listOf(0L, 2L, 3L, 6L).map { reader.resting(today.minusDays(it)) })
        val chart = Charts.resting(reader.restingWeek()!!, 58..68, zone)
        assertEquals(listOf(1, 1), chart.pieces.map { it.size })
        assertEquals(5, chart.gaps.size)
    }

    @Test
    fun `a night runs from falling asleep to waking up, by the evening it began`() = runTest {
        val slept = { from: Instant, to: Instant -> SleepSessionRecord(from, ZoneOffset.UTC, to, ZoneOffset.UTC, metadata()) }
        val nights = reader(slept(at("23:00", 1), at("03:00")), slept(at("04:00"), at("06:30")), slept(at("00:30", 1), at("07:00", 1))).nights()!!
        assertEquals(7, nights.size)
        assertEquals(Night(today, listOf(-1.0..3.0, 4.0..6.5), 390), nights.last().second)
        val chart = Charts.sleep(nights)
        assertEquals("Wed" to "6h30", chart.bars.last().let { it.label to it.top })
        // Later is lower.
        assertEquals(listOf(-3.0..1.0, -6.5..-4.0), chart.bars.last().pieces)
        assertTrue(chart.bars.first().pieces.isEmpty())
    }

    @Test
    fun `weights are the newest of each day, with a gap after 3 weeks without`() {
        fun weight(daysAgo: Long, kg: Double, time: String = "07:00") = Weight("$daysAgo$time", kg, OffsetDateTime.ofInstant(at(time, daysAgo), ZoneOffset.UTC))
        assertNull(Charts.weight(emptyList(), now, zone))
        assertNull(Charts.weight(listOf(weight(120, 80.0)), now, zone))
        val chart = Charts.weight(listOf(weight(80, 72.0), weight(40, 71.5), weight(20, 71.0), weight(1, 70.0), weight(1, 70.5, "08:00")), now, zone)!!
        assertEquals(listOf(72.0, 71.5, 71.0, 70.5), chart.readings.map { it.value })
        assertEquals(listOf(Span(at("07:00", 80), at("07:00", 40))), chart.gaps)
        assertEquals(listOf("Nov", "Dec", "Jan"), chart.ticks.map { it.word })
    }

    // Which charts there are

    @Test
    fun `without a sensor, watch or permission, that chart isn't there`() = runTest {
        assertEquals(HomeReadings(now), reader().home(withGlucose = true))
        val phone = reader(steps("08:00", "08:30", 600)).home(withGlucose = true)
        assertEquals(listOf(true, false, false, false), listOf(phone.steps, phone.heart, phone.nights, phone.glucose).map { it != null })
        assertNull(reader(glucose(at("11:00"), 110.0)).home(withGlucose = false).glucose)
        assertNull(reader(glucose(at("11:00"), 110.0), granted = emptySet()).home(withGlucose = true).glucose)
    }

    @Test
    fun `a device that stopped a week ago keeps its chart, one from over a month ago doesn't`() = runTest {
        assertEquals(emptyList<Glucose>(), reader(glucose(at("11:00", 7), 110.0)).home(withGlucose = true).glucose)
        assertNull(reader(glucose(at("11:00", 31), 110.0)).home(withGlucose = true).glucose)
    }

    // Words

    @Test
    fun `a screen reader hears what the chart shows`() {
        val chart = Charts.glucose(every(5, at("02:00"), at("11:40")).map { Glucose(if (it == at("09:00")) 152.0 else 100.0, it, lingo) }, at("02:40"), now, true, zone)
        assertEquals("Glucose from 2:40 am to 2:40 pm: lowest 100 mg/dL, highest 152 mg/dL. Meals: Breakfast at 8:12 am. No readings from 11:40 am to 2:40 pm.",
            Charts.glucoseWords(chart.copy(marks = listOf(Mark(at("08:12"), "Breakfast"))), today, zone))
        val heart = Charts.heart(every(5, at("14:00", 1), now).map { Reading(it, 70.0) }, at("14:40", 1), now, 66.0, zone)
        assertEquals("Heart rate from yesterday 2:40 pm to today 2:40 pm: 70 beats a minute. Resting: 66.", Charts.heartWords(heart, today, zone))
        assertEquals("Heart rate from Wednesday 2:40 pm to yesterday 2:40 pm: 70 beats a minute. Resting: 66.", Charts.heartWords(heart, today.plusDays(1), zone))
        assertEquals("Heart rate from Wednesday 2:40 pm to Thursday 2:40 pm: 70 beats a minute. Resting: 66.", Charts.heartWords(heart, today.plusDays(2), zone))
        val night = Charts.glucose(every(5, at("20:00", 1), at("05:00")).map { Glucose(100.0, it, lingo) }, at("20:00", 1), at("08:00"), true, zone)
        assertEquals("Glucose from yesterday 8 pm to today 8 am: 100 mg/dL. No readings from 5 am to 8 am.", Charts.glucoseWords(night, today, zone))
    }

    @Test
    fun `the last day of a week is called yesterday`() {
        val days = (3L downTo 1L).map { today.minusDays(it) }
        val usual = Usual(mapOf(days[2] to UsualSteps(3900, true, emptyList())), null)
        assertEquals("Steps a day. Monday: 2,000. Tuesday: no readings. Yesterday: 3,700, usually 3,900.",
            Charts.stepsWeekWords(days.zip(listOf(2000L, null, 3700L)), usual, today))
        assertEquals("Resting heart rate. Monday: 66. Tuesday: no reading. Yesterday: 68. Usually 64 to 70.",
            Charts.restingWords(days.zip(listOf(66.0, null, 68.0)), 64..70, today))
    }

    @Test
    fun `steps are said next to the usual by then`() = runTest {
        val usual = UsualSteps(4800, true, (0..48).map { it * 100L })
        assertEquals("Steps today: 600 by 2:40 pm. Usually 2,930 by then. Usually 4,800 in the whole day.",
            Charts.stepsWords(reader(steps("08:00", "08:30", 600)).steps(today)!!, usual, today, zone))
        assertEquals("Steps yesterday: none recorded.", Charts.stepsWords(reader().steps(today.minusDays(1))!!, null, today, zone))
        assertEquals("Dashed: a usual Thursday", Charts.usualSaid(usual, today))
        assertEquals("Dashed: a usual day, counting all weekdays", Charts.usualSaid(usual.copy(sameWeekday = false), today))
    }

    @Test
    fun `the newest reading says when it is from`() {
        assertEquals("at 11:40 am", Charts.since(at("11:40"), now, zone))
        assertEquals("yesterday at 11:40 pm", Charts.since(at("23:40", 1), now, zone))
        assertEquals("on 4 January at 9 am", Charts.since(at("09:00", 10), now, zone))
        assertEquals(listOf("Today", "Yesterday", "Tuesday"), (0L..2L).map { Charts.title(today.minusDays(it), today) })
    }

    @Test
    fun `under a chart that began the day before, the marker says which day it is on`() {
        val midnight = at("00:06")
        val chart = glucoseChart(every(15, at("12:06", 1), at("21:00", 1)), midnight.minus(Duration.ofHours(12)), midnight)
        // The title says "Today".
        assertEquals("yesterday at 9 pm", Charts.markerAt(at("21:00", 1), chart, today, zone))
        assertEquals("at 12:03 am", Charts.markerAt(at("00:03"), chart, today, zone))
        // After "Earlier" it says "Yesterday", and then a weekday.
        assertEquals("at 9 pm", Charts.markerAt(at("21:00", 1), chart.copy(from = at("22:00", 2), to = at("22:00", 1)), today, zone))
        assertEquals("Tuesday at 11 pm", Charts.markerAt(at("23:00", 2), chart.copy(from = at("22:00", 2), to = at("22:00", 1)), today, zone))
    }

    @Test
    fun `a meal is named after its meal time`() {
        val times = listOf(MealWindow("breakfast", LocalTime.of(8, 0), LocalTime.of(10, 0)), MealWindow("late snack", LocalTime.of(23, 0), LocalTime.of(0, 30)))
        assertEquals(listOf("Breakfast", "Breakfast", "Meal", "Late snack", "Late snack"),
            listOf("08:00", "10:50", "13:00", "00:10", "22:15").map { Charts.mealName(LocalTime.parse(it), times) })
        assertEquals("Meal", Charts.mealName(LocalTime.NOON, emptyList()))
    }

    @Test
    fun `what the server says is usual`() {
        val usual = Usual.parse(JSONObject("""{"date": "2027-01-14", "resting": {"low": 64, "high": 70}, "steps": [
            {"date": "2027-01-13", "usual": null, "same_weekday": false, "climb": null},
            {"date": "2027-01-14", "usual": 3600, "same_weekday": true, "climb": [0, 3600]}]}"""))
        assertEquals(Usual(mapOf(today to UsualSteps(3600, true, listOf(0, 3600))), 64..70), usual)
        assertNull(Usual.parse(JSONObject("""{"date": "2027-01-14", "resting": null, "steps": []}""")).resting)
    }
}
