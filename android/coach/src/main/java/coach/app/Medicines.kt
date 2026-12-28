package coach.app

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import java.time.Instant
import java.time.LocalDate
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.format.TextStyle
import java.time.temporal.ChronoUnit
import java.util.Locale
import java.util.concurrent.TimeUnit
import kotlin.coroutines.cancellation.CancellationException
import org.json.JSONArray
import org.json.JSONObject

/** One planned taking of a medicine. [due] is on the owner's clock; [canAnswer]: it is due, or soon will be. */
data class Dose(val id: String, val name: String, val detail: String, val due: OffsetDateTime, val taken: Boolean, val canAnswer: Boolean) {
    /** "8 pm: Amlodipine", with the day when it isn't [today]. */
    fun title(today: LocalDate): String {
        val at = Words.clock(due)
        return when (ChronoUnit.DAYS.between(today, due.toLocalDate())) {
            0L -> "$at: $name"
            1L -> "Tomorrow, $at: $name"
            -1L -> "Yesterday, $at: $name"
            else -> "${due.dayOfWeek.getDisplayName(TextStyle.FULL, Locale.ENGLISH)}, $at: $name"
        }
    }
}

/** What Home shows about medicines: the [doses] waiting for an answer or just answered, and the [next] due, several at one time. */
data class MedicinesToday(val doses: List<Dose>, val next: List<Dose>) {
    companion object {
        val NONE = MedicinesToday(emptyList(), emptyList())

        /** `GET /medicines`, and what answering a dose answers. */
        fun parse(o: JSONObject) = MedicinesToday(doses(o.getJSONArray("doses")), doses(o.getJSONArray("next")))

        private fun doses(list: JSONArray) = (0 until list.length()).map { i ->
            list.getJSONObject(i).let {
                Dose(it.getString("id"), it.getString("name"), listOf(it.getString("strength"), it.getString("how_many")).filter(String::isNotEmpty).joinToString(", "),
                    OffsetDateTime.parse(it.getString("due")), it.optString("answer") == "taken", it.getBoolean("can_answer"))
            }
        }
    }
}

/** Someone the owner is a caregiver for needs checking on. [count]: how many doses it is about, sent back with how it went. */
data class CareAlert(val id: Long, val circle: Long, val who: String, val title: String, val doses: List<String>, val count: Int, val checking: Checking?) {
    /** Who said they'll find out, by the circle's name for them, unless it is [you]. */
    data class Checking(val you: Boolean, val name: String, val since: Instant)

    companion object {
        /** One of `GET /alerts`. */
        fun parse(o: JSONObject) = CareAlert(
            o.getLong("id"), o.getLong("circle"), o.getString("who"), o.getString("title"),
            o.getJSONArray("doses").let { d -> (0 until d.length()).map(d::getString) }, o.getInt("count"),
            o.optJSONObject("checking")?.let { Checking(it.getBoolean("you"), it.getString("name"), Instant.parse(it.getString("since"))) },
        )
    }
}

/** What a caregiver can answer to an alert. [wire] is the server's name for it. */
enum class CareAnswer(val wire: String) { CHECK("check"), TAKEN("taken"), NOT_TAKEN("not_taken"), CANT("cant") }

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
            alert.doses.forEach { Text("$it.") }
            val checking = alert.checking
            when {
                checking == null -> {
                    Text("It may have been taken without tapping the button. Nobody is checking yet.")
                    Button(onClick = { onAnswer(CareAnswer.CHECK) }, Modifier.fillMaxWidth().heightIn(min = 72.dp)) { Text("I'll check on ${alert.who}") }
                }
                checking.you -> {
                    Text("You're checking on ${alert.who}. The others can see that.")
                    Button(onClick = { onAnswer(CareAnswer.TAKEN) }, Modifier.fillMaxWidth()) { Text("They took it") }
                    OutlinedButton(onClick = { onAnswer(CareAnswer.NOT_TAKEN) }, Modifier.fillMaxWidth()) { Text("They didn't take it") }
                    OutlinedButton(onClick = { onAnswer(CareAnswer.CANT) }, Modifier.fillMaxWidth()) { Text("I can't check after all") }
                }
                else -> Text("${checking.name} is checking, since ${Words.clock(checking.since.atZone(zone).toOffsetDateTime())}. You'll be told how it went.")
            }
        }
    }
}

/** "Taken" on a medicine's notification: takes it down at once, and tells the server as soon as there is a connection. */
class DoseReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val dose = intent.getStringExtra(EXTRA_DOSE) ?: return
        CoachNotifications.doseAnswered(context, dose)
        val work = OneTimeWorkRequestBuilder<DoseWorker>()
            .setInputData(workDataOf(EXTRA_DOSE to dose))
            .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
            .setBackoffCriteria(BackoffPolicy.LINEAR, 30, TimeUnit.SECONDS)
            .build()
        WorkManager.getInstance(context).enqueueUniqueWork("dose:$dose", ExistingWorkPolicy.KEEP, work)
    }

    companion object {
        const val EXTRA_DOSE = "dose"
    }
}

/** Sends one "Taken", again and again until the server has it: lost, it would alert the caregivers for nothing. */
class DoseWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val settings = Settings(applicationContext)
        val dose = inputData.getString(DoseReceiver.EXTRA_DOSE)
        if (!settings.active || dose == null) return Result.failure()
        return try {
            CoachApi(settings.serverUrl!!, settings.appToken).answerDose(dose, taken = true)
            Result.success()
        } catch (e: CancellationException) {
            throw e
        } catch (e: NotPairedException) {
            Result.failure()
        } catch (e: ServerError) {
            // 404: the medicine was taken off the list meanwhile. A server that is starting is asked again.
            if (e.status < 500) Result.failure() else Result.retry()
        } catch (e: Exception) {
            Result.retry()
        }
    }
}
