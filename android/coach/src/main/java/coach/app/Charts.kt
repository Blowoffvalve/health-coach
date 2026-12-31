package coach.app

import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.LocalTime
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.time.format.TextStyle
import java.time.temporal.ChronoUnit
import java.util.Locale
import kotlin.math.ceil
import kotlin.math.floor
import org.json.JSONObject

/** The charts there are (#185). */
enum class ChartKind { GLUCOSE, STEPS, HEART, SLEEP, WEIGHT }

/** One value on a line. */
data class Reading(val at: Instant, val value: Double)

data class Span(val from: Instant, val to: Instant)

/** A word at a time: under the chart for the hours, on top for a meal. */
data class Mark(val at: Instant, val word: String)

/**
 * A line over time, [from] until [to] and [low] to [high]. [gaps]: where nothing was measured, which is grey, says [gapSaid] and is never
 * drawn across. [band]: the shaded range. [usual]: a second line, dashed. [level]: a dashed line across. [dots]: each reading has one.
 * [climbs]: it adds up, so between two readings it has a value too. [isLate]: what is missing at the end may still come.
 * [until]: as far as the marker goes, on a day that isn't over.
 */
data class LineChart(
    val from: Instant,
    val to: Instant,
    val low: Double,
    val high: Double,
    val readings: List<Reading>,
    val gaps: List<Span> = emptyList(),
    val gapSaid: String = Charts.NO_READINGS,
    val band: ClosedFloatingPointRange<Double>? = null,
    val usual: List<Reading> = emptyList(),
    val level: Double? = null,
    val marks: List<Mark> = emptyList(),
    val ticks: List<Mark> = emptyList(),
    val dots: Boolean = false,
    val climbs: Boolean = false,
    val isLate: Boolean = false,
    val until: Instant = to,
) {
    /** Where the marker is until it's moved: at the newest reading, or as late as it goes. */
    val start: Instant get() = inside.lastOrNull()?.at ?: until

    fun said(gap: Span): String = if (isLate && gap.to == to) "Not here yet" else gapSaid

    /** The parts of the line, between the gaps. */
    val pieces: List<List<Reading>> = buildList<MutableList<Reading>> {
        for (r in readings) {
            val last = lastOrNull()?.last()
            if (last == null || gaps.any { it.from >= last.at && it.to <= r.at }) add(mutableListOf(r)) else last().add(r)
        }
    }

    val inside: List<Reading> = readings.filter { it.at >= from && it.at <= to }

    /** How far along the chart [at] is, from 0 to 1. */
    fun along(at: Instant): Float = (Duration.between(from, at).toMillis().toDouble() / Duration.between(from, to).toMillis()).toFloat()

    /** Never past [until]: [along] is a few milliseconds off, and just past it nothing says that there is a gap. */
    fun timeAt(along: Float): Instant =
        from.plusMillis((Duration.between(from, to).toMillis() * along.toDouble().coerceIn(0.0, 1.0)).toLong()).coerceAtMost(until)

    /**
     * What the marker reads at [at]: the reading nearest to it, null in a gap. One right beside a gap, or alone between two, is also reached
     * from a little way into the grey, as a finger is no finer than that.
     */
    fun read(at: Instant): Reading? {
        if (at > until) return read(until)
        val nearest = inside.minByOrNull { Duration.between(it.at, at).abs() } ?: return null
        // Its ends too, as the chart's own end has no reading if the grey reaches it.
        if (gaps.any { at >= it.from && at <= it.to })
            return nearest.takeIf { Duration.between(it.at, at).abs() <= Duration.between(from, to).dividedBy(100) }
        return if (climbs) Charts.between(readings, at.coerceAtMost(readings.last().at)) else nearest
    }
}

/** One of 7 days or nights. [pieces]: from and to; none is a day without readings. [top]: over the bar. [usual]: a line across it. */
data class Bar(val label: String, val pieces: List<ClosedFloatingPointRange<Double>>, val top: String? = null, val usual: Double? = null)

/** [lines]: dashed, all the way across. */
data class BarChart(val bars: List<Bar>, val low: Double, val high: Double, val lines: List<Double> = emptyList())

