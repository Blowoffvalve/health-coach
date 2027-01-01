package coach.app

import java.time.Instant
import java.time.LocalDate
import java.time.OffsetDateTime
import org.json.JSONArray
import org.json.JSONObject

/** One screen of a question. [ifNo]: what saying no means. [listsPeople]: who can see the data goes after the title. */
data class ConsentText(val title: String, val text: List<String>, val ifNo: String?, val listsPeople: Boolean)

/**
 * One kind of use the owner is asked about. [version] names the exact text of [screens]; [name] is what the choice is called
 * afterwards. [answer] is null until they are asked. The app can't work without a yes to a [required] one.
 */
data class ConsentQuestion(
    val about: String,
    val version: String,
    val name: String,
    val required: Boolean,
    val answer: Boolean?,
    val screens: List<ConsentText>,
)

/** Someone who can see the owner's data, by the owner's name for them. */
data class Caregiver(val name: String, val canChange: Boolean)

/** How long coach was turned off, and since when. */
data class DaysOff(val from: Instant, val minutes: Long) {
    /** "5 days", "3 hours". */
    val said: String get() = when {
        minutes < 1 -> "less than a minute"
        minutes < 60 -> count(minutes, "minute")
        minutes < 48 * 60 -> count(minutes / 60, "hour")
        else -> count(minutes / (24 * 60), "day")
    }

    private fun count(n: Long, unit: String) = "$n $unit" + if (n == 1L) "" else "s"
}

/** A part of the privacy notice. */
data class NoticePart(val heading: String, val text: List<String>, val points: List<String>)

/**
 * What the owner is asked before anything about them is stored, what they answered, and the privacy notice. The questions'
 * text is the server's, so the version stored with an answer is the one that was on screen.
 */
data class Consent(
    val agreed: Boolean,
    val questions: List<ConsentQuestion>,
    val people: List<Caregiver>,
    val notice: List<NoticePart>,
    /** The day the data is deleted, while the owner has coach turned off. */
    val deletedOn: LocalDate? = null,
    /** The time coach was off, until the owner has said whether to add what the phone still has from it. */
    val daysOff: DaysOff? = null,
    /** Whether medicines have a count from before coach was off, which may be wrong by now. */
    val recount: Boolean = false,
    /** Whose data it is: the same however often the owner pairs a phone, and never another owner's. */
    val circle: String? = null,
) {
    /** As the server sent it, to be read without a connection. */
    var raw: JSONObject? = null
        private set

    /** Every screen to go through at setup, in order, with its question. */
    val steps: List<Pair<ConsentQuestion, ConsentText>> get() = questions.flatMap { q -> q.screens.map { q to it } }

    /** A kind of use added since the owner agreed, to ask about once: it is off until they say yes. */
    val newUse: ConsentQuestion? get() = questions.firstOrNull { agreed && it.answer == null }

    val choices: List<ConsentQuestion> get() = questions.filter { !it.required }

    fun allows(about: String) = questions.any { it.about == about && it.answer == true }

    /** "Amara and Daniel can see it". */
    fun whoSees(): String = when (people.size) {
        0 -> "Nobody else can see it yet"
        1 -> "${people[0].name} can see it"
        else -> people.dropLast(1).joinToString(", ") { it.name } + " and ${people.last().name} can see it"
    }

    companion object {
        const val AI_PHOTOS = "ai_photos"

        fun parse(o: JSONObject) = Consent(
            agreed = o.getBoolean("agreed"),
            questions = o.getJSONArray("questions").map { q ->
                ConsentQuestion(
                    q.getString("about"), q.getString("version"), q.getString("name"), q.getBoolean("required"),
                    if (q.isNull("answer")) null else q.getBoolean("answer"),
                    q.getJSONArray("screens").map {
                        ConsentText(it.getString("title"), it.getJSONArray("text").strings(),
                            if (it.isNull("if_no")) null else it.getString("if_no"), it.getBoolean("lists_people"))
                    },
                )
            },
            people = o.getJSONArray("people").map { Caregiver(it.getString("name"), it.getBoolean("can_change")) },
            notice = o.getJSONArray("notice").map {
                NoticePart(it.getString("heading"), it.getJSONArray("text").strings(), it.getJSONArray("points").strings())
            },
            // None of these from a server older than this app.
            deletedOn = o.optJSONObject("turned_off")?.let { LocalDate.parse(it.getString("deleted_on")) },
            daysOff = o.optJSONObject("days_off")?.let { DaysOff(OffsetDateTime.parse(it.getString("from")).toInstant(), it.getLong("minutes")) },
            recount = o.optBoolean("recount"),
            circle = o.optString("circle").ifEmpty { null },
        ).also { it.raw = o }

        fun answersJson(answers: Map<ConsentQuestion, Boolean>, present: String?, shown: List<Caregiver>): JSONObject = JSONObject()
            .put("answers", JSONArray(answers.map { (q, agreed) ->
                JSONObject().put("about", q.about).put("version", q.version).put("agreed", agreed)
            }))
            .put("present", present ?: JSONObject.NULL)
            .put("people", JSONArray(shown.map { JSONObject().put("name", it.name).put("can_change", it.canChange) }))

        private fun <T> JSONArray.map(read: (JSONObject) -> T): List<T> = (0 until length()).map { read(getJSONObject(it)) }

        private fun JSONArray.strings(): List<String> = (0 until length()).map(::getString)
    }
}
