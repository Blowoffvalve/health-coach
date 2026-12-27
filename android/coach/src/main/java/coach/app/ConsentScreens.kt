package coach.app

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.material3.Button
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch

private const val PRESENT_MAX = 100  // the server's limit

internal val wide = Modifier.fillMaxWidth().heightIn(min = 56.dp)

/**
 * The questions, one screen at a time, read aloud with the owner on the setup call. The answers stay on the phone until "I
 * agree" sends them together; a no to a required one ends it there, with nothing sent. [toTop] scrolls the page back up for
 * each screen. [onReload]: the questions changed meanwhile, so they are asked again as they are now.
 */
@Composable
fun ConsentScreen(
    api: CoachApi,
    consent: Consent,
    onUnpaired: () -> Unit,
    toTop: suspend () -> Unit,
    onReload: () -> Unit,
    onAgreed: (Consent) -> Unit,
) {
    val scope = rememberCoroutineScope()
    val steps = consent.steps
    var step by rememberSaveable { mutableStateOf(0) }
    // The choices said yes to, by what they are about; anything else passed so far was a no.
    var yes by rememberSaveable { mutableStateOf(listOf<String>()) }
    var refused by rememberSaveable { mutableStateOf(false) }
    var reading by rememberSaveable { mutableStateOf(false) }
    var present by rememberSaveable { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(step, refused, reading) { toTop() }
    BackHandler(enabled = reading || refused || step > 0) {
        if (reading) reading = false else if (refused) refused = false else step--
    }

    if (reading) {
        NoticeScreen(consent, onDone = { reading = false })
        return
    }
    if (refused) {
        Text("That's all right", style = MaterialTheme.typography.headlineSmall)
        Text("The app can't work without this, so it will stay switched off. Nothing about you has been kept.")
        Text("If you change your mind, open the app again.")
        OutlinedButton(onClick = { refused = false }, wide) { Text("Go back to the question") }
        return
    }
    if (step > 0) TextButton(onClick = { step-- }) { Text("‹ Back") }
    val which = "Step ${step + 1} of ${steps.size + 1}"
    if (step < steps.size) {
        val (question, screen) = steps[step]
        Text(if (question.required) which else "$which · your choice", style = MaterialTheme.typography.bodyMedium)
        Asked(consent, screen)
        fun answer(agreed: Boolean) {
            yes = if (agreed) (yes + question.about).distinct() else yes - question.about
            step++
        }
        if (question.required) {
            Button(onClick = { answer(true) }, wide) { Text(if (screen.listsPeople && consent.people.isNotEmpty()) "Yes, they can see it" else "Yes, that's fine") }
            OutlinedButton(onClick = { refused = true }, wide) { Text("No") }
        } else {
            YesOrNo(enabled = true, onAnswer = ::answer)
        }
        return
    }

    Text(which, style = MaterialTheme.typography.bodyMedium)
    Text("Is this right?", style = MaterialTheme.typography.headlineSmall)
    Text("✓  Your data is kept in the cloud")
    Text("✓  ${consent.whoSees()}")
    consent.choices.forEach { Text(if (it.about in yes) "✓  ${it.name}: yes" else "✕  ${it.name}: no") }
    OutlinedTextField(present, { present = it.take(PRESENT_MAX) }, Modifier.fillMaxWidth(), singleLine = true,
        label = { Text("Who is with you right now?") }, supportingText = { Text("A name, or “nobody”") })
    TextButton(onClick = { reading = true }) { Text("Read the privacy notice") }
    Button(enabled = !busy && present.isNotBlank(), onClick = {
        busy = true
        error = null
        scope.launch {
            attempt(onUnpaired) { api.answerConsent(consent.questions.associateWith { it.about in yes }, present.trim(), consent.people) }
                .onSuccess { onAgreed(it) }
                .onFailure {
                    if (it is ServerError && it.status == 409) { step = 0; onReload() }
                    else if (it !is NotPairedException) error = "Couldn't send your answers: ${it.reason()}. Try again."
                }
            busy = false
        }
    }, modifier = wide) { Text("I agree") }
    error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
    Text("You can change your mind later, under Privacy.", style = MaterialTheme.typography.bodySmall)
}

/**
 * A kind of use added after the owner agreed: asked once, on its own, and off unless they say yes. If the answer can't be
 * sent, [onLater] goes on without one: it is asked again the next time the app opens.
 */
@Composable
fun NewUseScreen(api: CoachApi, consent: Consent, question: ConsentQuestion, onUnpaired: () -> Unit, onAnswered: (Consent) -> Unit, onLater: () -> Unit) {
    Text("New", style = MaterialTheme.typography.bodyMedium)
    QuestionAlone(api, consent, question, onUnpaired, onLater, onAnswered)
    Text("It stays off unless you say yes.")
}

/** The owner's choices, each to be changed at any time, what they agreed to, and the notice. */
@Composable
fun PrivacyScreen(api: CoachApi, consent: Consent, onUnpaired: () -> Unit, onChanged: (Consent) -> Unit, onStopSharing: () -> Unit, onDone: () -> Unit) {
    val scope = rememberCoroutineScope()
    var reading by rememberSaveable { mutableStateOf(false) }
    // The choice being switched on: its question is read again first.
    var asking by rememberSaveable { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    BackHandler(enabled = reading || asking != null) { reading = false; asking = null }

    if (reading) {
        NoticeScreen(consent, onDone = { reading = false })
        return
    }
    consent.choices.firstOrNull { it.about == asking }?.let { question ->
        TextButton(onClick = { asking = null }) { Text("‹ Privacy") }
        QuestionAlone(api, consent, question, onUnpaired, onLater = null) { asking = null; onChanged(it) }
        return
    }
    Text("Privacy", style = MaterialTheme.typography.titleLarge)
    Text("Your choices", style = MaterialTheme.typography.titleMedium)
    consent.choices.forEach { choice ->
        val on = choice.answer == true
        Row(Modifier.fillMaxWidth().heightIn(min = 56.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(choice.name)
                Text(if (on) "On" else "Off", style = MaterialTheme.typography.bodyMedium)
            }
            OutlinedButton(enabled = !busy, onClick = {
                if (!on) { asking = choice.about; return@OutlinedButton }
                busy = true
                error = null
                scope.launch {
                    attempt(onUnpaired) { api.answerConsent(mapOf(choice to false)) }
                        .onSuccess { onChanged(it) }
                        .onFailure { if (it !is NotPairedException) error = "Couldn't turn it off: ${it.reason()}. It is still on." }
                    busy = false
                }
            }) { Text(if (on) "Turn off" else "Turn on") }
        }
        HorizontalDivider()
    }
    error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
    Text("What you agreed to", style = MaterialTheme.typography.titleMedium)
    consent.questions.filter { it.required }.forEach { Text("${it.name}.") }
    TextButton(onClick = { reading = true }) { Text("Read the privacy notice") }
    TextButton(onClick = onStopSharing) { Text("Stop sharing with someone") }
    OutlinedButton(onClick = onDone) { Text("Back") }
}

@Composable
private fun NoticeScreen(consent: Consent, onDone: () -> Unit) {
    TextButton(onClick = onDone) { Text("‹ Back") }
    Text("Privacy notice", style = MaterialTheme.typography.headlineSmall)
    consent.notice.forEach { part ->
        Text(part.heading, style = MaterialTheme.typography.titleMedium)
        part.text.forEach { Text(it) }
        part.points.forEach { Text("•  $it") }
    }
}

/** One question on its own, sent as soon as it is answered. */
@Composable
private fun QuestionAlone(api: CoachApi, consent: Consent, question: ConsentQuestion, onUnpaired: () -> Unit, onLater: (() -> Unit)?, onAnswered: (Consent) -> Unit) {
    val scope = rememberCoroutineScope()
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    question.screens.forEach { Asked(consent, it) }
    YesOrNo(enabled = !busy) { agreed ->
        busy = true
        error = null
        scope.launch {
            attempt(onUnpaired) { api.answerConsent(mapOf(question to agreed)) }
                .onSuccess { onAnswered(it) }
                .onFailure { if (it !is NotPairedException) error = "Couldn't send your answer: ${it.reason()}. It stays off for now." }
            busy = false
        }
    }
    error?.let {
        Text(it, color = MaterialTheme.colorScheme.error)
        onLater?.let { later -> OutlinedButton(onClick = later, wide) { Text("Ask me later") } }
    }
}

@Composable
private fun Asked(consent: Consent, screen: ConsentText) {
    Text(screen.title, style = MaterialTheme.typography.headlineSmall)
    if (screen.listsPeople) {
        PeopleWhoSee(consent.people)
    }
    screen.text.forEach { Text(it) }
    screen.ifNo?.let {
        Text("If you say no: $it")
    }
}

/** Who can see the owner's data, and whether they can also change things. */
@Composable
fun PeopleWhoSee(people: List<Caregiver>) {
    if (people.isEmpty()) Text("Nobody else yet.")
    people.forEach {
        Column {
            Text(it.name, fontWeight = FontWeight.SemiBold)
            Text(if (it.canChange) "Can see it, and can change your reminders and medicines" else "Can see it")
        }
    }
}

/** Neither is picked for them, and both look the same, so that "No" isn't the lesser answer. */
@Composable
private fun YesOrNo(enabled: Boolean, onAnswer: (Boolean) -> Unit) {
    OutlinedButton(enabled = enabled, onClick = { onAnswer(true) }, modifier = wide) { Text("Yes") }
    OutlinedButton(enabled = enabled, onClick = { onAnswer(false) }, modifier = wide) { Text("No") }
}