/** A day's steps. [points]: how they add up. [total]: null without any record of them. */
data class StepsDay(val date: LocalDate, val points: List<Reading>, val gaps: List<Span>, val total: Long?)

/** When someone slept, in hours from the midnight at the start of [morning], the day they woke up. */
data class Night(val morning: LocalDate, val pieces: List<ClosedFloatingPointRange<Double>>, val minutes: Int)

/** The usual steps of a day. [climb]: how many by midnight, 00:30 and so on until the next midnight. */
data class UsualSteps(val count: Long, val sameWeekday: Boolean, val climb: List<Long>) {
    fun on(date: LocalDate, zone: ZoneId): List<Reading> {
        var next = date.plusDays(1).atStartOfDay(zone).toInstant()
        // From the end, as the half hours that a clock going forward skips would come after the next one.
        return climb.indices.reversed().map { i ->
            if (i < 48) next = minOf(next, date.atTime(i / 2, i % 2 * 30).atZone(zone).toInstant())
            Reading(next, climb[i].toDouble())
        }.reversed()
    }
}

/** What the server says the charts compare with. [resting]: between which values the resting heart rate mostly is; null without enough days. */
data class Usual(val steps: Map<LocalDate, UsualSteps>, val resting: IntRange?) {
    companion object {
        /** `GET /charts`. */
        fun parse(o: JSONObject): Usual {
            val days = o.getJSONArray("steps")
            return Usual(
                (0 until days.length()).map(days::getJSONObject).filter { !it.isNull("usual") }.associate { day ->
                    val climb = day.optJSONArray("climb")
                    LocalDate.parse(day.getString("date")) to UsualSteps(day.getLong("usual"), day.getBoolean("same_weekday"),
                        climb?.let { c -> (0 until c.length()).map(c::getLong) }.orEmpty())
                },
                o.optJSONObject("resting")?.let { it.getInt("low")..it.getInt("high") },
            )
        }
    }
}

/** What is drawn, from the readings, and what is said about it. Every chart is on the clock of [ZoneId], where the phone is. */
object Charts {
    const val NO_READINGS = "No readings"

    /** Without a reading for longer than this, there is a gap: a sensor or watch measures at least every 15 minutes. */
    val GAP: Duration = Duration.ofMinutes(30)

    /** Likewise for weights, which are weekly. */
    val WEIGHT_GAP: Duration = Duration.ofDays(21)

    /** How many days or nights a week has here, and how far back "Earlier" goes. */
    const val WEEK = 7
    const val MONTHS = 3L

    /** Enough of them for that. */
    const val WEIGHT_DAYS = 93

    /** The range shaded behind glucose, in mg/dL. */
    val GLUCOSE_RANGE = 70.0..140.0

    /** Where nothing was measured between [from] and [to] for longer than [longest]. [times]: in order; those just outside count too. */
    fun gaps(times: List<Instant>, from: Instant, to: Instant, longest: Duration = GAP): List<Span> {
        if (times.isEmpty()) return listOf(Span(from, to))
        return (listOf(from.coerceAtMost(times.first())) + times + to.coerceAtLeast(times.last())).zipWithNext()
            .filter { (a, b) -> Duration.between(a, b) > longest && a < to && b > from }
            .map { (a, b) -> Span(maxOf(a, from), minOf(b, to)) }
    }

    /** The value at [at] of what adds up along [points]. */
    fun between(points: List<Reading>, at: Instant): Reading? {
        val next = points.indexOfFirst { it.at >= at }
        if (next < 0) return points.lastOrNull()?.copy(at = at)
        val b = points[next]
        val a = points.getOrNull(next - 1) ?: return b.copy(at = at)
        val part = Duration.between(a.at, at).toMillis().toDouble() / Duration.between(a.at, b.at).toMillis()
        return Reading(at, a.value + (b.value - a.value) * part)
    }

