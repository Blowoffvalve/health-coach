package coach.app

import android.Manifest
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings as AndroidSettings
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.PermissionController
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import java.time.Instant
import java.time.LocalTime
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import kotlin.coroutines.cancellation.CancellationException
import kotlinx.coroutines.launch

class MainActivity : ComponentActivity() {
    /** Bumped each time the widget, tile or a meal prompt asks for meal capture, so a running activity reacts too. */
    private var captureRequests by mutableStateOf(0)

    /** The screen a tapped notification asked for, and a count so asking twice for the same screen still reacts. */
    private var openRequest by mutableStateOf<Pair<OpenScreen, Int>?>(null)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        SyncWorker.schedule(this)
        ConnectionService.start(this)
        // Not on recreation (rotation, process restore): the asked-for screen is already showing then.
        if (savedInstanceState == null) handle(intent)
        setContent { MaterialTheme { Surface { App() } } }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handle(intent)
    }

    override fun onStart() {
        super.onStart()
        AppUpdates.use.shown()
    }

    override fun onStop() {
        super.onStop()
        AppUpdates.use.hidden(Instant.now())
    }

    private fun handle(intent: Intent?) {
        when (intent?.action) {
            MealShortcuts.ACTION_LOG_MEAL -> captureRequests++
            CoachNotifications.ACTION_OPEN -> {
                val screen = OpenScreen.of(intent.getStringExtra(CoachNotifications.EXTRA_SCREEN))
                openRequest = screen to (openRequest?.second ?: 0) + 1
            }
        }
    }

    private enum class Screen { HOME, STATUS, PROFILE, BUDGET, MEAL_TIMES, SLEEP_TIMES, WALK_TIMES, CAPTURE, MEALS, EDIT_MEAL, WEIGHT, MISSED_MEAL, BUG_REPORT, PRIVACY, FEATURES }

    @Composable
    private fun App() {
        val status = remember { HealthConnectClient.getSdkStatus(this) }
        if (status != HealthConnectClient.SDK_AVAILABLE) {
            Text("Health Connect isn't available (status $status).", Modifier.safeDrawingPadding().padding(16.dp))
            return
        }
        val settings = remember { Settings(this) }
        var paired by remember { mutableStateOf(settings.paired) }
        var screen by rememberSaveable { mutableStateOf(Screen.HOME) }
        // From the widget or tile: open the camera at once (once per request).
        var cameraRequestsHandled by rememberSaveable { mutableStateOf(0) }
        // What the owner is asked before anything else, as the server has it; null until it says, or if it doesn't ask yet.
        var consent by remember { mutableStateOf<Consent?>(null) }
        // Whether the server has been asked for it, and why it couldn't be.
        var consentKnown by remember { mutableStateOf(false) }
        var consentProblem by remember { mutableStateOf<String?>(null) }
        var consentTries by remember { mutableStateOf(0) }
        // The new question's answer couldn't be sent, so it waits until the app is next started.
        var askLater by remember { mutableStateOf(false) }
        fun answered(now: Consent) {
            consent = now
            settings.agreed = now.agreed
            settings.aiPhotos = now.allows(Consent.AI_PHOTOS)
        }
        // What's switched on, as last seen until the server says. The screens of the rest are hidden.
        var modules by remember { mutableStateOf(settings.modules) }
        fun switched(now: Modules) {
            modules = now
            settings.modules = now
        }
        // The page the features screen starts on.
        var featurePage by rememberSaveable { mutableStateOf(FeaturePages.FEATURES) }
        // Null until the server says whether onboarding has been done.
        var hasProfile by rememberSaveable { mutableStateOf<Boolean?>(null) }
        // Likewise for the meal times, onboarding's second step.
        var hasMealTimes by rememberSaveable { mutableStateOf<Boolean?>(null) }
        // And the set sleep times, the third.
        var hasSleepTimes by rememberSaveable { mutableStateOf<Boolean?>(null) }
        // A missed meal being logged by photo or in words: when it was eaten (ISO), and whether the camera should open.
        var missedMealAt by rememberSaveable { mutableStateOf<String?>(null) }
        var cameraForMissedMeal by rememberSaveable { mutableStateOf(false) }
        LaunchedEffect(captureRequests) {
            if (captureRequests > 0) {
                missedMealAt = null
                screen = if (modules.show(OpenScreen.CAMERA)) Screen.CAPTURE else Screen.HOME
            }
        }
        LaunchedEffect(openRequest) {
            val asked = openRequest?.first ?: return@LaunchedEffect
            screen = when (asked.takeIf(modules::show) ?: OpenScreen.HOME) {
                OpenScreen.CAMERA -> Screen.CAPTURE
                OpenScreen.MEALS -> Screen.MEALS
                OpenScreen.WEIGHT -> Screen.WEIGHT
                OpenScreen.MISSED_MEAL -> Screen.MISSED_MEAL
                OpenScreen.HOME -> Screen.HOME
            }
        }
        // The meal being corrected. Not saveable: if Android recreates the screen, the edit falls back to the list.
        var editing by remember { mutableStateOf<Meal?>(null) }
        // Which day the meal list shows; kept while a meal is edited, so Save returns to the same day.
        var mealsYesterday by rememberSaveable { mutableStateOf(false) }
        // An update mustn't end the app while the camera is open for a meal, or a typed one is half done.
        SideEffect { AppUpdates.use.loggingMeal = screen == Screen.CAPTURE || screen == Screen.EDIT_MEAL }
        BackHandler(enabled = screen != Screen.HOME) {
            screen = when {
                screen == Screen.EDIT_MEAL -> Screen.MEALS
                screen == Screen.CAPTURE && missedMealAt != null -> Screen.MISSED_MEAL.also { missedMealAt = null }
                else -> Screen.HOME
            }
        }
        val scroll = rememberScrollState()
        val updates = rememberCoroutineScope()
        // The web pages scroll, and have margins, themselves; whatever is asked in their place doesn't.
        val webPage = screen == Screen.FEATURES && paired && (consent?.agreed ?: settings.agreed) && hasProfile != false &&
            hasSleepTimes != false && !(hasMealTimes == false && Module.MEALS in modules)
        Column(
            Modifier.fillMaxSize().safeDrawingPadding().then(if (webPage) Modifier else Modifier.verticalScroll(scroll).padding(16.dp)),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            val unpaired = {
                settings.unpair()
                ConnectionService.stop(this@MainActivity)
                paired = false
                consent = null
                consentKnown = false
                hasProfile = null
                hasMealTimes = null
                hasSleepTimes = null
                screen = Screen.HOME
            }
            if (!paired) {
                Pairing(settings, onPaired = { paired = true })
                return@Column
            }
            val api = remember(paired) { CoachApi(settings.serverUrl!!, settings.appToken!!) }
            // Asked again each time the app is opened, so it catches up after being offline, or with a new question.
            val lifecycle = LocalLifecycleOwner.current.lifecycle
            LaunchedEffect(api, consentTries) {
                lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) {
                    consentProblem = null
                    attempt(unpaired) { api.consent() }.onSuccess {
                        // A server that doesn't ask yet stores what it's sent.
                        if (it == null) settings.agreed = true else answered(it)
                        ConnectionService.start(this@MainActivity)
                        consentKnown = true
                    }.onFailure {
                        // Offline: an owner who has agreed isn't held up. One who hasn't can't go on.
                        if (it !is NotPairedException) consentProblem = it.reason()
                        if (settings.agreed) consentKnown = true
                    }
                }
            }
            if (consent == null && !settings.agreed) {
                Text(if (consentProblem == null) "…" else "Couldn't reach the server: $consentProblem.")
                if (consentProblem != null) Button(onClick = { consentTries++ }) { Text("Try again") }
                return@Column
            }
            val asked = consent
            if (asked != null && !asked.agreed) {
                ConsentScreen(api, asked, unpaired, toTop = { scroll.scrollTo(0) }, onReload = { consentTries++ }, onAgreed = {
                    answered(it)
                    ConnectionService.start(this@MainActivity)
                })
                return@Column
            }
            // Asked again each time the app is opened: someone else in the circle may have switched one.
            LaunchedEffect(api, asked?.agreed) {
                lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) {
                    attempt(unpaired) { api.modules() }.onSuccess(::switched)
                }
            }
            if (consentKnown && (hasProfile == null || hasMealTimes == null || hasSleepTimes == null)) {
                LaunchedEffect(Unit) {
                    try {
                        // First, so nobody is asked about something that's switched off.
                        switched(api.modules())
                        hasProfile = api.profile() != null
                        hasMealTimes = api.mealWindows() != null
                        val sleep = api.sleepTimes()
                        settings.wakeSetting = sleep?.wake
                        hasSleepTimes = sleep != null
                    } catch (e: CancellationException) {
                        throw e
                    } catch (e: NotPairedException) {
                        unpaired()
                    } catch (e: Exception) {
                        // Offline: don't block the app on onboarding; ask again next open.
                        hasProfile = hasProfile ?: true
                        hasMealTimes = true
                        hasSleepTimes = true
                    }
                }
            }
            val newUse = asked?.newUse
            when {
                // Once each, and not in the way of a meal being logged.
                newUse != null && screen == Screen.HOME && !askLater -> NewUseScreen(api, asked, newUse, unpaired, onAnswered = ::answered, onLater = { askLater = true })
                hasProfile == false -> ProfileScreen(api, Module.MEALS in modules, unpaired, onSaved = { hasProfile = true }, onBack = null)
                hasMealTimes == false && Module.MEALS in modules -> MealTimesScreen(api, unpaired, onSaved = { hasMealTimes = true }, onBack = null)
                hasSleepTimes == false -> SleepTimesScreen(api, Module.SLEEP in modules, unpaired, onSaved = { settings.wakeSetting = it.wake; hasSleepTimes = true }, onBack = null)
                screen == Screen.FEATURES -> FeaturesScreen(settings.serverUrl!!, settings.appToken!!, featurePage, unpaired, onDone = {
                    screen = Screen.HOME
                    // What was switched there shows at once.
                    updates.launch { attempt(unpaired) { api.modules() }.onSuccess(::switched) }
                })
                screen == Screen.WALK_TIMES -> WalkTimesScreen(api, unpaired, onDone = { screen = Screen.HOME })
                screen == Screen.STATUS -> SyncStatusScreen(settings, onUnpaired = unpaired, onBack = { screen = Screen.HOME })
                screen == Screen.PROFILE -> ProfileScreen(api, Module.MEALS in modules, unpaired, onSaved = { screen = Screen.HOME }, onBack = { screen = Screen.HOME })
                screen == Screen.BUDGET -> BudgetSettingsScreen(api, unpaired, onDone = { screen = Screen.HOME })
                screen == Screen.MEAL_TIMES -> MealTimesScreen(api, unpaired, onSaved = { screen = Screen.HOME }, onBack = { screen = Screen.HOME })
                screen == Screen.SLEEP_TIMES -> SleepTimesScreen(api, Module.SLEEP in modules, unpaired, onSaved = { settings.wakeSetting = it.wake; screen = Screen.HOME }, onBack = { screen = Screen.HOME })
                screen == Screen.CAPTURE -> MealCaptureScreen(
                    api,
                    openCamera = captureRequests > cameraRequestsHandled || cameraForMissedMeal,
                    onCameraOpened = { cameraRequestsHandled = captureRequests; cameraForMissedMeal = false },
                    onUnpaired = unpaired,
                    // A missed meal goes back to the rises still waiting.
                    onDone = { screen = if (missedMealAt != null) Screen.MISSED_MEAL else Screen.HOME; missedMealAt = null },
                    ai = settings.aiPhotos,
                    at = missedMealAt?.let(OffsetDateTime::parse),
                )
                screen == Screen.MISSED_MEAL -> MissedMealScreen(
                    api, settings.aiPhotos, unpaired,
                    onLogAt = { at, camera -> missedMealAt = at.toString(); cameraForMissedMeal = camera; screen = Screen.CAPTURE },
                    onDone = { screen = Screen.HOME },
                )
                screen == Screen.WEIGHT -> WeightScreen(api, Module.MEALS in modules, unpaired, onDone = { screen = Screen.HOME })
                screen == Screen.BUG_REPORT -> BugReportScreen(api, unpaired, onDone = { screen = Screen.HOME })
                screen == Screen.PRIVACY && asked != null -> PrivacyScreen(api, asked, unpaired, onChanged = ::answered, onDone = { screen = Screen.HOME })
                screen == Screen.EDIT_MEAL && editing != null -> EditMealScreen(
                    api, editing!!, ai = settings.aiPhotos, onUnpaired = unpaired, onDone = { screen = Screen.MEALS },
                )
                screen == Screen.MEALS || screen == Screen.EDIT_MEAL -> MealsScreen(
                    api, yesterday = mealsYesterday, onDayChange = { mealsYesterday = it }, onUnpaired = unpaired, onEdit = { editing = it; screen = Screen.EDIT_MEAL },
                    onLogMeal = { missedMealAt = null; screen = Screen.CAPTURE }, onBack = { screen = Screen.HOME },
                )
                else -> Home(settings, modules, onUnpaired = unpaired, onShowStatus = { screen = Screen.STATUS },
                    onLogMeal = { missedMealAt = null; screen = Screen.CAPTURE }, onShowMeals = { mealsYesterday = false; screen = Screen.MEALS },
                    onEditProfile = { screen = Screen.PROFILE }, onEditBudget = { screen = Screen.BUDGET },
                    onEditMealTimes = { screen = Screen.MEAL_TIMES }, onEditSleepTimes = { screen = Screen.SLEEP_TIMES },
                    onEditWalkTimes = { screen = Screen.WALK_TIMES },
                    onLogWeight = { screen = Screen.WEIGHT },
                    onAnswerRises = { screen = Screen.MISSED_MEAL },
                    onReportBug = { screen = Screen.BUG_REPORT },
                    onFeatures = { featurePage = it; screen = Screen.FEATURES },
                    onPrivacy = { screen = Screen.PRIVACY }.takeIf { asked != null })
            }
        }
    }

    /** Exempt from battery optimisation: Android then runs the sync job on schedule instead of deferring it. */
    private fun isBatteryExempt(): Boolean =
        getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(packageName)

    private fun requestBatteryExemption() {
        // Sideloaded personal app, so the direct request is fine (Play restricts it to some app types).
        startActivity(Intent(AndroidSettings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:$packageName")))
    }

    @Composable
    private fun Pairing(settings: Settings, onPaired: () -> Unit) {
        val scope = rememberCoroutineScope()
        var server by remember { mutableStateOf(settings.serverUrl ?: BuildConfig.DEFAULT_SERVER) }
        var code by remember { mutableStateOf("") }
        var error by remember { mutableStateOf<String?>(null) }
        var busy by remember { mutableStateOf(false) }

        Text("Connect this phone", style = MaterialTheme.typography.titleLarge)
        Text(
            "Type the 8-digit code from the person who is setting up the app with you. It works once, for 10 minutes.",
            style = MaterialTheme.typography.bodyMedium,
        )
        OutlinedTextField(server, { server = it.trim() }, Modifier.fillMaxWidth(), label = { Text("Server") }, singleLine = true)
        OutlinedTextField(
            code, { code = it.filter(Char::isDigit) }, Modifier.fillMaxWidth(), label = { Text("Pairing code") },
            singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword),
        )
        Button(enabled = !busy && code.isNotEmpty(), onClick = {
            busy = true
            scope.launch {
                try {
                    settings.pair(server, CoachApi(server).pair(code))
                    onPaired()
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Exception) {
                    error = "Couldn't pair: ${e.message ?: e.javaClass.simpleName}"
                } finally {
                    busy = false
                }
            }
        }) { Text("Pair") }
        error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
    }

    @Composable
    private fun Home(
        settings: Settings,
        modules: Modules,
        onUnpaired: () -> Unit,
        onShowStatus: () -> Unit,
        onLogMeal: () -> Unit,
        onShowMeals: () -> Unit,
        onEditProfile: () -> Unit,
        onEditBudget: () -> Unit,
        onEditMealTimes: () -> Unit,
        onEditSleepTimes: () -> Unit,
        onEditWalkTimes: () -> Unit,
        onLogWeight: () -> Unit,
        onAnswerRises: () -> Unit,
        onReportBug: () -> Unit,
        onFeatures: (String) -> Unit,
        onPrivacy: (() -> Unit)?,
    ) {
        val client = remember { HealthConnectClient.getOrCreate(this) }
        val scope = rememberCoroutineScope()
        val lifecycle = LocalLifecycleOwner.current.lifecycle
        var missing by remember { mutableStateOf<Set<String>>(emptySet()) }
        var today by remember { mutableStateOf<Today?>(null) }
        // Rises in glucose waiting for an answer, newest first.
        var rises by remember { mutableStateOf<List<Rise>>(emptyList()) }
        // What the user has to do, due now: shown until marked done, so nothing has to be remembered.
        var reminders by remember { mutableStateOf<List<Reminder>>(emptyList()) }
        // Whether to ask when to walk: only once the server says the user hasn't chosen yet.
        var askWalkTimes by remember { mutableStateOf(false) }
        var updated by remember { mutableStateOf<LocalTime?>(null) }
        var problem by remember { mutableStateOf<String?>(null) }
        var batteryExempt by remember { mutableStateOf(isBatteryExempt()) }
        var canNotify by remember { mutableStateOf(LingoAlert.canPost(this)) }
        var canUpdate by remember { mutableStateOf(AppUpdates.mayInstall(this)) }

        /** Sync on open, then read today's total back from the server. */
        suspend fun refresh() {
            batteryExempt = isBatteryExempt()
            canNotify = LingoAlert.canPost(this)
            canUpdate = AppUpdates.mayInstall(this)
            val granted = client.permissionController.getGrantedPermissions()
            missing = Sync.permissions - granted
            problem = try {
                // Runs as background work, so leaving the app or locking the screen doesn't cut a long first sync short.
                SyncWorker.syncNow(this)
                val api = CoachApi(settings.serverUrl!!, settings.appToken!!)
                today = api.today()
                // Only a reminder: a server without missed meals yet (or a failed call) mustn't stop Home refreshing.
                rises = try {
                    api.rises()
                } catch (e: CancellationException) {
                    throw e
                } catch (e: NotPairedException) {
                    throw e
                } catch (e: Exception) {
                    emptyList()
                }
                // Likewise optional: a server without reminders yet answers 404.
                reminders = try {
                    api.reminders()
                } catch (e: CancellationException) {
                    throw e
                } catch (e: NotPairedException) {
                    throw e
                } catch (e: Exception) {
                    emptyList()
                }
                // Likewise optional.
                askWalkTimes = try {
                    api.walkTimes() == null
                } catch (e: CancellationException) {
                    throw e
                } catch (e: NotPairedException) {
                    throw e
                } catch (e: Exception) {
                    false
                }
                updated = LocalTime.now()
                null
            } catch (e: CancellationException) {
                throw e
            } catch (e: NotPairedException) {
                onUnpaired()
                return
            } catch (e: Exception) {
                e.message ?: e.javaClass.simpleName
            }
        }

        val permissionLauncher = rememberLauncherForActivityResult(PermissionController.createRequestPermissionResultContract()) {
            scope.launch { refresh() }
        }
        val notifyLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {
            canNotify = it
        }
        LaunchedEffect(Unit) { lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) { refresh() } }

        reminders.forEach { reminder ->
            Text(reminder.title, style = MaterialTheme.typography.titleMedium)
            Text(reminder.body, style = MaterialTheme.typography.bodyMedium)
            val page = reminder.page
            if (page != null) Button(onClick = { onFeatures(page) }) { Text("Choose") }
            else OutlinedButton(onClick = {
                scope.launch {
                    try {
                        CoachApi(settings.serverUrl!!, settings.appToken!!).reminderDone(reminder.id)
                        reminders = reminders - reminder
                    } catch (e: CancellationException) {
                        throw e
                    } catch (e: NotPairedException) {
                        onUnpaired()
                    } catch (e: Exception) {
                        problem = e.message ?: e.javaClass.simpleName
                    }
                }
            }) { Text("Done") }
        }
        if (askWalkTimes && Module.WALK in modules) {
            Text("When would you like to walk?", style = MaterialTheme.typography.titleMedium)
            Text("Pick one or more times and the coach reminds you.", style = MaterialTheme.typography.bodyMedium)
            Row {
                Button(onClick = onEditWalkTimes) { Text("Pick times") }
                Spacer(Modifier.width(12.dp))
                OutlinedButton(onClick = {
                    scope.launch {
                        try {
                            CoachApi(settings.serverUrl!!, settings.appToken!!).saveWalkTimes(emptyList())
                            askWalkTimes = false
                        } catch (e: CancellationException) {
                            throw e
                        } catch (e: NotPairedException) {
                            onUnpaired()
                        } catch (e: Exception) {
                            problem = e.message ?: e.javaClass.simpleName
                        }
                    }
                }) { Text("No reminder") }
            }
        }
        Text("Today", style = MaterialTheme.typography.titleLarge)
        if (Module.MEALS in modules) {
            today?.let { BudgetLines(it.budget) } ?: Text("…", style = MaterialTheme.typography.displaySmall)
            Row {
                Button(onClick = onLogMeal) { Text("Log a meal") }
                Spacer(Modifier.width(12.dp))
                OutlinedButton(onClick = onShowMeals) { Text("Today's meals") }
            }
        }
        if (Module.WEIGH_IN in modules) OutlinedButton(onClick = onLogWeight) { Text("Log weight") }
        rises.firstOrNull()?.takeIf { modules.missedMeals }?.let { rise ->
            val more = if (rises.size > 1) " (and ${rises.size - 1} more)" else ""
            TextButton(onClick = onAnswerRises) {
                Text("Did you eat around ${rise.start.atZoneSameInstant(ZoneId.systemDefault()).format(DateTimeFormatter.ofPattern("HH:mm"))}?$more Answer")
            }
        }
        Text(today?.let { "%,d steps".format(it.steps) } ?: "…", style = MaterialTheme.typography.headlineMedium)
        updated?.let {
            Text("From the server at ${it.format(DateTimeFormatter.ofPattern("HH:mm"))}. Steps reach the phone 5–20 min late.",
                style = MaterialTheme.typography.bodySmall)
        }
        // Null for someone without a sensor, or whose sensor has been quiet for a month.
        val glucose = today?.glucose?.takeIf { Module.GLUCOSE in modules }
        if (glucose != null) {
            Text("Glucose", style = MaterialTheme.typography.titleLarge)
            Text("${Labels.glucose(glucose.mgDl)} mg/dL", style = MaterialTheme.typography.displaySmall)
            Text(
                "${Labels.glucoseAge(glucose.time, Instant.now())} (${localTime(glucose.time)})." +
                    if (Labels.source(glucose.source) == "Lingo") " Lingo sends readings about 3 h late, and stops at 200." else "",
                style = MaterialTheme.typography.bodySmall,
            )
        }
        if (missing.isNotEmpty()) {
            Text("Allow access to all health data (including in the background) so it syncs while the app is closed.")
            Button(onClick = { permissionLauncher.launch(Sync.permissions) }) { Text("Allow health access") }
        }
        if (!batteryExempt) {
            Text(
                "Let Coach run in the background. Without this, Android holds back the 15-minute sync for hours " +
                    "at a time. Tap below, then Allow.",
            )
            Button(onClick = { requestBatteryExemption() }) { Text("Allow background sync") }
        }
        if (!canNotify) {
            Text("Allow notifications so the coach can send you prompts" +
                if (glucose != null) ", and tell you when your glucose readings stop arriving." else ".")
            Button(onClick = { notifyLauncher.launch(Manifest.permission.POST_NOTIFICATIONS) }) { Text("Allow notifications") }
        }
        if (!canUpdate) {
            // Android 17 on a Pixel offers "Always allow"; other versions have a switch, "Allow from this source".
            Text("Let Coach install its own updates. Tap below, then choose \"Always allow\" or turn on \"Allow from this source\", whichever your phone shows.")
            Button(onClick = { startActivity(AppUpdates.allowIntent(this)) }) { Text("Allow updates") }
        }
        problem?.let { Text("Couldn't refresh: $it.", color = MaterialTheme.colorScheme.error) }
        Row {
            Button(onClick = { scope.launch { refresh() } }) { Text("Sync now") }
            Spacer(Modifier.width(12.dp))
            OutlinedButton(onClick = onShowStatus) { Text("Sync status") }
        }
        Row {
            TextButton(onClick = onEditProfile) { Text("Birth year, height and weight") }
            if (Module.MEALS in modules) TextButton(onClick = onEditBudget) { Text("Budget settings") }
        }
        Row {
            if (Module.MEALS in modules) TextButton(onClick = onEditMealTimes) { Text("Meal times") }
            TextButton(onClick = onEditSleepTimes) { Text("Sleep times") }
            if (Module.WALK in modules) TextButton(onClick = onEditWalkTimes) { Text("Walking times") }
        }
        Row {
            TextButton(onClick = { onFeatures(FeaturePages.FEATURES) }) { Text("Features") }
            TextButton(onClick = onReportBug) { Text("Report a bug") }
            onPrivacy?.let { TextButton(onClick = it) { Text("Privacy") } }
        }
    }

    /** Last sync, and the newest sample the server holds per type and source, so a stalled feed stands out. */
    @Composable
    private fun SyncStatusScreen(settings: Settings, onUnpaired: () -> Unit, onBack: () -> Unit) {
        val scope = rememberCoroutineScope()
        var status by remember { mutableStateOf<SyncStatus?>(null) }
        var problem by remember { mutableStateOf<String?>(null) }
        var testSent by remember { mutableStateOf<String?>(null) }
        var update by remember { mutableStateOf<UpdateResult?>(null) }

        suspend fun load() {
            update = UpdatePrefs(this).result
            problem = try {
                status = CoachApi(settings.serverUrl!!, settings.appToken!!).status()
                null
            } catch (e: CancellationException) {
                throw e
            } catch (e: NotPairedException) {
                onUnpaired()
                return
            } catch (e: Exception) {
                e.message ?: e.javaClass.simpleName
            }
        }
        LaunchedEffect(Unit) { load() }

        val now = Instant.now()
        Text("Sync status", style = MaterialTheme.typography.titleLarge)
        Text("Last sync from this phone: " + (settings.lastSync?.let { "${localTime(it)} (${Labels.ago(it, now)})" } ?: "not yet"))
        if (status == null && problem == null) Text("…")
        status?.let { s ->
            Text("Server last heard from the phone: " + (s.lastUpload?.let { "${localTime(it)} (${Labels.ago(it, now)})" } ?: "never"))
            val has = { source: String -> s.sources.any { Labels.source(it.source) == source } }
            val glucose = Module.GLUCOSE in settings.modules && s.sources.any { it.type == SampleType.BLOOD_GLUCOSE.wire }
            for (type in SampleType.entries.filter { glucose || it != SampleType.BLOOD_GLUCOSE }) {
                Text(type.label, style = MaterialTheme.typography.titleMedium)
                val rows = s.sources.filter { it.type == type.wire }
                if (rows.isEmpty()) Text("Nothing yet", style = MaterialTheme.typography.bodyMedium)
                rows.forEach {
                    Text(
                        "${Labels.source(it.source)}: newest ${localTime(it.newest)} (${Labels.ago(it.newest, now)}), ${it.count} records",
                        style = MaterialTheme.typography.bodyMedium,
                    )
                }
            }
            Labels.expectedDelays(fitbit = has("Fitbit"), lingo = glucose && has("Lingo"))?.let {
                Text(it, style = MaterialTheme.typography.bodySmall)
            }
        }
        problem?.let { Text("Couldn't load: $it.", color = MaterialTheme.colorScheme.error) }
        Row {
            Button(onClick = { scope.launch { load() } }) { Text("Refresh") }
            Spacer(Modifier.width(12.dp))
            OutlinedButton(onClick = onBack) { Text("Back") }
        }
        Text("App version", style = MaterialTheme.typography.titleLarge)
        Text("${BuildConfig.VERSION_NAME} (${BuildConfig.VERSION_CODE})")
        Text("Last update: " + (update?.let { "${it.text} ${localTime(it.at)} (${Labels.ago(it.at, now)})" } ?: "none yet"),
            style = MaterialTheme.typography.bodyMedium)
        Text("Notifications", style = MaterialTheme.typography.titleLarge)
        Text(
            "The coach sends prompts down its own connection to the server. " +
                "Ask for a test message to check they reach this phone.",
            style = MaterialTheme.typography.bodyMedium,
        )
        OutlinedButton(onClick = {
            testSent = null
            scope.launch {
                testSent = try {
                    CoachApi(settings.serverUrl!!, settings.appToken!!).testNotification()
                    "Sent. It should appear in a few seconds."
                } catch (e: CancellationException) {
                    throw e
                } catch (e: NotPairedException) {
                    onUnpaired()
                    return@launch
                } catch (e: Exception) {
                    "Couldn't ask the server: ${e.message ?: e.javaClass.simpleName}"
                }
            }
        }) { Text("Send a test notification") }
        testSent?.let { Text(it, style = MaterialTheme.typography.bodyMedium) }
    }

    private fun localTime(t: Instant): String =
        t.atZone(ZoneId.systemDefault()).format(DateTimeFormatter.ofPattern("EEE d MMM HH:mm"))
}
