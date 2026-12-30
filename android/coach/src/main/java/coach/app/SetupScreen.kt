package coach.app

import android.Manifest
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.Settings as AndroidSettings
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.health.connect.client.PermissionController
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/** How often the setup looks at the phone's settings, and at Samsung Health's readings, in ms. */
private const val LOOK_EVERY = 1_000L
private const val SYNC_EVERY = 10_000L

/**
 * The guided setup (#132): the list of steps, a screen for each, and a last one that names what is left. The app looks at the settings
 * itself, so a step is done as soon as its setting is on, and the admin is told at once. [toTop] scrolls the page back up for each
 * screen. [onDone]: Home.
 */
@Composable
fun SetupScreen(modules: Modules, toTop: suspend () -> Unit, onUnpaired: () -> Unit, onDone: () -> Unit) {
    val context = LocalContext.current
    val settings = remember { Settings(context) }
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    var setup by remember { mutableStateOf<PhoneSetup?>(null) }
    // The step shown, by its server name; LIST or END for the screens around them.
    var at by rememberSaveable { mutableStateOf(LIST) }
    fun open(step: SetupStep?) { at = step?.wire ?: END }

    LaunchedEffect(modules) {
        lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) {
            launch {
                // As background work, so a long first sync goes on if they leave; then again and again, for what Samsung Health writes meanwhile.
                attempt(onUnpaired) { SyncWorker.syncNow(context) }
                while (true) {
                    delay(SYNC_EVERY)
                    attempt(onUnpaired) { Sync.run(context) }
                }
            }
            while (true) {
                setup = PhoneSetup.of(context, modules)
                delay(LOOK_EVERY)
            }
        }
    }
    // For the admin on the call. Started again by each change, so the last one always arrives.
    LaunchedEffect(setup?.steps) {
        if (setup != null) while (attempt(onUnpaired) { PhoneReport.send(context) }.isFailure) delay(SYNC_EVERY)
    }
    LaunchedEffect(at) { toTop() }
    BackHandler { if (at == LIST) onDone() else at = LIST }

    val now = setup ?: return Text("…")
    if (at == END) return SetupEnd(now, ::open, onDone)
    // A step can go from the list, when a feature is switched off meanwhile.
    val step = SetupStep.ofWire(at)?.takeIf { it in now.steps } ?: return SetupList(now, ::open)
    SetupStepScreen(step, now, modules, onLook = { setup = PhoneSetup.of(context, modules) }, onSaid = {
        settings.setupSaid += step
        setup = now.copy(said = settings.setupSaid)
    }, onList = { at = LIST }, onNext = {
        // The watch's first readings came with Samsung Health's: the list says so.
        if (step == SetupStep.SAMSUNG_HEALTH && now.newForWatch.isNotEmpty()) at = LIST else open(now.after(step))
    })
}

private const val LIST = "list"
private const val END = "end"

private fun steps(n: Int) = if (n == 1) "1 step" else "$n steps"

@Composable
private fun SetupList(setup: PhoneSetup, open: (SetupStep?) -> Unit) {
    val left = setup.left
    Text(if (left.isEmpty()) "This phone is set up" else "Set up this phone", style = MaterialTheme.typography.headlineSmall)
    Text(if (left.isEmpty()) "Every step is done." else "${steps(left.size)} left. You can stop and come back.")
    val new = setup.newForWatch.size
    if (new > 0) Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), Arrangement.spacedBy(8.dp)) {
            Text("Readings from your watch are arriving", fontWeight = FontWeight.SemiBold)
            Text(if (new == 1) "There is 1 more step for the watch." else "There are $new more steps for the watch.")
        }
    }
    Column {
        for ((step, isDone) in setup.steps) BigRow(step.title, if (isDone) "Done" else step.detail(setup)) { open(step) }
    }
    if (left.isEmpty()) BigButton("Finish", { open(null) }) else BigButton("Next step", { open(left.first()) })
}

private fun SetupStep.detail(setup: PhoneSetup) = setup.stillOff?.takeIf { this == SetupStep.HEALTH }?.let { "Still off: $it" } ?: why