    /**
     * Of [items] from several devices, those of one: two lines in one would jump between them. It is the one with the most, as on the server
     * (`engine.one_source`), counted by the [slot]s that have any, as a device that measures every second for an hour isn't there all day. Of
     * two with as many, the one with the newest of those that count, and then by name: the server breaks a tie the same way (`Overview._resting`).
     */
    fun <T> oneSource(items: List<T>, source: (T) -> String, at: (T) -> Instant, slot: (T) -> Any?): List<T> = items.groupBy(source).values
        .maxWithOrNull(compareBy({ some -> some.mapNotNull(slot).distinct().size }, { some -> some.filter { slot(it) != null }.maxOfOrNull(at) }, { some -> source(some[0]) })).orEmpty()

    /** Which 5 minutes [at] is in, null before [from]. */
    private fun slot(at: Instant, from: Instant): Long? = if (at < from) null else at.epochSecond / 300

    /** One sensor's: the one with the most between [from] and the last. */
    fun glucose(readings: List<Glucose>, from: Instant): List<Glucose> = oneSource(readings, { it.source }, { it.time }) { slot(it.time, from) }

    /** One device's heart rate for every 5 minutes that has any, the average: a watch can send one a second. */
    fun heart(records: List<HealthSample>, from: Instant, until: Instant): List<Reading> {
        val beats = records.flatMap { record -> beats(listOf(record)).map { record.source to it } }
            .filter { (_, beat) -> beat.at >= from.minus(GAP) && beat.at <= until && beat.value > 0 }
        return oneSource(beats, { it.first }, { it.second.at }) { slot(it.second.at, from) }.map { it.second }
            .sortedBy { it.at }.groupBy { it.at.epochSecond / 300 }.values.map { some -> Reading(some.last().at, some.map { it.value }.average()) }
    }

    /** One device's resting heart rate of each day, the average: of the one with the most days before [today], as the usual range is (`GET /charts`). */
    fun resting(records: List<HealthSample>, today: LocalDate, zone: ZoneId): Map<LocalDate, Double> {
        val day = { r: HealthSample -> r.start.atZone(zone).toLocalDate() }
        return oneSource(records, { it.source }, { it.start }) { day(it).takeIf { date -> date < today } }
            .groupBy(day) { (it.fields.getValue("bpm") as Long).toDouble() }.mapValues { it.value.average() }
    }

    private fun beats(records: List<HealthSample>): List<Reading> = records.flatMap { record ->
        (record.fields.getValue("series") as List<*>).map { it as Map<*, *> }.map { Reading(it["time"] as Instant, (it["bpm"] as Long).toDouble()) }
    }

    /**
     * How the steps of [date] add up, until [now] if that is today. Nobody walks all day, so hours without steps aren't a gap by
     * themselves: they are where the watch that counted them had no [heart] rate either.
     */
    fun stepsDay(date: LocalDate, records: List<HealthSample>, heart: List<HealthSample>, now: Instant, zone: ZoneId): StepsDay {
        val (start, midnight) = listOf(date, date.plusDays(1)).map { it.atStartOfDay(zone).toInstant() }
        val end = minOf(midnight, now)
        val walked = with(HomeRules) { busiest(records, start, midnight).sortedBy { it.start }.map { Triple(it.start, it.end ?: it.start, it.count) } }
        if (walked.isEmpty()) return StepsDay(date, emptyList(), listOf(Span(start, end)), null)
        val source = HomeRules.busiest(records, start, midnight).first().source
        val beats = beats(heart.filter { it.source == source }).map { it.at }.filter { it >= start.minus(GAP) && it <= end }.sorted()
        // The records of steps fill what they cover of it.
        val gaps = if (beats.isEmpty()) emptyList() else gaps(beats, start, end).flatMap { gap ->
            val covered = walked.filter { (from, to) -> to > gap.from && from < gap.to }.flatMap { (from, to) -> listOf(maxOf(from, gap.from), minOf(to, gap.to)) }
            (listOf(gap.from) + covered + gap.to).chunked(2).filter { (from, to) -> Duration.between(from, to) > GAP }.map { (from, to) -> Span(from, to) }
        }
        val points = mutableListOf(Reading(start, 0.0))
        fun add(at: Instant, value: Double) { points += Reading(at.coerceIn(points.last().at, maxOf(end, points.last().at)), value) }
        for ((from, to, count) in walked) {
            val before = points.last().value
            add(from, before)
            add(to, before + count)
        }
        add(end, points.last().value)
        // The line stops where a gap begins, and goes on where it ends. Before one at the start, or after one at the end, nothing is known.
        val edges = gaps.flatMap { listOf(it.from, it.to) }.mapNotNull { between(points, it) }
        val known = (points + edges).filterNot { p -> gaps.any { it.from == start && p.at == start || it.to == end && p.at == end } }
        return StepsDay(date, known.sortedWith(compareBy({ it.at }, { it.value })), gaps, walked.sumOf { it.third })
    }

