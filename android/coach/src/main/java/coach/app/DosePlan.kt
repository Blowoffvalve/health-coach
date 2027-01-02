package coach.app

import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import org.json.JSONArray
import org.json.JSONObject

/** The steps by which a dose's reminder gets harder to ignore (the server's `medicines.STEPS`). */
object Steps {
    const val HOME_SCREEN = 1
    const val LOCK_SCREEN = 2
    const val SOUND = 3
    const val SPOKEN = 4
}

/** Step [number] of a reminder starts [after] minutes. */
data class LadderStep(val number: Int, val after: Int)

/**
 * One time a day of a medicine: its reminder's [steps], when it counts as missed, and the sentences to pick from out loud. After its times
 * were changed, a new one has the first day it is [from], and an old one the last day it counts [until].
 */
data class PlannedTime(val time: LocalTime, val steps: List<LadderStep>, val missedAfter: Int, val say: List<String>, val from: LocalDate?, val until: LocalDate?) {
    fun isOn(day: LocalDate) = (from == null || day >= from) && (until == null || day <= until)
}

data class PlannedMedicine(val id: Long, val name: String, val strength: String, val howMany: String, val weekdays: String, val times: List<PlannedTime>) {
    val fullName: String get() = "$name $strength".trim()
    val detail: String get() = listOf(strength, howMany).filter(String::isNotEmpty).joinToString(", ")
}

/** A dose the server had on its list. [asked]: it still waits for an answer; without, nobody is to be reminded of it any more. */
data class KnownDose(val id: String, val due: Instant, val answer: String?, val answeredAt: Instant?, val asked: Boolean)

/**
 * All the phone needs to remind by itself (`POST /medicines/sync`). [doses] are those due up to [after], or answered early; the
 * later ones follow from the [medicines]' times, on the clock where the phone is. [measuring]: what the server says about blood pressure, and a silent watch.
 */
data class DosePlan(val name: String?, val showName: Boolean, val fullScreen: Boolean, val after: Instant, val medicines: List<PlannedMedicine>, val doses: List<KnownDose>,
    val measuring: MeasurePlan = MeasurePlan.NONE) {
    companion object {
        fun parse(o: JSONObject) = DosePlan(
            o.text("name"), o.getBoolean("show_name"),
            o.optBoolean("full_screen", true),  // a server from before this was a choice doesn't say
            Instant.parse(o.getString("after")),
            o.getJSONArray("medicines").objects().map { m ->
                PlannedMedicine(m.getLong("id"), m.getString("name"), m.getString("strength"), m.getString("how_many"), m.getString("weekdays"),
                    m.getJSONArray("times").objects().map { t ->
                        val steps = t.getJSONArray("steps")
                        val say = t.getJSONArray("say")
                        PlannedTime(LocalTime.parse(t.getString("time")),
                            (0 until steps.length()).map { i -> steps.getJSONArray(i).let { LadderStep(it.getInt(0), it.getInt(1)) } },
                            t.getInt("missed_after"), (0 until say.length()).map(say::getString),
                            t.text("from")?.let(LocalDate::parse), t.text("until")?.let(LocalDate::parse))
                    })
            },
            o.getJSONArray("doses").objects().map {
                KnownDose(it.getString("id"), Instant.parse(it.getString("due")), it.text("answer"), it.text("answered_at")?.let(Instant::parse), it.getBoolean("asked"))
            },
            MeasurePlan.parse(o.optJSONObject("measuring")),
        )
    }
}

private fun JSONArray.objects() = (0 until length()).map(::getJSONObject)
internal fun JSONObject.text(field: String) = if (isNull(field)) null else getString(field)

/** An answer given on this phone that the server doesn't have yet. [step]: how far the reminder had got, null before the first. */
data class HeldAnswer(val taken: Boolean, val at: Instant, val step: Int?)

/**
 * What this phone did about one dose. [due] stays what it was when its reminder began, whatever the clock or time zone does later.
 * [step]: how far the reminder got, 0 for not at all, and [told] what the server knows of that. [fired]: the minutes after which the
 * latest step started, -1 for none, so none starts twice.
 */
data class DoseRecord(val id: String, val due: Instant, val step: Int = 0, val told: Int = 0, val fired: Int = -1, val answer: HeldAnswer? = null) {
    fun json(): JSONObject = JSONObject().put("id", id).put("due", due.toString()).put("step", step).put("told", told).put("fired", fired)
        .apply { answer?.let { put("taken", it.taken).put("at", it.at.toString()).put("answer_step", it.step ?: 0) } }