@Composable
private fun SetupEnd(setup: PhoneSetup, open: (SetupStep?) -> Unit, onDone: () -> Unit) {
    val left = setup.left
    if (left.isEmpty()) {
        Text("This phone is set up", style = MaterialTheme.typography.headlineSmall)
        Text("Your readings and reminders will now look after themselves.")
        BigButton("Go to Home", onDone)
        return
    }
    Text("${steps(left.size)} still to do", style = MaterialTheme.typography.headlineSmall)
    Text("The app works, but some things may not reach it yet.")
    Column { left.forEach { BigRow(it.title, it.detail(setup)) { open(it) } } }
    BigOutlinedButton("Go to Home", onDone)
}

/** One step. It goes on by itself once the step is done. [onLook]: a permission was just answered. [onSaid]: the person says it's done. */
@Composable
private fun SetupStepScreen(
    step: SetupStep, setup: PhoneSetup, modules: Modules, onLook: suspend () -> Unit, onSaid: () -> Unit, onList: () -> Unit, onNext: () -> Unit,
) {
    val context = LocalContext.current
    val isDone = setup.steps.getValue(step)
    // Saved, as Android may end the app when "Install unknown apps" changes. One that was done when it was opened stays on screen.
    var wasOpen by rememberSaveable(step) { mutableStateOf(false) }
    LaunchedEffect(step, isDone) { if (!isDone) wasOpen = true else if (wasOpen) onNext() }

    // Android asks about a permission at most twice, then answers no without a word: so once it has asked, its settings open instead.
    val settings = remember { Settings(context) }
    var asked by remember(step) { mutableStateOf(step in settings.setupAsked) }
    var answers by remember(step) { mutableStateOf(0) }
    LaunchedEffect(answers) { if (answers > 0) onLook() }
    // Only once answered, so the words don't change behind the question.
    fun answered(about: SetupStep) {
        settings.setupAsked += about
        if (about == step) asked = true
        answers++
    }
    var problem by remember(step) { mutableStateOf<String?>(null) }
    val askHealth = rememberLauncherForActivityResult(PermissionController.createRequestPermissionResultContract()) { answered(SetupStep.HEALTH) }
    val askNotifications = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { answered(SetupStep.NOTIFICATIONS) }
    fun openSetting(intent: Intent) { if (!context.open(intent) && !context.open(appSettings(context))) problem = "This phone doesn't open that setting. Look for Coach in its Settings." }
    fun ask(first: () -> Unit, settings: Intent) = if (asked) openSetting(settings) else first()

    TextButton(onClick = onList) { Text("‹ All steps") }
    when (step) {
        SetupStep.HEALTH -> {
            Heading("Let the app read your health readings")
            Text(marked("On the next screen, turn on *Allow all*. Then allow it to read in the background too."))
            setup.stillOff?.let { Text("Still off: $it.", fontWeight = FontWeight.SemiBold) }
        }
        SetupStep.BACKGROUND -> {
            Heading("Let the app run in the background")
            Text("Without this, the phone can hold reminders back for hours.")
            Text(marked("On the next screen, tap *Allow*."))
        }
        SetupStep.NOTIFICATIONS -> {
            Heading("Let the app show reminders")
            // The switch's name differs between phones.
            Text(marked(if (asked) "On the next screen, turn on the switch at the top, called *All Coach notifications* or *Allow notifications*."
                else "On the next screen, tap *Allow*."))
        }
        SetupStep.UPDATES -> {
            Heading("Let the app update itself")
            // Android 17 on a Pixel offers "Always allow"; other versions have the switch.
            Text(marked("On the next screen, turn on *Allow from this source*, or choose *Always allow*, whichever your phone shows. The app then keeps itself up to date."))
        }
        SetupStep.SAMSUNG_BATTERY -> {
            Heading("Stop the phone putting the app to sleep")
            Numbered("Open the phone's Settings, then *Battery*.", "Tap *Background usage limits*.", "Tap *Never auto sleeping apps*.",
                "Add *Coach*, *Samsung Health* and *Health Connect*.")
        }
        SetupStep.SAMSUNG_HEALTH -> {
            Heading("Share Samsung Health's readings")
            Numbered("Open Samsung Health, then its settings.", "Tap *Health Connect*.", "Turn on *Allow all*.")
            Text("Come back here afterwards. The first readings can take a while.")
        }
        SetupStep.WATCH_HELP -> {
            Heading("Set the watch to call for help")
            Text("Your watch can call someone if you fall or press its button several times. The watch does this by itself, without this app.")
            Numbered("Open the *Galaxy Wearable* app.", "Look for the SOS and fall settings.", "Turn both on and choose who to call.")
        }
        SetupStep.BLOOD_PRESSURE -> {
            Heading("Check that blood pressure arrives")
            Text("Sit still for 5 minutes, then measure your blood pressure on the watch.")
            Text("This page changes by itself when the reading gets here.")
        }
    }
    if (isDone) {
        Text("This step is done.", fontWeight = FontWeight.SemiBold)
        BigButton(if (setup.left.isEmpty()) "Finish" else "Next step", onNext)
        return
    }
    problem?.let { Text(it, color = MaterialTheme.colorScheme.error) }
    val openIt = "Open the setting"
    when (step) {
        SetupStep.HEALTH -> BigButton(openIt, {
            ask({ askHealth.launch(Sync.permissions(modules)) }, healthSettings(context))
        })
        SetupStep.BACKGROUND -> BigButton(openIt, { openSetting(PhoneReport.askBatteryExemption(context)) })
        SetupStep.NOTIFICATIONS -> BigButton(openIt, { ask({ askNotifications.launch(Manifest.permission.POST_NOTIFICATIONS) }, notificationSettings(context)) })
        SetupStep.UPDATES -> BigButton(openIt, { openSetting(AppUpdates.allowIntent(context)) })
        SetupStep.SAMSUNG_HEALTH -> BigButton("Open Samsung Health", {
            val app = OpenScreen.SAMSUNG_HEALTH.app!!
            val opened = context.packageManager.getLaunchIntentForPackage(app)?.let(context::open) ?: context.open(Intent(Intent.ACTION_VIEW, Uri.parse("market://details?id=$app")))
            if (!opened) problem = "Samsung Health isn't on this phone."
        })
        SetupStep.SAMSUNG_BATTERY, SetupStep.WATCH_HELP -> BigButton("I've done it", onSaid)
        // Nothing to tap: the reading ends it.
        SetupStep.BLOOD_PRESSURE -> Unit
    }
    BigOutlinedButton("Do this later", onNext)
}