    fun night(morning: LocalDate, slept: List<Pair<OffsetDateTime, Instant>>) = Night(morning, slept.map { (from, to) ->
        val fell = ChronoUnit.SECONDS.between(morning.atStartOfDay(), from.toLocalDateTime()) / 3600.0
        fell..fell + Duration.between(from.toInstant(), to).toSeconds() / 3600.0
    }, HomeRules.minutes(slept))

    // What is drawn ------------------------------------------------------------------

    /** [readings]: from [GAP] before [from]. [now]: whether the chart ends at this moment. */
    fun glucose(readings: List<Glucose>, from: Instant, to: Instant, now: Boolean, zone: ZoneId): LineChart {
        val line = readings.filter { it.time <= to }.sortedBy { it.time }.map { Reading(it.time, it.mgDl) }
        val seen = line.filter { it.at >= from }.map { it.value }
        val hours = Duration.between(from, to).toHours().toInt()
        return LineChart(from, to, minOf(50.0, (seen.minOrNull() ?: 50.0) - 5), maxOf(180.0, (seen.maxOrNull() ?: 180.0) + 10), line,
            gaps(line.map { it.at }, from, to), band = GLUCOSE_RANGE, ticks = hours(from, to, maxOf(2, hours / 4), zone), isLate = now && seen.isNotEmpty())
    }

    fun heart(readings: List<Reading>, from: Instant, to: Instant, resting: Double?, zone: ZoneId): LineChart {
        val seen = readings.filter { it.at >= from }.map { it.value } + listOfNotNull(resting)
        return LineChart(from, to, minOf(45.0, (seen.minOrNull() ?: 45.0) - 5), maxOf(125.0, (seen.maxOrNull() ?: 125.0) + 5), readings,
            gaps(readings.map { it.at }, from, to), level = resting, ticks = hours(from, to, 6, zone))
    }

    fun steps(day: StepsDay, usual: UsualSteps?, zone: ZoneId): LineChart {
        val (from, to) = listOf(day.date, day.date.plusDays(1)).map { it.atStartOfDay(zone).toInstant() }
        val most = maxOf(day.total ?: 0, usual?.count ?: 0, 100)
        return LineChart(from, to, 0.0, most * 1.12, day.points, day.gaps, usual = usual?.on(day.date, zone).orEmpty(),
            ticks = hours(from, to, 6, zone).filter { it.at > from && it.at < to }, climbs = true,
            // Of today, what is still to come has no steps to read.
            until = listOfNotNull(day.points.lastOrNull()?.at, day.gaps.lastOrNull()?.to).maxOrNull() ?: to)
    }

    /** [days]: the last [WEEK] before today, oldest first. */
    fun stepsWeek(days: List<Pair<LocalDate, Long?>>, usual: Usual?): BarChart {
        val usuals = days.map { (date) -> usual?.steps?.get(date)?.count }
        val most = (days.map { it.second } + usuals).maxOf { it ?: 0 }.coerceAtLeast(100)
        return BarChart(days.zip(usuals) { (date, steps), like ->
            Bar(short(date), if (steps == null) emptyList() else listOf(0.0..steps.toDouble()), steps?.let { "%,d".format(Locale.ENGLISH, it) }, like?.toDouble())
        }, 0.0, most * 1.02)
    }

