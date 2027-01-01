package coach.app

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import java.time.Instant
import java.time.LocalDate
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.format.TextStyle
import java.time.temporal.ChronoUnit
import java.util.Locale
import org.json.JSONObject

/** One planned taking of a medicine. [due] is on the owner's clock; [canAnswer]: it is due, or soon will be. */
data class Dose(val id: String, val name: String, val detail: String, val due: OffsetDateTime, val taken: Boolean, val canAnswer: Boolean) {
    /** "8 pm: Amlodipine", with the day when it isn't [today]. */
    fun title(today: LocalDate): String = "${whenDue(today)}: $name"

    /** "8 pm", with the day when it isn't [today]. */
    fun whenDue(today: LocalDate): String {
        val at = Words.clock(due)
        return when (ChronoUnit.DAYS.between(today, due.toLocalDate())) {
            0L -> at
            1L -> "Tomorrow, $at"
            -1L -> "Yesterday, $at"
            else -> "${due.dayOfWeek.getDisplayName(TextStyle.FULL, Locale.ENGLISH)}, $at"
        }
    }
}

/** What Home shows about medicines: the [doses] waiting for an answer or just answered, and the [next] due, several at one time. */
data class MedicinesToday(val doses: List<Dose>, val next: List<Dose>) {
    companion object {
        val NONE = MedicinesToday(emptyList(), emptyList())
    }
}

/** Someone the owner is a caregiver for needs checking on. [count]: how many doses it is about, sent back with how it went. */
data class CareAlert(val id: Long, val circle: Long, val who: String, val title: String, val doses: List<String>, val count: Int, val checking: Checking?,
    /** That an answer may be waiting on the owner's phone, if it hasn't been in touch for a while. */
    val silent: String? = null,
    /** Nobody has seen a sign that they are up yet; otherwise it is about missed doses. */
    val notUp: Boolean = false,
    /** What is known, in sentences. */
    val about: List<String> = emptyList(),
    /** Their blood pressure was very high. */
    val highPressure: Boolean = false,
    /** Their phone is offline ([OFFLINE]), or back ([BACK]). */
    val phone: String? = null) {

    /** How it can have gone, with what the button says. */
    val outcomes: List<Pair<CareAnswer, String>> get() =
        if (notUp) listOf(CareAnswer.UP to "$who is up now")
        else if (highPressure || phone == OFFLINE) listOf(CareAnswer.FINE to "$who is all right")
        else listOf(CareAnswer.TAKEN to "They took it", CareAnswer.NOT_TAKEN to "They didn't take it")

    /** Who said they'll find out, by the circle's name for them, unless it is [you]. */
    data class Checking(val you: Boolean, val name: String, val since: Instant,
        /** [since] on the clock of whom the alert is about, "9 pm where Ruth is"; null from a server older than this app. */
        val sinceSaid: String? = null) {

        /** That someone else is checking, or what they are doing ([does]). [zone]: the phone's, for want of [sinceSaid]. */
        fun said(zone: ZoneId, does: String = "is checking"): String = "$name $does, since ${sinceSaid ?: Words.clock(since.atZone(zone).toOffsetDateTime())}. You'll be told how it went."
    }

    companion object {
        // The server's names for these kinds.
        const val OFFLINE = "phone_offline"
        const val BACK = "phone_back"

        /** The saved `GET /alerts` once the owner has given [answer] to [alert], until the server says how it is now. */
        fun answered(saved: JSONObject, alert: CareAlert, answer: CareAnswer, now: Instant): JSONObject = saved.each("alerts") { o ->
            if (o.getLong("id") != alert.id || o.getLong("circle") != alert.circle) o else when (answer) {
                CareAnswer.CHECK -> o.put("checking", JSONObject().put("you", true).put("name", "").put("since", now.toString()))
                CareAnswer.CANT -> o.put("checking", JSONObject.NULL)
                else -> null
            }
        }

        /** One of `GET /alerts`. */
        fun parse(o: JSONObject) = CareAlert(
            o.getLong("id"), o.getLong("circle"), o.getString("who"), o.getString("title"),
            o.getJSONArray("doses").let { d -> (0 until d.length()).map(d::getString) }, o.getInt("count"),
            o.optJSONObject("checking")?.let { Checking(it.getBoolean("you"), it.getString("name"), Instant.parse(it.getString("since")), it.optString("since_said").ifEmpty { null }) },
            o.optString("silent").takeIf { it.isNotEmpty() && !o.isNull("silent") },
            o.optString("kind") == "not_up",
            // `lines` goes with `since_said`: `about` says that the time below is the reader's. Either is absent from an older server.
            (o.optJSONArray("lines") ?: o.optJSONArray("about"))?.let { a -> (0 until a.length()).map(a::getString) }.orEmpty(),
            o.optString("kind") == "high_pressure",
            o.optString("kind").takeIf { it == OFFLINE || it == BACK },
        )
    }
}