    companion object {
        fun parse(o: JSONObject) = DoseRecord(o.getString("id"), Instant.parse(o.getString("due")), o.getInt("step"), o.getInt("told"), o.getInt("fired"),
            if (o.has("at")) HeldAnswer(o.getBoolean("taken"), Instant.parse(o.getString("at")), o.getInt("answer_step").takeIf { it > 0 }) else null)
    }
}

/** A dose being reminded of now. [isNew]: this step has just started, so it makes itself heard; without, it only stays there. */
data class Reminding(val dose: Dose, val medicine: PlannedMedicine, val step: Int, val say: List<String>, val isNew: Boolean, val nextRepeat: Int?)

/**
 * The doses with a notification of their own. Not those at the alarm while it is [ringing]: Android would put the two in one group, with
 * the alarm's buttons folded away in it. The alarm has them then.
 */
fun List<Reminding>.withNotification(ringing: Boolean): List<Reminding> = filter { it.step >= Steps.LOCK_SCREEN && !(ringing && it.step == Steps.SPOKEN) }

/**
 * Works out, from the [plan] and this phone's own [records], what is due, which step of its reminder has been reached, and when to look
 * again. No clock, storage or Android in here.
 */
class DoseClock(private val plan: DosePlan, private val records: Map<String, DoseRecord>, private val zone: ZoneId) {
    /** One dose with all that is known about it. */
    private class Planned(val id: String, val medicine: PlannedMedicine, val time: PlannedTime?, val due: Instant, val known: KnownDose?, val record: DoseRecord?) {
        val takenAt: Instant? = when {
            record?.answer != null -> record.answer.at.takeIf { record.answer.taken }
            known?.answer == "taken" -> known.answeredAt
            else -> null
        }
        /** Whether anyone waits for an answer: an undo this phone holds is newer than what the server said. */
        val isAsked: Boolean = record?.answer?.let { !it.taken } ?: (known?.asked ?: true)
        val isOpen: Boolean = if (record?.answer != null) !record.answer.taken else known?.answer == null

        /** Minutes since it was due. */
        fun since(now: Instant): Long = Math.floorDiv(Duration.between(due, now).seconds, 60L)

        /** Whether its reminder goes on. One that couldn't begin within [LATE] doesn't: "take it now" may be wrong by then. */
        fun isReminding(now: Instant): Boolean = time != null && isOpen && isAsked && since(now).let { min ->
            min in 0 until time.missedAfter && ((record?.step ?: 0) > 0 || min < LATE)
        }
    }

    private fun id(medicine: PlannedMedicine, day: LocalDate, time: LocalTime) = "${medicine.id}-${STAMP.format(day.atTime(time))}"

    /** Every dose due from the plan's start, or known, up to [until]. */
    private fun planned(until: Instant): List<Planned> {
        val byId = LinkedHashMap<String, Planned>()
        for (known in plan.doses) {
            val medicine = plan.medicines.find { "${it.id}" == known.id.substringBefore("-") } ?: continue
            byId[known.id] = planned(known.id, medicine, known.due, known)
        }
        val from = plan.after.atZone(zone).toLocalDate().minusDays(1)
        val last = until.atZone(zone).toLocalDate()
        // A phone that was off for months doesn't need the doses of all of them.
        var day = maxOf(from, last.minusDays(20))
        while (day <= last) {
            for (medicine in plan.medicines) if ('0' + day.dayOfWeek.value in medicine.weekdays) for (time in medicine.times) if (time.isOn(day)) {
                val due = day.atTime(time.time).atZone(zone).toInstant()
                val id = id(medicine, day, time.time)
                if (id !in byId && due > plan.after && due <= until) byId[id] = planned(id, medicine, due, null)
            }
            day = day.plusDays(1)
        }
        return byId.values.sortedWith(compareBy({ it.due }, { it.medicine.id }))
    }

    private fun planned(id: String, medicine: PlannedMedicine, due: Instant, known: KnownDose?): Planned {
        val time = LocalTime.parse(id.takeLast(4), DateTimeFormatter.ofPattern("HHmm"))
        return Planned(id, medicine, medicine.times.find { it.time == time }, known?.due ?: records[id]?.due ?: due, known, records[id])
    }

    private fun Planned.shown(now: Instant) = Dose(id, medicine.name, medicine.detail, due.atZone(zone).toOffsetDateTime(), takenAt != null, due <= now + EARLY,
        medicine.fullName, medicine.howMany)