    /** [days]: likewise. */
    fun resting(days: List<Pair<LocalDate, Double?>>, usual: IntRange?, zone: ZoneId): LineChart {
        val noon = { date: LocalDate -> date.atTime(LocalTime.NOON).atZone(zone).toInstant() }
        val (from, to) = listOf(days.first().first, days.last().first.plusDays(1)).map { it.atStartOfDay(zone).toInstant() }
        val readings = days.mapNotNull { (date, bpm) -> bpm?.let { Reading(noon(date), it) } }
        val all = readings.map { it.value } + listOfNotNull(usual?.first?.toDouble(), usual?.last?.toDouble())
        val gaps = days.filter { it.second == null }.map { (date) -> Span(date.atStartOfDay(zone).toInstant(), date.plusDays(1).atStartOfDay(zone).toInstant()) }
        return LineChart(from, to, (all.minOrNull() ?: 60.0) - 5, (all.maxOrNull() ?: 70.0) + 5, readings, gaps, "?",
            usual?.let { it.first.toDouble()..it.last.toDouble() }, ticks = days.map { (date) -> Mark(noon(date), short(date)) }, dots = true)
    }

    /** The last [WEEK] nights, by the evening they began. Later is lower. */
    fun sleep(nights: List<Pair<LocalDate, Night?>>): BarChart {
        val pieces = nights.flatMap { it.second?.pieces.orEmpty() }
        val top = minOf(-3.0, floor(pieces.minOfOrNull { it.start } ?: -3.0))
        val bottom = maxOf(7.0, ceil(pieces.maxOfOrNull { it.endInclusive } ?: 7.0))
        return BarChart(nights.map { (morning, night) ->
            Bar(short(morning.minusDays(1)), night?.pieces.orEmpty().map { -it.endInclusive..-it.start },
                night?.let { "%dh%02d".format(Locale.ENGLISH, it.minutes / 60, it.minutes % 60) })
        }, -bottom, -top, lines = listOf(0.0, -6.0))
    }

    /** The newest weight of each day of the last [MONTHS] months, in kg; null without any. */
    fun weight(weights: List<Weight>, now: Instant, zone: ZoneId): LineChart? {
        val today = now.atZone(zone).toLocalDate()
        val from = today.minusMonths(MONTHS).atStartOfDay(zone).toInstant()
        val readings = weights.sortedBy { it.time.toInstant() }.associate { it.time.atZoneSameInstant(zone).toLocalDate() to Reading(it.time.toInstant(), it.weightKg) }
            .values.filter { it.at >= from && it.at <= now }
        if (readings.isEmpty()) return null
        val low = readings.minOf { it.value }
        val high = readings.maxOf { it.value }
        val room = maxOf(0.5, (high - low) * 0.15)
        val months = (0..MONTHS).map { today.withDayOfMonth(1).minusMonths(MONTHS - it) }.filter { it.atStartOfDay(zone).toInstant() > from }
        return LineChart(from, now, low - room, high + room, readings, gaps(readings.map { it.at }, from, now, WEIGHT_GAP),
            ticks = months.map { Mark(it.atStartOfDay(zone).toInstant(), it.month.getDisplayName(TextStyle.SHORT, Locale.ENGLISH)) },
            // More than one every few days would run into one another.
            dots = readings.size <= 30)
    }

    /** Every [each] hours of the clock. */
    private fun hours(from: Instant, to: Instant, each: Int, zone: ZoneId): List<Mark> =
        generateSequence(from.atZone(zone).truncatedTo(ChronoUnit.HOURS)) { it.plusHours(1) }.takeWhile { it.toInstant() <= to }
            .filter { it.toInstant() >= from && it.hour % each == 0 }.map { Mark(it.toInstant(), clock(it.toInstant(), zone)) }.toList()

