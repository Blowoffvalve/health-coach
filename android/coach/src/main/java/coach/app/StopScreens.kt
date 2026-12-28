package coach.app

import android.annotation.SuppressLint
import android.content.ContentValues
import android.content.Context
import android.os.Environment
import android.print.PrintAttributes
import android.print.PrintManager
import android.provider.MediaStore
import android.view.ContextThemeWrapper
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import java.io.IOException
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/*
 * Turning off coach, turning it back on within 30 days, and saving a copy: the approved wireframes `stop` to `export` and `on-days`.
 */

/** Under Privacy: the two ways to stop. */
@Composable
fun StopScreen(onStopSharing: () -> Unit, onTurnOff: () -> Unit, onDone: () -> Unit) {
    BackHandler(onBack = onDone)
    TextButton(onClick = onDone) { Text("‹ Privacy") }
    Text("Stop sharing, or turn off coach", style = MaterialTheme.typography.headlineSmall)
    Text("Stop sharing with one person", style = MaterialTheme.typography.titleMedium)
    Text("They can't see your data any more. Your reminders carry on.")
    OutlinedButton(onClick = onStopSharing, Modifier.fillMaxWidth()) { Text("Choose who") }
    Text("Turn off coach", style = MaterialTheme.typography.titleMedium)
    Text("This switches the whole app off, with your medicine reminders. Your data is deleted after 30 days.")
    StopButton("Turn off coach", onClick = onTurnOff)
}

@Composable
private fun StopButton(text: String, enabled: Boolean = true, onClick: () -> Unit) {
    Button(onClick, Modifier.fillMaxWidth(), enabled, colors = ButtonDefaults.buttonColors(
        containerColor = MaterialTheme.colorScheme.error, contentColor = MaterialTheme.colorScheme.onError)) { Text(text) }
}

/**
 * What stops, the medicine reminders first, then one plain question. [unsentMeals]: how many meals only this phone has. [onOff] is called once the
 * server has confirmed it; until then the app says that coach is still on.
 */
