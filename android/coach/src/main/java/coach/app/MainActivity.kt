package coach.app

import android.content.Intent
import android.graphics.Color
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.FlowRow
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
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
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
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import java.net.UnknownHostException
import java.time.Instant
import java.time.LocalDate
import java.time.LocalTime
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import kotlin.coroutines.cancellation.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

enum class Screen { HOME, MORE, STATUS, PROFILE, BUDGET, MEAL_TIMES, SLEEP_TIMES, WALK_TIMES, CAPTURE, MEALS, EDIT_MEAL, WEIGHT, MISSED_MEAL, BUG_REPORT, PRIVACY, STOP, TURN_OFF, EXPORT, FEATURES, MOVE, SETUP, CHART }

/** For a screen that is light whatever the phone's theme: the clock and the bars' icons are dark, as white ones can't be read on it. */
fun ComponentActivity.darkBarIcons() {
    val light = SystemBarStyle.light(Color.TRANSPARENT, Color.TRANSPARENT)
    enableEdgeToEdge(statusBarStyle = light, navigationBarStyle = light)
}

class MainActivity : ComponentActivity() {
    /** Bumped each time the widget, tile or a meal prompt asks for meal capture, so a running activity reacts too. */
    private var captureRequests by mutableStateOf(0)

    /** The screen a tapped notification asked for, and a count so asking twice for the same screen still reacts. */
    private var openRequest by mutableStateOf<Pair<OpenScreen, Int>?>(null)

    /** The page a tapped reminder asked for ([FeaturePages]), likewise counted. */
    private var pageRequest by mutableStateOf<Pair<String, Int>?>(null)