    /** What a meal eaten at [at] is called: the meal time it was in, or within an hour of. */
    fun mealName(at: LocalTime, times: List<MealWindow>): String {
        fun away(w: MealWindow): Long {
            val length = Math.floorMod(ChronoUnit.MINUTES.between(w.start, w.end), DAY)
            val into = Math.floorMod(ChronoUnit.MINUTES.between(w.start, at), DAY)
            return if (into <= length) 0 else minOf(into - length, DAY - into)
        }
        return times.filter { away(it) <= 60 }.minByOrNull(::away)?.name?.replaceFirstChar { it.uppercase() } ?: "Meal"
    }

    private const val DAY = 24 * 60L

    // What is said -------------------------------------------------------------------

    /** "2:40 pm". */
    fun clock(at: Instant, zone: ZoneId): String = Words.clock(at.atZone(zone).toOffsetDateTime())

    private fun short(date: LocalDate) = date.dayOfWeek.getDisplayName(TextStyle.SHORT, Locale.ENGLISH)
    fun weekday(date: LocalDate): String = date.dayOfWeek.getDisplayName(TextStyle.FULL, Locale.ENGLISH)

    /** Over a chart of a day in the last week: "Today", "Yesterday", "Wednesday". */
    fun title(date: LocalDate, today: LocalDate): String = when (date) {
        today -> "Today"
        today.minusDays(1) -> "Yesterday"
        else -> weekday(date)
    }

    /** "today", "yesterday", "on 4 January". */
    fun day(date: LocalDate, today: LocalDate): String = when (date) {
        today -> "today"
        today.minusDays(1) -> "yesterday"
        else -> "on " + date.format(DateTimeFormatter.ofPattern("d MMMM", Locale.ENGLISH))
    }

    /** "at 11:40 am" today, "yesterday at 11:40 pm". */
    fun since(at: Instant, now: Instant, zone: ZoneId): String {
        val (date, today) = listOf(at, now).map { it.atZone(zone).toLocalDate() }
        return (if (date == today) "" else "${day(date, today)} ") + "at ${clock(at, zone)}"
    }

    /**
     * When the marker is at [at], under a [chart] whose title names only the day it ends on: "at 9 pm" on that day, and "yesterday at 9 pm"
     * where the chart began the day before.
     */
    fun markerAt(at: Instant, chart: LineChart, today: LocalDate, zone: ZoneId): String {
        val (date, titled) = listOf(at, chart.to).map { it.atZone(zone).toLocalDate() }
        return (if (date == titled) "" else "${named(date, today)} ") + "at ${clock(at, zone)}"
    }

    /** [title] inside a sentence. */
    private fun named(date: LocalDate, today: LocalDate): String = title(date, today).let { if (date >= today.minusDays(1)) it.lowercase() else it }

    fun beats(bpm: Double): String = Math.round(bpm).toString()

    /** Under a day's steps: what the dashed line is. Null without one. */
    fun usualSaid(usual: UsualSteps?, date: LocalDate): String? = when {
        usual == null -> null
        usual.sameWeekday -> "Dashed: a usual ${weekday(date)}"
        else -> "Dashed: a usual day, counting all weekdays"
    }

    /** As the screens round what is usual. */
    fun roughly(steps: Double): String = "%,d".format(Locale.ENGLISH, Math.round(steps / 10) * 10)

    // For a screen reader. The same facts as the chart shows, in the order a person would look for them.

    fun glucoseWords(chart: LineChart, today: LocalDate, zone: ZoneId): String = sentences(
        "Glucose ${fromTo(chart, today, zone)}" + range(chart) { "${Labels.glucose(it)} mg/dL" },
        chart.marks.ifEmpty { null }?.joinToString(", ", "Meals: ") { "${it.word} at ${clock(it.at, zone)}" }, gapWords(chart, zone))

    fun heartWords(chart: LineChart, today: LocalDate, zone: ZoneId): String = sentences(
        "Heart rate ${fromTo(chart, today, zone)}" + range(chart) { "${beats(it)} beats a minute" },
        chart.level?.let { "Resting: ${beats(it)}" }, gapWords(chart, zone))