/** What a caregiver can answer to an alert. [wire] is the server's name for it. */
enum class CareAnswer(val wire: String) { CHECK("check"), TAKEN("taken"), NOT_TAKEN("not_taken"), UP("up"), FINE("fine"), CANT("cant"), SEEN("seen") }

object Words {
    /** "8 pm", "8:30 am". */
    fun clock(at: OffsetDateTime): String =
        at.format(DateTimeFormatter.ofPattern(if (at.minute == 0) "h a" else "h:mm a", Locale.ENGLISH)).lowercase()
}

/** The doses due, each with one big button, then what is next. */
@Composable
fun MedicinesDue(medicines: MedicinesToday, today: LocalDate, onAnswer: (Dose, taken: Boolean) -> Unit) {
    for (dose in medicines.doses) Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), Arrangement.spacedBy(8.dp)) {
            Text(if (dose.taken) "${dose.name} taken" else dose.title(today), style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold)
            if (dose.detail.isNotEmpty()) Text(dose.detail)
            if (dose.taken) OutlinedButton(onClick = { onAnswer(dose, false) }) { Text("Undo") }
            else Button(onClick = { onAnswer(dose, true) }, Modifier.fillMaxWidth().heightIn(min = 72.dp)) {
                Text("Taken", style = MaterialTheme.typography.titleLarge)
            }
        }
    }
    if (medicines.next.isNotEmpty()) {
        Text("Next medicine", style = MaterialTheme.typography.titleMedium)
        for (dose in medicines.next) {
            Text(dose.title(today) + if (dose.detail.isEmpty()) "" else ", ${dose.detail}")
            if (dose.canAnswer) OutlinedButton(onClick = { onAnswer(dose, true) }) { Text("I've taken ${dose.name} already") }
        }
    }
}

/** Someone else needs the owner: above their own reminders. */
@Composable
fun CareAlertCard(alert: CareAlert, zone: ZoneId, onAnswer: (CareAnswer) -> Unit) {
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), Arrangement.spacedBy(8.dp)) {
            Text("About ${alert.who}", fontWeight = FontWeight.SemiBold)
            Text(alert.title, style = MaterialTheme.typography.titleLarge)
            if (alert.about.isNotEmpty()) alert.about.forEach { Text(it) } else {
                alert.doses.forEach { Text("$it.") }
                alert.silent?.let { Text(it) }
            }
            val checking = alert.checking
            when {
                alert.phone == CareAlert.BACK -> OutlinedButton(onClick = { onAnswer(CareAnswer.SEEN) }, Modifier.fillMaxWidth()) { Text("OK") }
                alert.phone == CareAlert.OFFLINE && checking == null -> {
                    Text("Nobody is reaching out yet.")
                    Button(onClick = { onAnswer(CareAnswer.CHECK) }, Modifier.fillMaxWidth().heightIn(min = 72.dp)) { Text("I'll reach out to ${alert.who}") }
                }
                checking == null -> {
                    Text("Nobody is checking yet.")
                    Button(onClick = { onAnswer(CareAnswer.CHECK) }, Modifier.fillMaxWidth().heightIn(min = 72.dp)) {
                        Text(if (alert.notUp) "I'll check if ${alert.who} is up" else if (alert.highPressure) "I'll check on ${alert.who}" else "I'll check on the medicine")
                    }
                    Text("Already know?")
                    alert.outcomes.forEach { (answer, said) -> OutlinedButton(onClick = { onAnswer(answer) }, Modifier.fillMaxWidth()) { Text(said) } }
                }
                checking.you -> {
                    Text(if (alert.phone == null) "You're checking on this. The others can see that." else "You're reaching out to ${alert.who}. The others can see that.")
                    alert.outcomes.forEachIndexed { i, (answer, said) ->
                        if (i == 0) Button(onClick = { onAnswer(answer) }, Modifier.fillMaxWidth()) { Text(said) }
                        else OutlinedButton(onClick = { onAnswer(answer) }, Modifier.fillMaxWidth()) { Text(said) }
                    }
                    OutlinedButton(onClick = { onAnswer(CareAnswer.CANT) }, Modifier.fillMaxWidth()) { Text(if (alert.phone == null) "I can't check after all" else "I can't after all") }
                }
                else -> Text(checking.said(zone, if (alert.phone == null) "is checking" else "is reaching out to ${alert.who}"))
            }
        }
    }
}