@Composable
fun TurnOffScreen(api: CoachApi, unsentMeals: () -> Int, onUnpaired: () -> Unit, onOff: suspend (Consent) -> Unit, onKeep: () -> Unit) {
    val scope = rememberCoroutineScope()
    var sure by rememberSaveable { mutableStateOf(false) }
    var saving by rememberSaveable { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var unsent by remember { mutableStateOf(0) }
    LaunchedEffect(sure) { unsent = withContext(Dispatchers.IO) { unsentMeals() } }
    BackHandler { if (saving) saving = false else if (sure) sure = false else onKeep() }
    if (saving) return ExportScreen(api, onUnpaired, onDone = { saving = false })
    if (!sure) {
        Text("Your medicine reminders will stop too", style = MaterialTheme.typography.headlineMedium)
        Text("If you turn off coach:")
        Text("• This phone won't remind you about medicines.")
        Text("• The people you share with can't see your data, and won't be told if you don't answer a reminder.")
        Text("• After 30 days your data is deleted. Until then you can undo this.")
        BigRow("Save a copy of my data first", "Medicines, readings and charts") { saving = true }
        StopButton("Go on") { sure = true }
        OutlinedButton(onClick = onKeep, Modifier.fillMaxWidth()) { Text("Keep coach on") }
        return
    }
    Text("Turn off coach now?", style = MaterialTheme.typography.headlineMedium)
    Text("No more medicine reminders from this phone, starting now.")
    if (unsent > 0) Text(if (unsent == 1) "1 meal hasn't been sent yet. It will be deleted." else "$unsent meals haven't been sent yet. They will be deleted.")
    error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
    StopButton(if (busy) "Turning off…" else "Yes, turn off coach", enabled = !busy) {
        busy = true
        error = null
        scope.launch {
            val turned = attempt(onUnpaired) { api.turn(on = false) }
            // Asked also after a failure: the answer may be what got lost.
            val now = attempt(onUnpaired) { api.consent() }.getOrNull()
            if (now?.deletedOn != null) {
                // Leaving the screen half way mustn't leave a reminder showing.
                withContext(NonCancellable) { onOff(now) }
            } else if (turned.exceptionOrNull() !is NotPairedException) {
                val why = turned.exceptionOrNull()?.reason() ?: "the server didn't confirm it"
                error = if (now != null) "Couldn't turn it off: $why. Coach is still on. Try again."
                else "Couldn't reach the server, so coach may still be on. Try again."
            }
            busy = false
        }
    }
    OutlinedButton(onClick = onKeep, Modifier.fillMaxWidth(), enabled = !busy) { Text("No, keep coach on") }
}

private val DAY = DateTimeFormatter.ofPattern("EEEE d MMMM", Locale.ENGLISH)

/** In place of Home while coach is off. The people the owner checks on still show. */
@Composable
fun TurnedOffScreen(api: CoachApi, deletedOn: LocalDate, onUnpaired: () -> Unit, onSaveCopy: () -> Unit, onBackOn: (Consent) -> Unit) {
    val scope = rememberCoroutineScope()
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var alerts by remember { mutableStateOf<List<CareAlert>>(emptyList()) }
    LaunchedEffect(api) { attempt(onUnpaired) { api.alerts() }.onSuccess { alerts = it } }
    alerts.forEach { alert ->
        CareAlertCard(alert, ZoneId.systemDefault()) { answer ->
            scope.launch {
                attempt(onUnpaired) { api.answerAlert(alert, answer) }.onFailure { if (it !is NotPairedException) error = "Couldn't send that: ${it.reason()}." }
                attempt(onUnpaired) { api.alerts() }.onSuccess { alerts = it }
            }
        }
    }
    Text("Coach is turned off", style = MaterialTheme.typography.headlineMedium)
    Text("This phone isn't reminding you about medicines.", fontWeight = FontWeight.SemiBold)
    Text("Nobody can see your data. It will be deleted on ${deletedOn.format(DAY)}.")
    error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
    Button(enabled = !busy, modifier = Modifier.fillMaxWidth(), onClick = {
        busy = true
        error = null
        scope.launch {
            attempt(onUnpaired) { api.turn(on = true); api.consent() ?: throw IOException("the server didn't confirm it") }
                .onSuccess { onBackOn(it) }
                .onFailure { if (it !is NotPairedException) error = "Couldn't turn it back on: ${it.reason()}. Try again." }
            busy = false
        }
    }) { Text(if (busy) "Turning on…" else "Turn coach back on") }
    OutlinedButton(onClick = onSaveCopy, Modifier.fillMaxWidth()) { Text("Save a copy of my data") }
}

/** Once coach is back on: whether to add what the phone still has from the days between. [onAnswered]: the answer, and how things are then. */
@Composable
fun DaysOffScreen(api: CoachApi, off: DaysOff, onUnpaired: () -> Unit, onAnswered: (Boolean, Consent) -> Unit) {
    val scope = rememberCoroutineScope()
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    fun answer(add: Boolean) {
        busy = true
        error = null
        scope.launch {
            attempt(onUnpaired) { api.addDaysOff(add); api.consent() ?: throw IOException("the server didn't confirm it") }
                .onSuccess { onAnswered(add, it) }
                .onFailure { if (it !is NotPairedException) error = "Couldn't send your answer: ${it.reason()}. Try again." }
            busy = false
        }
    }
    Text("Add the days coach was off?", style = MaterialTheme.typography.headlineMedium)
    Text("Coach was off for ${off.said}. This phone may still have your steps, sleep and other readings from then.")
    Text("If you say no, that time stays empty in your charts.")
    Text("Your medicine reminders have started again either way.")
    error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
    // Alike, so that neither is the answer the app wants.
    OutlinedButton(onClick = { answer(true) }, Modifier.fillMaxWidth(), enabled = !busy) { Text("Yes, add them") }
    OutlinedButton(onClick = { answer(false) }, Modifier.fillMaxWidth(), enabled = !busy) { Text("No, leave them out") }
}

/** Saves the owner's data: a page through Android's print screen, which can save it as a PDF, or spreadsheet files in Downloads. */
@Composable
fun ExportScreen(api: CoachApi, onUnpaired: () -> Unit, onDone: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var busy by remember { mutableStateOf(false) }
    var said by remember { mutableStateOf<String?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    // Printing reads from it until it is done.
    var page by remember { mutableStateOf<WebView?>(null) }
    DisposableEffect(Unit) { onDispose { page?.destroy() } }
    fun save(doing: String, work: suspend () -> Unit) {
        busy = true
        said = doing
        error = null
        scope.launch {
            attempt(onUnpaired) { work() }.onFailure {
                said = null
                if (it !is NotPairedException) error = "Couldn't save it: ${it.reason()}. Try again."
            }
            busy = false
        }
    }
    TextButton(onClick = onDone) { Text("‹ Back") }
    Text("Save a copy of my data", style = MaterialTheme.typography.headlineSmall)
    Text("The last 3 months of your medicines, readings and weights, with small charts. You can print it or give it to your doctor.")
    Button(enabled = !busy, modifier = Modifier.fillMaxWidth(), onClick = {
        save("Getting it ready…") {
            val html = api.copyToPrint()
            page?.destroy()
            page = printPage(context, html)
            said = "To keep it on this phone, choose \"Save as PDF\" at the top of the next screen."
        }
    }) { Text("Print or save as PDF") }
    Text("Everything from the start, as spreadsheet files, with the pictures of your lab reports.")
    OutlinedButton(enabled = !busy, modifier = Modifier.fillMaxWidth(), onClick = {
        save("Saving. This can take a minute…") {
            val name = saveFiles(context, api)
            said = "Saved in Downloads as $name."
        }
    }) { Text("Save as spreadsheet files") }
    said?.let { Text(it) }
    error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
}

/** Opens Android's print screen with [html]. The answer has to be kept until that is done. */
@SuppressLint("SetJavaScriptEnabled") // It stays off.
private fun printPage(context: Context, html: String): WebView =
    WebView(ContextThemeWrapper(context, android.R.style.Theme_Material_Light_NoActionBar)).apply {
        settings.javaScriptEnabled = false
        settings.allowFileAccess = false
        settings.allowContentAccess = false
        settings.blockNetworkLoads = true
        webViewClient = object : WebViewClient() {
            override fun onPageFinished(view: WebView, url: String) {
                val name = "Health data ${LocalDate.now()}"
                context.getSystemService(PrintManager::class.java).print(name, view.createPrintDocumentAdapter(name), PrintAttributes.Builder().build())
            }
        }
        loadDataWithBaseURL(null, html, "text/html", "utf-8", null)
    }

/** Puts the zip in Downloads and answers its name. Nothing is left there if it didn't all arrive. */
private suspend fun saveFiles(context: Context, api: CoachApi): String = withContext(Dispatchers.IO) {
    val files = context.contentResolver
    val made = ContentValues().apply {
        put(MediaStore.Downloads.DISPLAY_NAME, "Health data ${LocalDate.now()}.zip")
        put(MediaStore.Downloads.MIME_TYPE, "application/zip")
        put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS)
        put(MediaStore.Downloads.IS_PENDING, 1)
    }
    val at = files.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, made) ?: throw IOException("the phone has no place for it")
    try {
        (files.openOutputStream(at) ?: throw IOException("the phone has no place for it")).use { api.copyFiles(it) }
        files.update(at, ContentValues().apply { put(MediaStore.Downloads.IS_PENDING, 0) }, null, null)
    } catch (e: Exception) {
        files.delete(at, null, null)
        throw e
    }
    files.query(at, arrayOf(MediaStore.Downloads.DISPLAY_NAME), null, null, null)?.use { if (it.moveToFirst()) it.getString(0) else null } ?: "a zip file"
}