    /** The link that opened the app on a new phone ([MoveLink], [linkedServer]), until it is dealt with. */
    private var moveUrl by mutableStateOf<String?>(null)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // The app is light or dark as the phone is, and so are the clock and the bars' icons.
        val bars = SystemBarStyle.auto(Color.TRANSPARENT, Color.TRANSPARENT)
        enableEdgeToEdge(statusBarStyle = bars, navigationBarStyle = bars)
        SyncWorker.schedule(this)
        ConnectionService.start(this)
        // Not on recreation (rotation, process restore): the asked-for screen is already showing then.
        if (savedInstanceState == null) handle(intent) else moveUrl = savedInstanceState.getString(MOVE_URL)
        setContent { CoachTheme { Surface { App() } } }
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putString(MOVE_URL, moveUrl)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handle(intent)
    }

    private fun handle(intent: Intent?) {
        when (intent?.action) {
            MealShortcuts.ACTION_LOG_MEAL -> captureRequests++
            Intent.ACTION_VIEW -> moveUrl = intent.dataString
            CoachNotifications.ACTION_OPEN -> {
                val screen = OpenScreen.of(intent.getStringExtra(CoachNotifications.EXTRA_SCREEN))
                openRequest = screen to (openRequest?.second ?: 0) + 1
            }
            // Any app can send this, so only a page of the owner's.
            CoachNotifications.ACTION_PAGE -> intent.getStringExtra(CoachNotifications.EXTRA_PAGE)?.takeIf(FeaturePages::isMine)?.let {
                pageRequest = it to (pageRequest?.second ?: 0) + 1
            }
        }
    }

    @Composable
    private fun App() {
        val status = remember { HealthConnectClient.getSdkStatus(this) }
        if (status != HealthConnectClient.SDK_AVAILABLE) {
            Text("Health Connect isn't available (status $status).", Modifier.safeDrawingPadding().padding(16.dp))
            return
        }
        val settings = remember { Settings(this) }
        var paired by remember { mutableStateOf(settings.paired) }
        var pendingMove by remember { mutableStateOf(settings.move) }
        // Until they have been through the guided setup once, it stands in for Home.
        var setupDue by remember { mutableStateOf(settings.setupDue) }
        // This phone has just been replaced by a new one.
        var movedAway by rememberSaveable { mutableStateOf(false) }
        var screen by rememberSaveable { mutableStateOf(Screen.HOME) }
        // Where leaving that screen goes: Home, or Simple Home's More.
        var cameFrom by rememberSaveable { mutableStateOf(Screen.HOME) }
        fun open(next: Screen) {
            cameFrom = if (screen == Screen.MORE) Screen.MORE else Screen.HOME
            screen = next
        }
        fun leave() {
            screen = cameFrom
            cameFrom = Screen.HOME
        }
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
            settings.keep(now)
        }
        // What's switched on, as last seen until the server says. The screens of the rest are hidden.
        var modules by remember { mutableStateOf(settings.modules) }
        fun switched(now: Modules) {
            modules = now
            settings.modules = now
        }
        // Simple or Full, likewise.
        var home by remember { mutableStateOf(settings.home) }
        fun homeIs(now: HomeChoice) {
            home = now
            settings.home = now
            if (!now.simple) {
                // Full has no More.
                cameFrom = Screen.HOME
                if (screen == Screen.MORE) screen = Screen.HOME
            }
        }
        // The page the features screen starts on.
        var featurePage by rememberSaveable { mutableStateOf(FeaturePages.FEATURES) }
        // The chart shown large.
        var chart by rememberSaveable { mutableStateOf(ChartKind.STEPS) }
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
                cameFrom = Screen.HOME
                screen = if (modules.show(OpenScreen.CAMERA)) Screen.CAPTURE else Screen.HOME
            }
        }
        LaunchedEffect(openRequest) {
            val asked = openRequest?.first ?: return@LaunchedEffect
            cameFrom = Screen.HOME
            screen = when (asked.takeIf(modules::show) ?: OpenScreen.HOME) {
                OpenScreen.CAMERA -> Screen.CAPTURE
                OpenScreen.MEALS -> Screen.MEALS
                OpenScreen.WEIGHT -> Screen.WEIGHT
                OpenScreen.MISSED_MEAL -> Screen.MISSED_MEAL
                // The other app isn't on this phone, or the notification would have opened it.
                OpenScreen.HOME, OpenScreen.GOOGLE_HEALTH, OpenScreen.SAMSUNG_HEALTH -> Screen.HOME
            }
        }
        LaunchedEffect(pageRequest) {
            featurePage = pageRequest?.first ?: return@LaunchedEffect
            cameFrom = Screen.HOME
            screen = Screen.FEATURES
        }
        // The meal being corrected. Not saveable: if Android recreates the screen, the edit falls back to the list.
        var editing by remember { mutableStateOf<Meal?>(null) }
        // Which day the meal list shows; kept while a meal is edited, so Save returns to the same day.
        var mealsYesterday by rememberSaveable { mutableStateOf(false) }
        BackHandler(enabled = screen != Screen.HOME) {
            when {
                screen == Screen.EDIT_MEAL -> screen = Screen.MEALS
                screen == Screen.CAPTURE && missedMealAt != null -> { screen = Screen.MISSED_MEAL; missedMealAt = null }
                else -> leave()
            }
        }
        val scroll = rememberScrollState()
        val updates = rememberCoroutineScope()
        // Simple Home's lists are long, so there each screen starts at its top. So does a chart, which opens from low on Full.
        LaunchedEffect(screen) { if (home.simple || screen == Screen.CHART) scroll.scrollTo(0) }
        // The web pages scroll, and have margins, themselves; whatever is asked in their place doesn't.
        val webPage = screen == Screen.FEATURES && featurePage != FeaturePages.SAY_READING && paired && (consent?.agreed ?: settings.agreed) && consent?.daysOff == null && hasProfile != false &&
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
                cameFrom = Screen.HOME
                screen = Screen.HOME
            }
            if (!paired) {
                val link = MoveLink.parse(moveUrl)
                val nowPaired = {
                    home = settings.home
                    moveUrl = null
                    pendingMove = null
                    movedAway = false
                    setupDue = settings.setupDue
                    paired = true
                }
                when {
                    link != null || pendingMove != null -> NewPhoneScreen(link, pendingMove, keep = { settings.move = it }, onPaired = {
                        settings.pair(it.link.server, it.token)
                        nowPaired()
                    }, onCancel = {
                        settings.move = null
                        pendingMove = null
                        // One that says which server it is still counts.
                        if (link != null) moveUrl = null
                    })
                    movedAway -> MovedScreen()
                    else -> Pairing(settings, linked = linkedServer(moveUrl), onPaired = nowPaired)
                }
                return@Column
            }
            // A link opened on a phone that is paired already, as after going back to the page, has nothing to do.
            LaunchedEffect(moveUrl) { moveUrl = null }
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
            // Known offline too: that nothing reminds them of their medicines has to be said whatever the network does.
            val deletedOn = consent?.deletedOn ?: settings.deletedOn.takeIf { consent == null }
            if (deletedOn != null) {
                var saving by rememberSaveable { mutableStateOf(false) }
                BackHandler(enabled = saving) { saving = false }
                if (saving) ExportScreen(api, unpaired, onDone = { saving = false })
                else TurnedOffScreen(api, deletedOn, unpaired, onSaveCopy = { saving = true }, onBackOn = {
                    answered(it)
                    cameFrom = Screen.HOME
                    screen = Screen.HOME
                    ConnectionService.start(this@MainActivity)
                })
                return@Column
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
            // Whichever screen it opens on: Home's own sync, which also sends them, runs only there.
            LaunchedEffect(api, asked?.agreed) {
                lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) { attempt(unpaired) { WeightUploads.send(this@MainActivity) } }
            }
            // Asked again each time the app is opened: someone else in the circle may have switched one.
            LaunchedEffect(api, asked?.agreed) {
                lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) {
                    attempt(unpaired) { api.modules() }.onSuccess(::switched)
                    attempt(unpaired) { api.home() }.onSuccess(::homeIs)
                }
            }
            // At once, as a sync can take minutes. Not cut short when the app is left; again when the app asks for other health data.
            LaunchedEffect(api, Module.BLOOD_PRESSURE in modules) {
                lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) {
                    updates.launch { PhoneReport.trySend(applicationContext) }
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
                asked?.daysOff != null -> DaysOffScreen(api, asked.daysOff, unpaired, onAnswered = { added, now ->
                    if (added) {
                        settings.sendAgain(asked.daysOff.from)
                        updates.launch { attempt(unpaired) { SyncWorker.syncNow(this@MainActivity) } }
                    }
                    answered(now)
                    cameFrom = Screen.HOME
                    if (now.recount) featurePage = FeaturePages.RECOUNT
                    screen = if (now.recount) Screen.FEATURES else Screen.HOME
                })
                // Once each, and not in the way of a meal being logged.
                newUse != null && screen == Screen.HOME && !askLater -> NewUseScreen(api, asked, newUse, unpaired, onAnswered = ::answered, onLater = { askLater = true })
                screen == Screen.SETUP || setupDue && screen == Screen.HOME -> SetupScreen(modules, toTop = { scroll.scrollTo(0) }, unpaired, onDone = {
                    settings.setupDue = false
                    setupDue = false
                    leave()
                })
                hasProfile == false -> ProfileScreen(api, Module.MEALS in modules, unpaired, onSaved = { hasProfile = true }, onBack = null)
                hasMealTimes == false && Module.MEALS in modules -> MealTimesScreen(api, unpaired, onSaved = { hasMealTimes = true }, onBack = null)
                hasSleepTimes == false -> SleepTimesScreen(api, Module.SLEEP in modules, unpaired, onSaved = { settings.wakeSetting = it.wake; hasSleepTimes = true }, onBack = null)
                screen == Screen.FEATURES && featurePage == FeaturePages.SAY_READING -> SayReadingScreen(api, unpaired,
                    onType = { featurePage = FeaturePages.TYPE_READING },
                    onSaved = { veryHigh -> featurePage = if (veryHigh) FeaturePages.VERY_HIGH else FeaturePages.BLOOD_PRESSURE },
                    onDone = { featurePage = FeaturePages.BLOOD_PRESSURE })
                screen == Screen.FEATURES -> FeaturesScreen(settings.serverUrl!!, settings.appToken!!, featurePage, unpaired,
                    onSayReading = { featurePage = FeaturePages.SAY_READING }, onDone = {
                    leave()
                    // What was switched there shows at once.
                    updates.launch {
                        attempt(unpaired) { api.modules() }.onSuccess(::switched)
                        attempt(unpaired) { api.home() }.onSuccess(::homeIs)
                        attempt(unpaired) { api.consent() }.onSuccess { it?.let(::answered) }
                    }
                })
                screen == Screen.MORE && home.simple -> MoreScreen(modules, withPrivacy = asked != null, open = {
                    missedMealAt = null
                    mealsYesterday = false
                    open(it)
                }, openPage = { featurePage = it; open(Screen.FEATURES) }, onDone = ::leave)
                screen == Screen.WALK_TIMES -> WalkTimesScreen(api, unpaired, onDone = { leave() })
                screen == Screen.STATUS -> SyncStatusScreen(settings, onUnpaired = unpaired, onBack = { leave() })
                screen == Screen.PROFILE -> ProfileScreen(api, Module.MEALS in modules, unpaired, onSaved = { leave() }, onBack = { leave() })
                screen == Screen.BUDGET -> BudgetSettingsScreen(api, unpaired, onDone = { leave() })
                screen == Screen.MEAL_TIMES -> MealTimesScreen(api, unpaired, onSaved = { leave() }, onBack = { leave() })
                screen == Screen.SLEEP_TIMES -> SleepTimesScreen(api, Module.SLEEP in modules, unpaired, onSaved = { settings.wakeSetting = it.wake; leave() }, onBack = { leave() })
                screen == Screen.CAPTURE -> MealCaptureScreen(
                    api,
                    openCamera = captureRequests > cameraRequestsHandled || cameraForMissedMeal,
                    onCameraOpened = { cameraRequestsHandled = captureRequests; cameraForMissedMeal = false },
                    onUnpaired = unpaired,
                    // A missed meal goes back to the rises still waiting.
                    onDone = { if (missedMealAt != null) screen = Screen.MISSED_MEAL else leave(); missedMealAt = null },
                    ai = settings.aiPhotos,
                    at = missedMealAt?.let(OffsetDateTime::parse),
                )
                screen == Screen.MISSED_MEAL -> MissedMealScreen(
                    api, settings.aiPhotos, unpaired,
                    onLogAt = { at, camera -> missedMealAt = at.toString(); cameraForMissedMeal = camera; screen = Screen.CAPTURE },
                    onDone = { leave() },
                )
                screen == Screen.WEIGHT -> WeightScreen(Module.MEALS in modules, unpaired, onDone = { leave() })
                screen == Screen.MOVE -> {
                    var unsent by remember { mutableStateOf(Unsent.on(this@MainActivity)) }
                    // The last chance for what is only on this phone.
                    LaunchedEffect(Unit) {
                        runCatching { SyncWorker.syncNow(this@MainActivity) }.exceptionOrNull()?.let { if (it is CancellationException) throw it }
                        unsent = Unsent.on(this@MainActivity)
                    }
                    MoveScreen(api, settings.serverUrl!!, unsent, unpaired, onMoved = { movedAway = true; unpaired() }, onDone = { leave() })
                }
                screen == Screen.CHART -> ChartScreen(chart, api, withMeals = Module.MEALS in modules, unpaired, onDone = { leave() })
                screen == Screen.BUG_REPORT -> BugReportScreen(api, unpaired, onDone = { leave() })
                screen == Screen.PRIVACY && asked != null -> PrivacyScreen(api, asked, unpaired, onChanged = ::answered,
                    onStop = { screen = Screen.STOP }, onDone = { leave() })
                screen == Screen.STOP -> StopScreen(onStopSharing = { featurePage = FeaturePages.WHO; screen = Screen.FEATURES },
                    onTurnOff = { screen = Screen.TURN_OFF }, onDone = { screen = Screen.PRIVACY })
                screen == Screen.TURN_OFF -> TurnOffScreen(api, unsentNow = { Unsent.on(this@MainActivity) }, unpaired,
                    onOff = {
                        answered(it)
                        MealUploads.queue(this@MainActivity).clear()
                        WeightUploads.queue(this@MainActivity).clear()
                        settings.lastWeight = null
                        CoachNotifications.turnedOff(this@MainActivity)
                    }, onKeep = { leave() })
                screen == Screen.EXPORT -> ExportScreen(api, unpaired, onDone = { leave() })
                screen == Screen.EDIT_MEAL && editing != null -> EditMealScreen(
                    api, editing!!, ai = settings.aiPhotos, onUnpaired = unpaired, onDone = { screen = Screen.MEALS },
                )
                screen == Screen.MEALS || screen == Screen.EDIT_MEAL -> MealsScreen(
                    api, yesterday = mealsYesterday, onDayChange = { mealsYesterday = it }, onUnpaired = unpaired, onEdit = { editing = it; screen = Screen.EDIT_MEAL },
                    onLogMeal = { missedMealAt = null; screen = Screen.CAPTURE }, onBack = { leave() },
                )
                else -> Home(settings, modules, home, people = asked?.people, onUnpaired = unpaired, onShowStatus = { open(Screen.STATUS) },
                    onLogMeal = { missedMealAt = null; open(Screen.CAPTURE) }, onShowMeals = { mealsYesterday = false; open(Screen.MEALS) },
                    onEditProfile = { open(Screen.PROFILE) }, onEditBudget = { open(Screen.BUDGET) },
                    onEditMealTimes = { open(Screen.MEAL_TIMES) }, onEditSleepTimes = { open(Screen.SLEEP_TIMES) },
                    onEditWalkTimes = { open(Screen.WALK_TIMES) },
                    onLogWeight = { open(Screen.WEIGHT) },
                    onAnswerRises = { open(Screen.MISSED_MEAL) },
                    onReportBug = { open(Screen.BUG_REPORT) },
                    onFeatures = { featurePage = it; open(Screen.FEATURES) },
                    onPrivacy = { open(Screen.PRIVACY) }.takeIf { asked != null },
                    onMove = { open(Screen.MOVE) },
                    onSaveCopy = { open(Screen.EXPORT) },
                    onMore = { open(Screen.MORE) },
                    onSetup = { open(Screen.SETUP) },
                    onChart = { chart = it; open(Screen.CHART) })
            }
        }
    }

    @Composable
    private fun Pairing(settings: Settings, linked: String?, onPaired: () -> Unit) {
        val scope = rememberCoroutineScope()
        var server by rememberSaveable(linked) { mutableStateOf(linked ?: settings.serverUrl.orEmpty()) }
        var code by remember { mutableStateOf("") }
        var error by remember { mutableStateOf<String?>(null) }
        var busy by remember { mutableStateOf(false) }

        Text("Type the code you were given", style = MaterialTheme.typography.headlineSmall)
        // Always shown, also when a link filled it in: any web page can open the app with a link to any server.
        OutlinedTextField(
            server, { server = it.trim() }, Modifier.fillMaxWidth(), label = { Text("Server address") },
            singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
        )
        if (server.isEmpty()) Text("Did you get the app from a link? Go back to that page and tap Open the app. The address is then filled in.",
            style = MaterialTheme.typography.bodyMedium)
        OutlinedTextField(
            code, { code = it.filter(Char::isDigit) }, Modifier.fillMaxWidth(), label = { Text("8-digit code") },
            singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword),
        )
        Button(enabled = !busy && server.isNotEmpty() && code.isNotEmpty(), modifier = wide, onClick = {
            busy = true
            error = null
            scope.launch {
                try {
                    val address = serverAddress(server)
                    settings.pair(address, CoachApi(address).pair(code))
                    onPaired()
                } catch (e: CancellationException) {
                    throw e
                } catch (e: UnknownHostException) {
                    error = "Couldn't find that server. Check the address, and that this phone is online."
                } catch (e: Exception) {
                    error = "Couldn't pair: ${e.message ?: e.javaClass.simpleName}"
                } finally {
                    busy = false
                }
            }
        }) { Text("Next") }
        error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        Text("The code works for 10 minutes. Ask for another if it has stopped working.", style = MaterialTheme.typography.bodyMedium)
        Text("Moving from your old phone? On that one, open Move to a new phone, and point this phone's camera at the square.",
            style = MaterialTheme.typography.bodyMedium)
    }

    @Composable
    private fun Home(
        settings: Settings,
        modules: Modules,
        home: HomeChoice,
        people: List<Caregiver>?,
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
        onMove: () -> Unit,
        onSaveCopy: () -> Unit,
        onMore: () -> Unit,
        onSetup: () -> Unit,
        onChart: (ChartKind) -> Unit,
    ) {
        val client = remember { HealthConnectClient.getOrCreate(this) }
        val scope = rememberCoroutineScope()
        val lifecycle = LocalLifecycleOwner.current.lifecycle
        // How many steps of the guided setup are left.
        var setupLeft by remember { mutableStateOf(0) }
        var today by remember { mutableStateOf<Today?>(null) }
        // What this phone's Health Connect has, which shows without the server; null for a moment, until it's read.
        var phone by remember { mutableStateOf<PhoneReadings?>(null) }
        // What Full's charts show, likewise, and from the server what they compare with, null until it says, and the weights.
        var readings by remember { mutableStateOf<HomeReadings?>(null) }
        var usual by remember { mutableStateOf<Usual?>(null) }
        var weights by remember { mutableStateOf<List<Weight>>(emptyList()) }
        // Simple's; Full has [today].
        var activity by remember { mutableStateOf<DayActivity?>(null) }
        // Rises in glucose waiting for an answer, newest first.
        var rises by remember { mutableStateOf<List<Rise>>(emptyList()) }
        // What the user has to do, due now: shown until marked done, so nothing has to be remembered.
        var reminders by remember { mutableStateOf<List<Reminder>>(emptyList()) }
        // The doses due, as this phone knows them, and anyone the owner is a caregiver for who needs checking on.
        val medicinesChanged by DoseReminders.changed.collectAsState()
        val medicines = remember(medicinesChanged, today) { DoseReminders.today(this) }
        val measuring = remember(medicinesChanged, today) { DoseReminders.measuring(this) }
        var alerts by remember { mutableStateOf<List<CareAlert>>(emptyList()) }
        // Kept apart, so a refresh doesn't hide that a dose isn't marked as taken.
        var answerProblem by remember { mutableStateOf<String?>(null) }
        // Whether to ask when to walk: only once the server says the user hasn't chosen yet.
        var askWalkTimes by remember { mutableStateOf(false) }
        // Typed weights the server refused, which no notification could tell of.
        var refusedWeights by remember { mutableStateOf<List<PendingWeight>>(emptyList()) }
        var updated by remember { mutableStateOf<LocalTime?>(null) }
        var problem by remember { mutableStateOf<String?>(null) }
        // Kept apart, so a refresh doesn't hide that someone can still see the data.
        var stopProblem by remember { mutableStateOf<String?>(null) }
        var canFillScreen by remember { mutableStateOf(DoseAlarm.mayFillScreen(this)) }
        val hasHomeScreen = { settings.noHomeScreen || MedicineWidget.isPlaced(this) || !MedicineWidget.canPlace(this) }
        var onHomeScreen by remember { mutableStateOf(hasHomeScreen()) }

        // While this phone's health data goes to the server, which takes many minutes after pairing.
        var syncing by remember { mutableStateOf(false) }

        suspend fun readPhone(granted: Set<String>) {
            val numbers = PhoneReadings.read(client, setOf(SampleType.STEPS, if (home.simple) SampleType.SLEEP else SampleType.BLOOD_GLUCOSE), granted)
            // Shown together: a number that becomes a chart a moment later would move everything under it.
            readings = if (home.simple) null else ChartReader(client, granted).home(withGlucose = Module.GLUCOSE in modules)
            phone = numbers
        }

        /** What Home shows from the server, as it has it now. */
        suspend fun read() {
            val api = CoachApi(settings.serverUrl!!, settings.appToken!!)
            alerts = api.alerts()
            if (home.simple) activity = api.activity()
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
            if (!home.simple) {
                // Likewise: without them the charts still show what the phone has.
                attempt(onUnpaired) { api.usual() }.onSuccess { usual = it }
                attempt(onUnpaired) { api.weights(Charts.WEIGHT_DAYS) }.onSuccess { weights = it }
            }
            updated = LocalTime.now()
        }

        /** Shows what the phone and then the server has, then syncs and shows what that brought: nobody waits for a long sync to see their data. */
        suspend fun refresh() {
            canFillScreen = DoseAlarm.mayFillScreen(this)
            onHomeScreen = hasHomeScreen()
            setupLeft = PhoneSetup.of(this, modules).left.size
            val granted = client.permissionController.getGrantedPermissions()
            readPhone(granted)
            refusedWeights = WeightUploads.queue(this).refused()
            problem = try {
                try {
                    read()
                } catch (e: CancellationException) {
                    throw e
                } catch (e: NotPairedException) {
                    throw e
                } catch (e: Exception) {
                    // Out of reach, say: the sync says so, and still queues.
                }
                syncing = true
                try {
                    // Runs as background work, so leaving the app or locking the screen doesn't cut a long first sync short.
                    SyncWorker.syncNow(this)
                } finally {
                    syncing = false
                }
                // What came may have done a step, or added the watch's.
                setupLeft = PhoneSetup.of(this, modules).left.size
                readPhone(granted)
                read()
                null
            } catch (e: CancellationException) {
                throw e
            } catch (e: NotPairedException) {
                onUnpaired()
                return
            } catch (e: Exception) {
                e.message ?: e.javaClass.simpleName
            }
            refusedWeights = WeightUploads.queue(this).refused()
        }

        LaunchedEffect(home.simple, Module.BLOOD_PRESSURE in modules, Module.GLUCOSE in modules) { lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) { refresh() } }

        if (home.simple) Greeting(home.name)
        SyncSign(syncing, first = settings.lastSync == null)
        alerts.forEach { alert ->
            CareAlertCard(alert, ZoneId.systemDefault()) { answer ->
                scope.launch {
                    val api = CoachApi(settings.serverUrl!!, settings.appToken!!)
                    val sent = attempt(onUnpaired) { api.answerAlert(alert, answer) }.onFailure {
                        // Refused because it changed meanwhile: what it is now says why.
                        if (it !is NotPairedException && it !is ServerError) answerProblem = "Couldn't send your answer: ${it.reason()}. Try again."
                    }
                    if (sent.isSuccess) answerProblem = null
                    attempt(onUnpaired) { api.alerts() }.onSuccess { alerts = it }
                }
            }
        }
        if (Module.MEDICATION in modules) {
            MedicinesDue(medicines, LocalDate.now()) { dose, taken -> DoseReminders.answer(this, dose.id, taken) }
            var isHolding by remember { mutableStateOf(false) }
            LaunchedEffect(medicinesChanged) {
                // Most are sent within a moment.
                delay(5_000)
                isHolding = DoseReminders.isHolding(this@MainActivity)
            }
            if (isHolding) Text("Your answer is kept on this phone, and sent as soon as there's a connection.")
        }
        // A plain one is about a watch or band, which needs no feature.
        MeasureDue(measuring.filter { it.plain || Module.BLOOD_PRESSURE in modules }, { r ->
            r.page?.let(onFeatures) ?: r.app?.app?.let(packageManager::getLaunchIntentForPackage)?.let(::startActivity)
        }) { reminder, skipped -> DoseReminders.skip(this, reminder.id, skipped) }
        answerProblem?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        if (refusedWeights.isNotEmpty()) {
            val told = {
                refusedWeights.forEach { WeightUploads.queue(this).told(it.id) }
                refusedWeights = emptyList()
            }
            Text(WeightInput.REFUSED, style = MaterialTheme.typography.titleMedium)
            Text(WeightInput.AFTER_REFUSED, style = MaterialTheme.typography.bodyMedium)
            Button(onClick = { told(); onLogWeight() }) { Text("Type it in again") }
            OutlinedButton(onClick = told) { Text("OK") }
        }
        reminders.forEach { reminder ->
            Text(reminder.title, style = MaterialTheme.typography.titleMedium)
            Text(reminder.body, style = MaterialTheme.typography.bodyMedium)
            val page = reminder.page
            if (page != null) Button(onClick = { onFeatures(page) }) { Text(reminder.pageButton) }
            if (reminder.canDismiss) OutlinedButton(onClick = {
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
            }) { Text(if (reminder.added != null) "That's fine" else if (reminder.about != null) "OK" else "Done") }
            reminder.added?.let { person ->
                OutlinedButton(onClick = {
                    scope.launch {
                        attempt(onUnpaired) { CoachApi(settings.serverUrl!!, settings.appToken!!).stopSharing(person.id) }
                            .onSuccess { onFeatures(FeaturePages.stopped(person.id)) }
                            .onFailure { if (it !is NotPairedException) stopProblem = "Couldn't stop sharing with ${person.name}: ${it.reason()}. Try again." }
                    }
                }) { Text("Stop sharing with ${person.name}", color = MaterialTheme.colorScheme.error) }
            }
        }
        stopProblem?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        if ((home.simple || Module.MEDICATION in modules) && people?.isEmpty() == true) NobodyIsTold { onFeatures(FeaturePages.ADD) }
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
        // Null for someone without a sensor, or whose sensor has been quiet for a month.
        val glucose = phone?.glucose(today)?.takeIf { Module.GLUCOSE in modules }
        if (home.simple) TodaySoFar(DayActivity.of(phone, activity), onSteps = { onChart(ChartKind.STEPS) }.takeIf { phone?.steps != null },
            onSleep = { onChart(ChartKind.SLEEP) }.takeIf { phone?.sleep != null }) else {
            Text("Today", style = MaterialTheme.typography.titleLarge)
            if (Module.MEALS in modules) {
                today?.let { BudgetLines(it.budget, hasWatch = it.hasWatch) } ?: Text("…", style = MaterialTheme.typography.displaySmall)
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
            // Without a chart, as where the phone may not read them, the number alone.
            val steps = phone?.steps(today)
            if (readings?.steps == null) {
                Text(steps?.let(Labels::steps) ?: "…", style = MaterialTheme.typography.headlineMedium)
                Labels.stepsFrom(updated?.takeIf { steps != null && phone?.steps == null }?.format(DateTimeFormatter.ofPattern("HH:mm")), today?.stepsDelay)?.let {
                    Text(it, style = MaterialTheme.typography.bodySmall)
                }
            }
            if (glucose != null && readings?.glucose == null) {
                Text("Glucose", style = MaterialTheme.typography.titleLarge)
                Text("${Labels.glucose(glucose.mgDl)} mg/dL", style = MaterialTheme.typography.displaySmall)
                Text(
                    "${Labels.glucoseAge(glucose.time, Instant.now())} (${localTime(glucose.time)})." +
                        if (Labels.source(glucose.source) == "Lingo") " Lingo sends readings about 3 h late, and stops at 200." else "",
                    style = MaterialTheme.typography.bodySmall,
                )
            }
            readings?.let { HomeCharts(it, glucose, weights, usual, onOpen = onChart) }
        }
        if (setupLeft > 0) BigRow("Set up this phone", if (setupLeft == 1) "1 step left" else "$setupLeft steps left", onSetup)
        if (Module.MEDICATION in modules && !canFillScreen) {
            Text("Let medicine reminders fill the screen, so you see them on a locked phone. Tap below, then turn on the switch.")
            Button(onClick = { startActivity(DoseAlarm.allowIntent(this)) }) { Text("Allow full screen") }
        }
        val measures = remember(medicinesChanged) { DoseReminders.plan(this)?.measuring?.on == true } && Module.BLOOD_PRESSURE in modules
        if ((Module.MEDICATION in modules || measures) && !onHomeScreen) {
            Text(if (Module.MEDICATION in modules) "Put your next medicine on this phone's home screen, with a button for when you've taken it."
                else "Put your reminders to measure blood pressure on this phone's home screen.")
            Button(onClick = { MedicineWidget.place(this) }) { Text("Put it there") }
            TextButton(onClick = { settings.noHomeScreen = true; onHomeScreen = true }) { Text("No thanks") }
        }
        problem?.let { Text("Couldn't refresh: $it.", color = MaterialTheme.colorScheme.error) }
        if (home.simple) {
            Column {
                BigRow("Who can see my data", people?.let { if (it.isEmpty()) "Nobody else" else if (it.size == 1) "1 person" else "${it.size} people" }) { onFeatures(FeaturePages.WHO) }
                BigRow("More", "Settings, privacy and help", onMore)
            }
            return
        }
        // Not Row: it squeezes the last button to one letter a line when they don't all fit.
        FlowRow(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            Button(enabled = !syncing, onClick = { scope.launch { refresh() } }) { Text("Sync now") }
            OutlinedButton(onClick = onShowStatus) { Text("Sync status") }
        }
        FlowRow {
            TextButton(onClick = onEditProfile) { Text("Birth year, height and weight") }
            if (Module.MEALS in modules) TextButton(onClick = onEditBudget) { Text("Budget settings") }
        }
        FlowRow {
            if (Module.MEALS in modules) TextButton(onClick = onEditMealTimes) { Text("Meal times") }
            TextButton(onClick = onEditSleepTimes) { Text("Sleep times") }
            if (Module.WALK in modules) TextButton(onClick = onEditWalkTimes) { Text("Walking times") }
        }
        FlowRow {
            if (Module.MEDICATION in modules) {
                TextButton(onClick = { onFeatures(FeaturePages.MEDICINES) }) { Text("My medicines") }
                TextButton(onClick = { onFeatures(FeaturePages.REMINDERS) }) { Text("My reminders") }
            }
            if (Module.BLOOD_PRESSURE in modules) TextButton(onClick = { onFeatures(FeaturePages.BLOOD_PRESSURE) }) { Text("My blood pressure") }
            TextButton(onClick = { onFeatures(FeaturePages.LAB_REPORTS) }) { Text("My lab reports") }
        }
        FlowRow {
            TextButton(onClick = { onFeatures(FeaturePages.FEATURES) }) { Text("Features") }
            onPrivacy?.let { TextButton(onClick = it) { Text("Privacy") } }
        }
        FlowRow {
            TextButton(onClick = { onFeatures(FeaturePages.WHO) }) { Text("Who can see my data") }
            TextButton(onClick = { onFeatures(FeaturePages.HOME) }) { Text("Simple or Full Home") }
        }
        TextButton(onClick = onReportBug) { Text("Something isn't working") }
        TextButton(onClick = { onFeatures(FeaturePages.PREFERENCES) }) { Text("Text or voice, and quiet hours") }
        TextButton(onClick = onSaveCopy) { Text("Save a copy of my data") }
        TextButton(onClick = onMove) { Text("Move to a new phone") }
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
            Text("Phone last sent data: " + (s.lastUpload?.let { "${localTime(it)} (${Labels.ago(it, now)})" } ?: "never"))
            for (type in Sync.listed(settings.modules, s.sources.map { it.type }.toSet(), s.hasWatch)) {
                Text(type.label, style = MaterialTheme.typography.titleMedium)
                val rows = s.sources.filter { it.type == type.wire }
                if (rows.isEmpty()) Text("Nothing in the last 30 days", style = MaterialTheme.typography.bodyMedium)
                rows.forEach {
                    Text(
                        "${Labels.source(it.source)}: newest ${localTime(it.newest)} (${Labels.ago(it.newest, now)}), ${it.count} records",
                        style = MaterialTheme.typography.bodyMedium,
                    )
                }
            }
            Labels.expectedDelays(s.delays)?.let {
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

    private companion object {
        const val MOVE_URL = "move_url"
    }
}