    fun stepsWords(day: StepsDay, usual: UsualSteps?, today: LocalDate, zone: ZoneId): String {
        val until = day.points.lastOrNull()?.at
        // Of a day that isn't over, or that ends in a gap, only until the last that is known.
        val soFar = until != null && until < day.date.plusDays(1).atStartOfDay(zone).toInstant()
        val then = if (soFar) between(usual?.on(day.date, zone).orEmpty(), until!!)?.value else null
        return sentences(
            "Steps ${day(day.date, today)}: " + (day.total?.let { "%,d".format(Locale.ENGLISH, it) } ?: "none recorded") + if (soFar) " by ${clock(until!!, zone)}" else "",
            then?.let { "Usually ${roughly(it)} by then" }, usual?.let { "Usually ${roughly(it.count.toDouble())} in the whole day" },
            day.gaps.takeIf { day.total != null }?.let { gapWords(it, zone) })
    }

    fun stepsWeekWords(days: List<Pair<LocalDate, Long?>>, usual: Usual?, today: LocalDate): String = "Steps a day. " + days.joinToString(" ") { (date, steps) ->
        "${title(date, today)}: ${steps?.let { "%,d".format(Locale.ENGLISH, it) } ?: "no readings"}" +
            (usual?.steps?.get(date)?.let { ", usually ${roughly(it.count.toDouble())}" } ?: "") + "."
    }

    fun restingWords(days: List<Pair<LocalDate, Double?>>, usual: IntRange?, today: LocalDate): String = "Resting heart rate. " +
        days.joinToString(" ") { (date, bpm) -> "${title(date, today)}: ${bpm?.let(::beats) ?: "no reading"}." } +
        (usual?.let { " Usually ${it.first} to ${it.last}." } ?: "")

    fun sleepWords(nights: List<Pair<LocalDate, Night?>>, today: LocalDate): String = "Sleep. " + nights.joinToString(" ") { (morning, night) ->
        val name = if (morning == today) "Last night" else "${weekday(morning.minusDays(1))} night"
        if (night == null) "$name: no readings." else {
            val at = { hours: Double -> Words.clock(morning.atStartOfDay().plusMinutes(Math.round(hours * 60)).atOffset(ZoneOffset.UTC)) }
            "$name: from ${at(night.pieces.first().start)} to ${at(night.pieces.last().endInclusive)}, ${DayActivity.length(night.minutes)} of sleep."
        }
    }

    fun weightWords(chart: LineChart, now: Instant, zone: ZoneId): String {
        val said = { r: Reading -> "${WeightInput.pounds(r.value)} ${day(r.at.atZone(zone).toLocalDate(), now.atZone(zone).toLocalDate())}" }
        val first = chart.readings.first()
        val last = chart.readings.last()
        return if (first == last) "Weight: ${said(last)}." else sentences("Weight over 3 months: from ${said(first)} to ${said(last)}",
            "Lowest ${WeightInput.pounds(chart.readings.minOf { it.value })}, highest ${WeightInput.pounds(chart.readings.maxOf { it.value })}")
    }

    /** With the days, if there are two: "from yesterday 2:40 pm to today 2:40 pm". */
    private fun fromTo(chart: LineChart, today: LocalDate, zone: ZoneId): String {
        val dates = listOf(chart.from, chart.to).map { it.atZone(zone).toLocalDate() }
        val (from, to) = listOf(chart.from, chart.to).zip(dates) { at, date ->
            (if (dates[0] == dates[1]) "" else "${named(date, today)} ") + clock(at, zone)
        }
        return "from $from to $to"
    }

    private fun range(chart: LineChart, said: (Double) -> String): String {
        val seen = chart.inside.map { it.value }.ifEmpty { return "" }
        val (low, high) = said(seen.min()) to said(seen.max())
        return if (low == high) ": $low" else ": lowest $low, highest $high"
    }

    private fun gapWords(chart: LineChart, zone: ZoneId) = gapWords(chart.gaps, zone)

    private fun gapWords(gaps: List<Span>, zone: ZoneId): String? =
        gaps.ifEmpty { null }?.joinToString(", ", "No readings ") { "from ${clock(it.from, zone)} to ${clock(it.to, zone)}" }

    private fun sentences(vararg said: String?): String = said.filterNotNull().joinToString(" ") { "$it." }
}