    /** What Home and the home screen show: the doses waiting for an answer or just taken, and the next ones due. */
    fun today(now: Instant): MedicinesToday {
        val all = planned(now + Duration.ofDays(8))
        val doses = all.filter { d -> d.due <= now && d.due > now - ASKED_FOR && (d.isOpen || d.takenAt?.let { it > now - UNDO_FOR } == true) ||
            d.due > now && d.takenAt?.let { it > now - UNDO_FOR } == true }
        val next = all.filter { it.due > now && it.isOpen }
        return MedicinesToday(doses.map { it.shown(now) }, next.filter { it.due == next.first().due }.map { it.shown(now) })
    }

    /** The doses being reminded of. */
    fun reminding(now: Instant): List<Reminding> = planned(now).filter { it.isReminding(now) }.map { d ->
        val steps = d.time!!.steps
        val reached = steps.last { it.after <= d.since(now) }
        Reminding(d.shown(now), d.medicine, reached.number, d.time.say,
            // Also a later step at the same minute: the times can be changed while a dose is due.
            reached.after > (d.record?.fired ?: -1) || reached.number > (d.record?.step ?: 0),
            steps.find { it.after > reached.after }?.let { it.after - reached.after })
    }

    /** The records once what [reminding] says has been done. */
    fun fired(now: Instant): Map<String, DoseRecord> = records + planned(now).filter { it.isReminding(now) }.associate { d ->
        val reached = d.time!!.steps.last { it.after <= d.since(now) }
        val before = d.record ?: DoseRecord(d.id, d.due)
        d.id to before.copy(step = maxOf(before.step, reached.number), fired = maxOf(before.fired, reached.after))
    }

    /** When something changes next by itself, and whether that is a reminder: a step, or a dose having had its time. */
    fun next(now: Instant): Pair<Instant, Boolean>? {
        val events = planned(now + Duration.ofDays(8)).filter { it.time != null && it.isOpen && it.isAsked }.flatMap { d ->
            val at = { minutes: Int -> d.due + Duration.ofMinutes(minutes.toLong()) }
            if (d.due <= now && !d.isReminding(now) && (d.record?.step ?: 0) == 0) return@flatMap emptyList()
            d.time!!.steps.map { at(it.after) to true } + (at(d.time.missedAfter) to false) + (at(d.time.missedAfter) + SETTLE to false)
        }
        return events.filter { it.first > now }.minByOrNull { it.first }
    }

    /** Whether a dose has had its time since the server last heard from this phone (at [synced]): until it does, it can't tell anyone. */
    fun hasEnded(now: Instant, synced: Instant?): Boolean = planned(now).any { d ->
        d.time != null && d.isOpen && d.isAsked && (d.record?.step ?: 0) > 0 &&
            (d.due + Duration.ofMinutes(d.time.missedAfter.toLong()) + SETTLE).let { it <= now && (synced == null || synced < it) }
    }

    /** The owner's answer to dose [id], also one that is due soon; null if the phone knows no such dose. */
    fun answered(id: String, taken: Boolean, now: Instant): Map<String, DoseRecord>? {
        val dose = planned(now + EARLY).find { it.id == id } ?: return null
        val record = dose.record ?: DoseRecord(id, dose.due)
        return records + (id to record.copy(answer = HeldAnswer(taken, now, record.step.takeIf { it > 0 })))
    }

    companion object {
        /** As on the server: how early a dose can be answered, how long it is asked about, and how long "taken" can be undone. */
        private val EARLY: Duration = Duration.ofHours(4)
        private val ASKED_FOR: Duration = Duration.ofHours(12)
        private val UNDO_FOR: Duration = Duration.ofHours(1)
        private const val LATE = 60L
        private val STAMP = DateTimeFormatter.ofPattern("yyyyMMddHHmm")

        /** The server looks once a minute: told a little later, it can decide at once. */
        private val SETTLE: Duration = Duration.ofSeconds(90)
    }
}

/** What this phone tells the server about [records] and [skips], and what is left of them once it has. */
object DoseReport {
    fun json(records: Collection<DoseRecord>, zone: ZoneId, skips: Map<String, Boolean> = emptyMap()): JSONObject = JSONObject().put("zone", zone.id)
        .put("skipped", Skips.json(skips))
        // The kinds of reminder this version shows besides those about blood pressure.
        .put("shows", JSONArray().put("device"))
        .put("answers", JSONArray(records.mapNotNull { r -> r.answer?.let { a ->
            JSONObject().put("dose", r.id).put("taken", a.taken).put("at", a.at.toString()).put("step", a.step ?: JSONObject.NULL)
        } }))
        .put("reached", JSONArray(records.filter { it.step > it.told }.map { JSONObject().put("dose", it.id).put("step", it.step) }))

