package coach.app

import android.content.Intent
import android.graphics.Color
import android.os.Bundle
import android.util.Log
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.health.connect.client.HealthConnectClient
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import java.time.Instant
import java.time.LocalDate
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import kotlin.coroutines.cancellation.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

enum class Screen { HOME, MORE, PROFILE, BUDGET, MEAL_TIMES, SLEEP_TIMES, WALK_TIMES, CAPTURE, MEALS, EDIT_MEAL, WEIGHT, MISSED_MEAL, BUG_REPORT, PRIVACY, STOP, TURN_OFF, EXPORT, FEATURES, MOVE, SETUP, HOME_CHOICE, ADD_CALORIES, GLUCOSE_LATE, CHART }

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

    /** The meal to change again, from a notification that a change to it was refused, likewise counted. */
    private var mealRequest by mutableStateOf<Pair<String, Int>?>(null)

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
        setContent { CoachTheme { Surface(color = MaterialTheme.colorScheme.background) { App() } } }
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
            CoachNotifications.ACTION_MEAL -> intent.getStringExtra(CoachNotifications.EXTRA_MEAL)?.let { mealRequest = it to (mealRequest?.second ?: 0) + 1 }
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
        // Goes up with each "Change it again": that meal may be open already, showing what it was before someone else changed it.
        var editRequest by remember { mutableStateOf(0) }
        /** Opens meal [id] after a change to it was refused; the list, if the phone has nothing of it any more. */
        fun changeAgain(id: String) {
            cameFrom = Screen.HOME
            val meal = MealUploads.toChangeAgain(this, id)
            editing = meal
            editRequest++
            mealsYesterday = meal != null && MealTime(meal.time, ZonedDateTime.now()).isYesterday
            screen = if (Module.MEALS !in modules) Screen.HOME else if (meal == null) Screen.MEALS else Screen.EDIT_MEAL
        }
        LaunchedEffect(mealRequest) { mealRequest?.let { changeAgain(it.first) } }
        // The waiting meal whose calories are being added, and the screen that goes back to.
        var addingTo by rememberSaveable { mutableStateOf<String?>(null) }
        var addingFrom by rememberSaveable { mutableStateOf(Screen.HOME) }
        // Where the setting for late glucose was opened: its chart, or a list of settings, null.
        var lateFrom by rememberSaveable { mutableStateOf<Screen?>(null) }
        fun leaveLate() {
            lateFrom?.let { screen = it } ?: leave()
            lateFrom = null
        }
        fun addCalories(meal: PendingMeal) {
            addingTo = meal.id
            addingFrom = screen
            screen = Screen.ADD_CALORIES
        }
        BackHandler(enabled = screen != Screen.HOME) {
            when {
                screen == Screen.EDIT_MEAL -> screen = Screen.MEALS
                screen == Screen.ADD_CALORIES -> screen = addingFrom
                screen == Screen.GLUCOSE_LATE -> leaveLate()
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
            // Around the server's pages it is their own colour, until they have this look too (#277).
            Modifier.fillMaxSize().background(if (webPage) MaterialTheme.colorScheme.surface else MaterialTheme.colorScheme.background).safeDrawingPadding().then(if (webPage) Modifier else Modifier.verticalScroll(scroll).padding(16.dp)),
            verticalArrangement = Arrangement.spacedBy(GAP),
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
                if (consentProblem == null) Text("…") else {
                    Problem("Couldn't reach the server: $consentProblem.")
                    Button(onClick = { consentTries++ }) { Text("Try again") }
                }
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
                    attempt(unpaired) { homeNow(api, settings) }.onSuccess(::homeIs)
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
            // For Privacy and who can see the data, also without a connection.
            val choices = asked ?: remember { SavedAnswers.on(this@MainActivity).read(Answer.CONSENT, Consent::parse) }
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
                        attempt(unpaired) { homeNow(api, settings) }.onSuccess(::homeIs)
                        attempt(unpaired) { api.consent() }.onSuccess { it?.let(::answered) }
                    }
                })
                screen == Screen.MORE && home.simple -> MoreScreen(modules, open = {
                    missedMealAt = null
                    mealsYesterday = false
                    open(it)
                }, openPage = { featurePage = it; open(Screen.FEATURES) }, onDone = ::leave)
                screen == Screen.HOME_CHOICE -> HomeChoiceScreen(home.simple, onPick = { simple ->
                    settings.homeToSend = simple
                    homeIs(home.copy(simple = simple))
                    cameFrom = Screen.HOME
                    screen = Screen.HOME
                    // Without a connection it is sent later.
                    updates.launch { attempt(unpaired) { homeNow(api, settings) }.onSuccess(::homeIs) }
                }, onDone = ::leave)
                screen == Screen.WALK_TIMES -> WalkTimesScreen(api, unpaired, onDone = { leave() })
                screen == Screen.GLUCOSE_LATE -> GlucoseLateScreen(settings.glucoseLate, onSave = { settings.glucoseLate = it; leaveLate() }, onDone = ::leaveLate)
                screen == Screen.PROFILE -> ProfileScreen(api, Module.MEALS in modules, unpaired, onSaved = { leave() }, onBack = { leave() })
                screen == Screen.BUDGET -> BudgetSettingsScreen(api, unpaired, onDone = { leave() })
                screen == Screen.MEAL_TIMES -> MealTimesScreen(api, unpaired, onSaved = { leave() }, onBack = { leave() })
                screen == Screen.SLEEP_TIMES -> SleepTimesScreen(api, Module.SLEEP in modules, unpaired, onSaved = { settings.wakeSetting = it.wake; leave() }, onBack = { leave() })
                screen == Screen.CAPTURE -> MealCaptureScreen(
                    openCamera = captureRequests > cameraRequestsHandled || cameraForMissedMeal,
                    onCameraOpened = { cameraRequestsHandled = captureRequests; cameraForMissedMeal = false },
                    onUnpaired = unpaired,
                    // A missed meal goes back to the rises still waiting.
                    onDone = { if (missedMealAt != null) screen = Screen.MISSED_MEAL else leave(); missedMealAt = null },
                    ai = settings.aiPhotos,
                    at = missedMealAt?.let(OffsetDateTime::parse),
                    onShowMeals = { yesterday -> missedMealAt = null; mealsYesterday = yesterday; screen = Screen.MEALS },
                )
                screen == Screen.ADD_CALORIES && addingTo != null -> AddCaloriesScreen(addingTo!!, unpaired, onDone = { screen = addingFrom })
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
                screen == Screen.CHART -> ChartScreen(chart, api, withMeals = Module.MEALS in modules, unpaired, onLate = { lateFrom = Screen.CHART; screen = Screen.GLUCOSE_LATE }, onDone = { leave() })
                screen == Screen.BUG_REPORT -> BugReportScreen(api, unpaired, onDone = { leave() })
                screen == Screen.PRIVACY && choices == null -> {
                    // Only until the server has been asked once since pairing.
                    PageTitle("Privacy")
                    Text("Your choices can't be shown: there's no connection. Try again later.")
                    OutlinedButton(onClick = { leave() }) { Text("Back") }
                }
                screen == Screen.PRIVACY -> PrivacyScreen(api, choices!!, unpaired, onChanged = ::answered,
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
                screen == Screen.EDIT_MEAL && editing != null -> key(editRequest) {
                    EditMealScreen(editing!!, ai = settings.aiPhotos, onUnpaired = unpaired, onDone = { screen = Screen.MEALS })
                }
                screen == Screen.MEALS || screen == Screen.EDIT_MEAL -> MealsScreen(
                    api, yesterday = mealsYesterday, onDayChange = { mealsYesterday = it }, onUnpaired = unpaired, onEdit = { editing = it; screen = Screen.EDIT_MEAL }, onAddCalories = ::addCalories,
                    onLogMeal = { missedMealAt = null; screen = Screen.CAPTURE }, onBack = { leave() },
                )
                else -> Home(settings, modules, home, people = choices?.people, onUnpaired = unpaired,
                    onLogMeal = { missedMealAt = null; open(Screen.CAPTURE) }, onShowMeals = { mealsYesterday = false; open(Screen.MEALS) },
                    onAddCalories = ::addCalories, onChangeAgain = ::changeAgain,
                    onEditProfile = { open(Screen.PROFILE) }, onEditBudget = { open(Screen.BUDGET) },
                    onEditMealTimes = { open(Screen.MEAL_TIMES) }, onEditSleepTimes = { open(Screen.SLEEP_TIMES) },
                    onEditWalkTimes = { open(Screen.WALK_TIMES) },
                    onLogWeight = { open(Screen.WEIGHT) },
                    onAnswerRises = { open(Screen.MISSED_MEAL) },
                    onReportBug = { open(Screen.BUG_REPORT) },
                    onFeatures = { featurePage = it; open(Screen.FEATURES) },
                    onPrivacy = { open(Screen.PRIVACY) },
                    onMove = { open(Screen.MOVE) },
                    onSaveCopy = { open(Screen.EXPORT) },
                    onMore = { open(Screen.MORE) },
                    onSetup = { open(Screen.SETUP) },
                    onSwitchHome = { open(Screen.HOME_CHOICE) },
                    onGlucoseLate = { open(Screen.GLUCOSE_LATE) },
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

        PageTitle("Type the code you were given")
        // Always shown, also when a link filled it in: any web page can open the app with a link to any server.
        Field(
            server, { server = it.trim() }, Modifier.fillMaxWidth(), label = "Server address",
            singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
        )
        if (server.isEmpty()) Text("Did you get the app from a link? Go back to that page and tap Open the app. The address is then filled in.",
            style = MaterialTheme.typography.bodyMedium)
        Field(
            code, { code = it.filter(Char::isDigit) }, Modifier.fillMaxWidth(), label = "8-digit code",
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
                } catch (e: OutOfReachException) {
                    error = "Couldn't reach that server. Check the address, and that this phone is online."
                } catch (e: Exception) {
                    error = "Couldn't pair: ${e.reason()}"
                } finally {
                    busy = false
                }
            }
        }) { Text("Next") }
        error?.let { Problem(it) }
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
        onLogMeal: () -> Unit,
        onShowMeals: () -> Unit,
        onAddCalories: (PendingMeal) -> Unit,
        onChangeAgain: (mealId: String) -> Unit,
        onEditProfile: () -> Unit,
        onEditBudget: () -> Unit,
        onEditMealTimes: () -> Unit,
        onEditSleepTimes: () -> Unit,
        onEditWalkTimes: () -> Unit,
        onLogWeight: () -> Unit,
        onAnswerRises: () -> Unit,
        onReportBug: () -> Unit,
        onFeatures: (String) -> Unit,
        onPrivacy: () -> Unit,
        onMove: () -> Unit,
        onSaveCopy: () -> Unit,
        onMore: () -> Unit,
        onSetup: () -> Unit,
        onSwitchHome: () -> Unit,
        onGlucoseLate: () -> Unit,
        onChart: (ChartKind) -> Unit,
    ) {
        val client = remember { HealthConnectClient.getOrCreate(this) }
        val scope = rememberCoroutineScope()
        val lifecycle = LocalLifecycleOwner.current.lifecycle
        // How many steps of the guided setup are left.
        var setupLeft by remember { mutableStateOf(0) }
        // Goes on by the minute, as the day starts afresh at midnight.
        var now by remember { mutableStateOf(ZonedDateTime.now()) }
        LaunchedEffect(Unit) {
            lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) {
                while (true) {
                    now = ZonedDateTime.now()
                    delay(60_000)
                }
            }
        }
        // What the server last said, kept on the phone: it shows at once, and a refresh that fails leaves it (#179).
        val answersChanged by SavedAnswers.changed.collectAsState()
        val answers = remember { SavedAnswers.on(this) }
        val today = remember(answersChanged) { answers.read(Answer.TODAY, Today::parse) }
        // Simple's; Full has [today].
        val activity = remember(answersChanged) { answers.read(Answer.ACTIVITY, DayActivity::parse) }
        // What the user has to do, due now: shown until marked done, so nothing has to be remembered.
        val reminders = remember(answersChanged) { answers.read(Answer.REMINDERS) { it.list("reminders", Reminder::parse) }.orEmpty() }
        val alerts = remember(answersChanged) { answers.read(Answer.ALERTS) { it.list("alerts", CareAlert::parse) }.orEmpty() }
        // The day's meals, also those still on the phone.
        val mealsChanged by MealUploads.changed.collectAsState()
        val waiting = remember(answersChanged, mealsChanged) { MealUploads.queue(this).pending() }
        val served = remember(answersChanged, mealsChanged) { MealUploads.saved(this) }
        // Changes to meals that the server refused, which no notification could tell of.
        val refusedChanges = remember(answersChanged, mealsChanged) { if (CoachNotifications.canTell(this)) emptyList() else MealUploads.queue(this).refused() }
        val day = DayOfMeals.of(served, waiting, now.toLocalDate(), now.toLocalDate(), now.zone)
        // Rises in glucose waiting for an answer, newest first.
        val rises = remember(answersChanged) { answers.read(Answer.RISES) { it.list("rises", Rise::parse) }.orEmpty() }
            .let { all -> Rise.open(all, served?.meals.orEmpty().map { it.time.toInstant() } + waiting.map { it.time.toInstant() }, now.toInstant()) }
        // What this phone's Health Connect has, which shows without the server.
        var phone by remember { mutableStateOf(PhoneReadings.latest(LocalDate.now())) }
        // What Full's charts show, likewise, and from the server what they compare with, and the weights.
        var readings by remember { mutableStateOf(ChartReader.latest(LocalDate.now())) }
        val usual = remember(answersChanged) { answers.read(Answer.CHARTS, Usual::parse) }
        val weights = remember(answersChanged) { answers.read(Answer.WEIGHTS) { it.list("weights", Weight::of) }.orEmpty() }
        // The doses due, as this phone knows them, and anyone the owner is a caregiver for who needs checking on.
        val medicinesChanged by DoseReminders.changed.collectAsState()
        val medicines = remember(medicinesChanged, now) { DoseReminders.today(this) }
        val measuring = remember(medicinesChanged, now) { DoseReminders.measuring(this) }
        // Kept apart, so a refresh doesn't hide that a dose isn't marked as taken.
        var answerProblem by remember { mutableStateOf<String?>(null) }
        // Whether to ask when to walk: only once the server says the user hasn't chosen yet.
        var askWalkTimes by remember { mutableStateOf(false) }
        // Typed weights the server refused, which no notification could tell of.
        var refusedWeights by remember { mutableStateOf<List<PendingWeight>>(emptyList()) }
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

        /** Asks the server for all of it again. */
        suspend fun refreshAnswers() {
            SavedAnswers.refresh(this, SavedAnswers.ofHome(modules))
            attempt(onUnpaired) { CoachApi(settings.serverUrl!!, settings.appToken!!).walkTimes() }.onSuccess { askWalkTimes = it == null }
        }

        /** Shows what the phone and then the server has, then syncs and shows what that brought: nobody waits for a long sync to see their data. */
        suspend fun refresh() {
            canFillScreen = DoseAlarm.mayFillScreen(this)
            onHomeScreen = hasHomeScreen()
            setupLeft = PhoneSetup.of(this, modules).left.size
            val granted = client.permissionController.getGrantedPermissions()
            readPhone(granted)
            refusedWeights = WeightUploads.queue(this).refused()
            try {
                try {
                    refreshAnswers()
                } catch (e: CancellationException) {
                    throw e
                } catch (e: NotPairedException) {
                    throw e
                } catch (e: Exception) {
                    // Out of reach, say: the sync still queues.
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
                refreshAnswers()
            } catch (e: CancellationException) {
                throw e
            } catch (e: NotPairedException) {
                onUnpaired()
                return
            } catch (e: Exception) {
                // Not on screen: the owner can do nothing about it, and the next sync tries again.
                Log.w("Home", "refresh failed", e)
            }
            refusedWeights = WeightUploads.queue(this).refused()
        }

        LaunchedEffect(home.simple, modules) { lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) { refresh() } }

        // What is due, in the order it is shown below. The first has the screen's one filled button.
        // A plain one is about a watch or band, which needs no feature.
        val measures = measuring.filter { it.plain || Module.BLOOD_PRESSURE in modules }
        val withMedicines = Module.MEDICATION in modules
        val remindsToMeasure = remember(medicinesChanged) { DoseReminders.plan(this)?.measuring?.on == true } && Module.BLOOD_PRESSURE in modules
        val asksToWalk = askWalkTimes && Module.WALK in modules
        val asksFullScreen = withMedicines && !canFillScreen
        val offersHomeScreen = (withMedicines || remindsToMeasure) && !onHomeScreen
        val main = mainOnHome(alerts, if (withMedicines) medicines.doses else emptyList(), measures,
            listOfNotNull(HomeAsk.WEIGHT.takeIf { refusedWeights.isNotEmpty() }) + refusedChanges.filter { !it.isGone }, reminders,
            listOfNotNull(HomeAsk.WALK.takeIf { asksToWalk }, HomeAsk.MEAL.takeIf { !home.simple && Module.MEALS in modules },
                HomeAsk.FULL_SCREEN.takeIf { asksFullScreen }, HomeAsk.HOME_SCREEN.takeIf { offersHomeScreen }))

        if (home.simple) Greeting(home.name)
        if (settings.lastSync == null) FirstSyncSign(syncing)
        alerts.forEach { alert ->
            CareAlertCard(alert, ZoneId.systemDefault(), isMain = alert == main) { answer ->
                scope.launch {
                    val api = CoachApi(settings.serverUrl!!, settings.appToken!!)
                    val sent = attempt(onUnpaired) { api.answerAlert(alert, answer) }.onFailure {
                        // Refused because it changed meanwhile: what it is now says why.
                        if (it !is NotPairedException && it !is ServerError) answerProblem = "Couldn't send your answer: ${it.reason()}. Try again."
                    }
                    if (sent.isSuccess) {
                        answerProblem = null
                        answers.change(Answer.ALERTS) { CareAlert.answered(it, alert, answer, Instant.now()) }
                    }
                    attempt(onUnpaired) { SavedAnswers.refresh(this@MainActivity, listOf(Answer.ALERTS)) }
                }
            }
        }
        if (withMedicines) {
            MedicinesDue(medicines, LocalDate.now(), main) { dose, taken -> DoseReminders.answer(this, dose.id, taken) }
        }
        MeasureDue(measures, { r ->
            r.page?.let(onFeatures) ?: r.app?.app?.let(packageManager::getLaunchIntentForPackage)?.let(::startActivity)
        }, main) { reminder, skipped -> DoseReminders.skip(this, reminder.id, skipped) }
        answerProblem?.let { Problem(it) }
        if (refusedWeights.isNotEmpty()) {
            val told = {
                refusedWeights.forEach { WeightUploads.queue(this).told(it.id) }
                refusedWeights = emptyList()
            }
            Card {
                CardTitle(WeightInput.REFUSED)
                Text(WeightInput.AFTER_REFUSED)
                Button(onClick = { told(); onLogWeight() }, isFilled = main == HomeAsk.WEIGHT) { Text("Type it in again") }
                OutlinedButton(onClick = told) { Text("OK") }
            }
        }
        refusedChanges.forEach { change -> RefusedChangeCard(change, isMain = change == main, onAgain = { onChangeAgain(change.id) }, onOk = { MealUploads.told(this, change.id) }) }
        reminders.forEach { reminder -> Card {
            CardTitle(reminder.title)
            Text(reminder.body)
            val page = reminder.page
            if (page != null) Button(onClick = { onFeatures(page) }, isFilled = reminder == main) { Text(reminder.pageButton) }
            if (reminder.canDismiss) OutlinedButton(onClick = {
                scope.launch {
                    try {
                        CoachApi(settings.serverUrl!!, settings.appToken!!).reminderDone(reminder.id)
                        answers.change(Answer.REMINDERS) { o -> o.each("reminders") { it.takeIf { it.getString("id") != reminder.id } } }
                        answerProblem = null
                    } catch (e: CancellationException) {
                        throw e
                    } catch (e: NotPairedException) {
                        onUnpaired()
                    } catch (e: Exception) {
                        answerProblem = "Couldn't send your answer: ${e.reason()}. Try again."
                    }
                }
            }) { Text(if (reminder.added != null) "That's fine" else if (reminder.about != null) "OK" else "Done") }
            reminder.added?.let { person ->
                StopButton("Stop sharing with ${person.name}") {
                    scope.launch {
                        attempt(onUnpaired) { CoachApi(settings.serverUrl!!, settings.appToken!!).stopSharing(person.id) }
                            .onSuccess { onFeatures(FeaturePages.stopped(person.id)) }
                            .onFailure { if (it !is NotPairedException) stopProblem = "Couldn't stop sharing with ${person.name}: ${it.reason()}. Try again." }
                    }
                }
            }
        } }
        stopProblem?.let { Problem(it) }
        if ((home.simple || Module.MEDICATION in modules) && people?.isEmpty() == true) NobodyIsTold { onFeatures(FeaturePages.ADD) }
        if (asksToWalk) Card {
            CardTitle("When would you like to walk?")
            Text("Pick one or more times and the coach reminds you.")
            Button(onClick = onEditWalkTimes, isFilled = main == HomeAsk.WALK) { Text("Pick times") }
            OutlinedButton(onClick = {
                scope.launch {
                    try {
                        CoachApi(settings.serverUrl!!, settings.appToken!!).saveWalkTimes(emptyList())
                        askWalkTimes = false
                        answerProblem = null
                    } catch (e: CancellationException) {
                        throw e
                    } catch (e: NotPairedException) {
                        onUnpaired()
                    } catch (e: Exception) {
                        answerProblem = "Couldn't send your answer: ${e.reason()}. Try again."
                    }
                }
            }) { Text("No reminder") }
        }
        // Null for someone without a sensor, or whose sensor has been quiet for a month.
        val glucose = phone.glucose(today)?.takeIf { Module.GLUCOSE in modules }
        val numbers = phone.takeIf { it.date == now.toLocalDate() } ?: PhoneReadings(now.toLocalDate())
        val uncounted = if (Module.MEALS in modules) DayOfMeals.uncounted(waiting, now.toInstant(), now.zone) else emptyList()
        if (home.simple) {
            if (uncounted.isNotEmpty()) Card { UncountedMeals(uncounted, onAddCalories) }
            TodaySoFar(DayActivity.of(numbers, activity), onSteps = { onChart(ChartKind.STEPS) }.takeIf { numbers.steps != null },
                onSleep = { onChart(ChartKind.SLEEP) }.takeIf { numbers.sleep != null })
        } else {
            PageTitle("Today")
            if (Module.MEALS in modules) Card {
                if (served == null && waiting.isEmpty()) Text("…", style = MaterialTheme.typography.displaySmall)
                else BudgetLines(day.budget, hasWatch = today?.hasWatch == true)
                UncountedMeals(uncounted, onAddCalories)
                SideBySide {
                    Button(onClick = onLogMeal, isFilled = main == HomeAsk.MEAL) { Text("Log a meal") }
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
            val steps = numbers.steps(today)
            if (readings?.steps == null) Card {
                Text(steps?.let(Labels::steps) ?: "…", style = MaterialTheme.typography.displaySmall)
                Labels.stepsFrom(answers.time(Answer.TODAY)?.takeIf { steps != null && numbers.steps == null }?.atZone(now.zone)?.format(DateTimeFormatter.ofPattern("HH:mm")), today?.stepsDelay)?.let {
                    Text(it, style = MaterialTheme.typography.bodySmall)
                }
            }
            if (glucose != null && readings?.glucose == null) Card {
                Text("Glucose", fontWeight = FontWeight.Bold)
                Text("${Labels.glucose(glucose.mgDl)} mg/dL", style = MaterialTheme.typography.displaySmall)
                Text(
                    "${Labels.glucoseAge(glucose.time, Instant.now())} (${localTime(glucose.time)})." +
                        if (Labels.source(glucose.source) == "Lingo") " Lingo sends readings about 3 h late, and stops at 200." else "",
                    style = MaterialTheme.typography.bodySmall,
                )
            }
            readings?.let { HomeCharts(it, glucose, weights, usual, onOpen = onChart) }
        }
        if (setupLeft > 0) Rows { BigRow("Set up this phone", if (setupLeft == 1) "1 step left" else "$setupLeft steps left", CoachIcon.PHONE, onSetup) }
        if (asksFullScreen) Card {
            Text("Let medicine reminders fill the screen, so you see them on a locked phone. Tap below, then turn on the switch.")
            Button(onClick = { startActivity(DoseAlarm.allowIntent(this@MainActivity)) }, isFilled = main == HomeAsk.FULL_SCREEN) { Text("Allow full screen") }
        }
        if (offersHomeScreen) Card {
            Text(if (withMedicines) "Put your next medicine on this phone's home screen, with a button for when you've taken it."
                else "Put your reminders to measure blood pressure on this phone's home screen.")
            Button(onClick = { MedicineWidget.place(this@MainActivity) }, isFilled = main == HomeAsk.HOME_SCREEN) { Text("Put it there") }
            TextButton(onClick = { settings.noHomeScreen = true; onHomeScreen = true }) { Text("No thanks") }
        }
        if (home.simple) {
            Rows {
                BigRow("Who can see my data", people?.let { if (it.isEmpty()) "Nobody else" else if (it.size == 1) "1 person" else "${it.size} people" }, CoachIcon.PEOPLE) { onFeatures(FeaturePages.WHO) }
                BigRow("More", "Settings, privacy and help", CoachIcon.MORE, onMore)
            }
            return
        }
        // Not Row: it squeezes the last button to one letter a line when they don't all fit.
        FlowRow(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
            TextButton(onClick = onEditProfile) { Text("Birth year, height and weight") }
            if (Module.MEALS in modules) TextButton(onClick = onEditBudget) { Text("Budget settings") }
        }
        FlowRow(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
            if (Module.MEALS in modules) TextButton(onClick = onEditMealTimes) { Text("Meal times") }
            TextButton(onClick = onEditSleepTimes) { Text("Sleep times") }
            if (Module.WALK in modules) TextButton(onClick = onEditWalkTimes) { Text("Walking times") }
            if (Module.GLUCOSE in modules) TextButton(onClick = onGlucoseLate) { Text("Late glucose") }
        }
        FlowRow(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
            if (Module.MEDICATION in modules) {
                TextButton(onClick = { onFeatures(FeaturePages.MEDICINES) }) { Text("My medicines") }
                TextButton(onClick = { onFeatures(FeaturePages.REMINDERS) }) { Text("My reminders") }
            }
            if (Module.BLOOD_PRESSURE in modules) TextButton(onClick = { onFeatures(FeaturePages.BLOOD_PRESSURE) }) { Text("My blood pressure") }
            TextButton(onClick = { onFeatures(FeaturePages.LAB_REPORTS) }) { Text("My lab reports") }
        }
        FlowRow(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
            TextButton(onClick = { onFeatures(FeaturePages.FEATURES) }) { Text("Features") }
            TextButton(onClick = onPrivacy) { Text("Privacy") }
        }
        FlowRow(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
            TextButton(onClick = { onFeatures(FeaturePages.WHO) }) { Text("Who can see my data") }
            TextButton(onClick = onSwitchHome) { Text("Simple or Full Home") }
        }
        TextButton(onClick = onReportBug) { Text("Something isn't working") }
        TextButton(onClick = { onFeatures(FeaturePages.PREFERENCES) }) { Text("Text or voice, and quiet hours") }
        TextButton(onClick = onSaveCopy) { Text("Save a copy of my data") }
        TextButton(onClick = onMove) { Text("Move to a new phone") }
    }

    private fun localTime(t: Instant): String =
        t.atZone(ZoneId.systemDefault()).format(DateTimeFormatter.ofPattern("EEE d MMM HH:mm"))

    private companion object {
        const val MOVE_URL = "move_url"
    }
}