@Composable
private fun Heading(text: String) = Text(text, style = MaterialTheme.typography.headlineSmall)

@Composable
private fun Numbered(vararg lines: String) = Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
    lines.forEachIndexed { i, line -> Text(marked("${i + 1}. $line")) }
}

/** [text] with what stands between stars in bold: the words to look for on the phone's own screens. */
private fun marked(text: String): AnnotatedString = buildAnnotatedString {
    text.split("*").forEachIndexed { i, part -> if (i % 2 == 0) append(part) else withStyle(SpanStyle(fontWeight = FontWeight.Bold)) { append(part) } }
}

/** Opens another app's screen; false if the phone has none, or keeps it to itself. */
private fun Context.open(intent: Intent): Boolean = runCatching { startActivity(intent) }.isSuccess

/** Health Connect's own screen of what Coach may read. */
private fun healthSettings(context: Context) =
    Intent("android.health.connect.action.MANAGE_HEALTH_PERMISSIONS").putExtra(Intent.EXTRA_PACKAGE_NAME, context.packageName)

private fun notificationSettings(context: Context) =
    Intent(AndroidSettings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(AndroidSettings.EXTRA_APP_PACKAGE, context.packageName)

private fun appSettings(context: Context) = Intent(AndroidSettings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:${context.packageName}"))