    /** [now] after [sent] arrived: an answer changed meanwhile stays, to be sent. Old ones go. */
    fun arrived(now: Map<String, DoseRecord>, sent: Map<String, DoseRecord>, at: Instant): Map<String, DoseRecord> = now.mapValues { (id, r) ->
        val was = sent[id] ?: return@mapValues r
        r.copy(told = maxOf(r.told, was.step), answer = r.answer.takeIf { it != was.answer })
    }.filterValues { it.answer != null || it.due > at - Duration.ofDays(3) }
}

/** What the phone says and shows, in words. */
object ReminderWords {
    /** "Rose, it's time for…": the sentence never has the name in it, as whoever wrote it wasn't told. */
    fun spoken(name: String?, sentence: String, medicine: String): String =
        if (name == null) sentence else "$name, " + if (sentence.startsWith(medicine)) sentence else sentence.replaceFirstChar(Char::lowercase)

    /** What the home and lock screens say of [doses] without naming them. */
    fun hidden(doses: Int) = if (doses == 1) "1 thing to do" else "$doses things to do"

    /** The alarm's second button: [nextRepeat] is how many minutes after this time it rings again, null if it doesn't. */
    fun notNow(nextRepeat: Int?) = if (nextRepeat == null) "Not now" else "Not now: ask me in $nextRepeat minutes"

    /** The alarm's title. */
    fun timeFor(doses: List<Reminding>): String = when {
        doses.size > 1 -> "Time for your medicines"
        doses.single().medicine.howMany.endsWith("tablet") -> "Time for your tablet"
        doses.single().medicine.howMany.endsWith("tablets") -> "Time for your tablets"
        else -> "Time for your medicine"
    }

    /** What the home screen shows: a title, a line under it, and which dose or [measure] the buttons are about. */
    data class OnHomeScreen(val title: String, val detail: String, val dose: Dose?, val measure: MeasureReminder? = null)

    /**
     * A dose to take comes first, then something to measure, then what was just done, then what is next, with its time first as it isn't to be taken yet.
     * [hasMedicines]: there are any at all.
     */
    fun homeScreen(now: MedicinesToday, reminding: Set<String>, showName: Boolean, today: LocalDate, measuring: List<MeasureReminder> = emptyList(),
        hasMedicines: Boolean = true): OnHomeScreen {
        val measure = measuring.sortedBy { it.state }.firstOrNull()
        val toMeasure = measuring.count { it.state == MeasureReminder.State.OPEN }
        val open = now.doses.filter { !it.taken }.sortedByDescending { it.id in reminding }
        val next = now.next.firstOrNull()
        if (open.isNotEmpty()) {
            val dose = open.first()
            if (!showName) return OnHomeScreen(hidden(open.size + toMeasure), "", dose)
            val whenAndHowMany = listOf(dose.whenDue(today), dose.howMany).filter { it.isNotEmpty() }.joinToString(", ")
            return OnHomeScreen(dose.fullName, listOfNotNull(whenAndHowMany, "${open.size + toMeasure - 1} more after this".takeIf { open.size + toMeasure > 1 }).joinToString(". "), dose)
        }
        if (measure != null && toMeasure > 0) return if (showName || measure.plain && toMeasure == 1) OnHomeScreen(measure.title, measure.detail, null, measure) else OnHomeScreen(hidden(toMeasure), "", null, measure)
        val upNext = next?.let { "Next: " + if (showName) it.title(today) else it.whenDue(today) }
        val taken = now.doses.lastOrNull { it.taken }
        if (taken != null) return OnHomeScreen(if (showName) "${taken.name} taken" else "Done", upNext.orEmpty(), taken)
        if (measure != null) return OnHomeScreen(if (showName || measure.state == MeasureReminder.State.SKIPPED) measure.title else "Done", measure.detail, null, measure)
        if (next != null) return OnHomeScreen(if (showName) next.title(today) else "Nothing to do now", if (showName) next.detail else upNext.orEmpty(), null)
        return OnHomeScreen(if (hasMedicines) "No medicines to take" else "Nothing to do now", "", null)
    }
}
