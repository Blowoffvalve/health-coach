package coach.app

import android.graphics.BitmapFactory
import android.net.Uri
import android.widget.Toast
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.unit.dp
import java.time.LocalDate
import java.time.LocalTime
import java.time.OffsetDateTime
import java.time.Year
import java.time.ZoneId
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import kotlin.coroutines.cancellation.CancellationException
import kotlin.math.roundToInt
import kotlinx.coroutines.launch

private const val CM_PER_INCH = 2.54
private const val KCAL_MAX = 5000  // a meal's or item's: the server's limit

/** Runs a server call, turning a refused token into [onUnpaired] and any other failure into a message. */
internal suspend fun <T> attempt(onUnpaired: () -> Unit, block: suspend () -> T): Result<T> = try {
    Result.success(block())
} catch (e: CancellationException) {
    throw e
} catch (e: NotPairedException) {
    onUnpaired()
    Result.failure(e)
} catch (e: Exception) {
    Result.failure(e)
}

/** Why something failed, for the middle of a sentence on screen. */
internal fun Throwable.reason() = message ?: javaClass.simpleName

/** "1,240 eaten of 1,726 · 486 left", or the overshoot as a plan for the next meal. */
@Composable
fun BudgetLines(budget: Budget, big: Boolean = true, hasWatch: Boolean = false) {
    val target = budget.target
    val remaining = budget.remaining
    if (target == null || remaining == null) {
        Text("%,d kcal eaten today".format(budget.eaten))
        return
    }
    if (remaining >= 0) {
        Text("%,d kcal left".format(remaining),
            style = if (big) MaterialTheme.typography.displaySmall else MaterialTheme.typography.titleLarge)
    } else {
        Text("%,d over today's target".format(-remaining),
            style = if (big) MaterialTheme.typography.displaySmall else MaterialTheme.typography.titleLarge)
        Text("Keep the next meal light: vegetables and protein, a smaller swallow. Tomorrow starts fresh.")
    }
    Text("%,d eaten of %,d target".format(budget.eaten, target), style = MaterialTheme.typography.bodyMedium)
    if (big) Labels.budgetBasis(budget, hasWatch)?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
}

/** The profile as the user types and reads it: a birth year, and whole pounds. */
object ProfileInput {
    /** The birth year in [typed], if it makes the user an age the server takes (18 to 110). */
    fun birthYear(typed: String, thisYear: Int): Int? = typed.toIntOrNull()?.takeIf { thisYear - it in 18..110 }

    fun pounds(kg: Double): String = (kg / WeightInput.KG_PER_LB).roundToInt().toString()

    /** The weight in [typed] pounds. Left as it was shown, it is the [stored] one: rounding it isn't weighing again. */
    fun kg(typed: String, stored: Double?): Double? =
        if (stored != null && typed == pounds(stored)) stored else WeightInput.kg(typed)

    /** What is missing or can't be right, the first of it; null if it can be saved. */
    fun problem(sex: String?, birthYear: Int?, heightIn: Int?, weightKg: Double?): String? = when {
        sex == null -> "Choose female or male."
        birthYear == null -> "Check your birth year. Type it like 1951."
        heightIn !in 48..90 -> "Check your height. Type it like 5 ft 4 in."
        weightKg == null -> "Check your weight. Type it in pounds, like 157."
        else -> null
    }
}

/**
 * Sex, birth year, height and weight: asked of everyone, whichever modules are on. They are the server's fallback for
 * calories burned, so the budget works from day one. Part of onboarding ([onBack] null) and of settings.
 */
@Composable
fun ProfileScreen(api: CoachApi, onUnpaired: () -> Unit, onSaved: () -> Unit, onBack: (() -> Unit)?) {
    val scope = rememberCoroutineScope()
    var sex by rememberSaveable { mutableStateOf<String?>(null) }
    var born by rememberSaveable { mutableStateOf("") }
    var feet by rememberSaveable { mutableStateOf("") }
    var inches by rememberSaveable { mutableStateOf("") }
    var pounds by rememberSaveable { mutableStateOf("") }
    var storedKg by rememberSaveable { mutableStateOf<Double?>(null) }
    var loaded by rememberSaveable { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    val leaving = remember { Leaving() }
    // What is on the page, and what was there before anything was changed.
    val typed = listOf(sex.orEmpty(), born, feet, inches, pounds)
    var before by rememberSaveable { mutableStateOf(typed) }

    LaunchedEffect(Unit) {
        if (loaded) return@LaunchedEffect
        attempt(onUnpaired) { api.profile() }.onSuccess { p ->
            if (p != null) {
                sex = p.sex
                born = p.birthYear.toString()
                val totalInches = (p.heightCm / CM_PER_INCH).roundToInt()
                feet = (totalInches / 12).toString()
                inches = (totalInches % 12).toString()
                pounds = ProfileInput.pounds(p.weightKg)
                storedKg = p.weightKg
                before = listOf(p.sex, born, feet, inches, pounds)
            }
            loaded = true
        }.onFailure { if (it !is NotPairedException) error = "Couldn't load your profile: ${it.reason()}" }
    }

    val birthYear = ProfileInput.birthYear(born, Year.now().value)
    val heightIn = feet.toIntOrNull()?.let { f -> f * 12 + (inches.toIntOrNull() ?: 0) }
    val weightKg = ProfileInput.kg(pounds, storedKg)
    val problem = ProfileInput.problem(sex, birthYear, heightIn, weightKg)

    fun save() {
        busy = true
        error = null
        scope.launch {
            val profile = Profile(sex!!, birthYear!!, heightIn!! * CM_PER_INCH, weightKg!!)
            attempt(onUnpaired) { api.saveProfile(profile) }
                .onSuccess { onSaved() }
                .onFailure { if (it !is NotPairedException) error = "Couldn't save: ${it.reason()}." }
            busy = false
        }
    }
    val isChanged = typed != before
    if (onBack != null && asksToSave(leaving, isChanged, canSave = problem == null, busy, ::save, onBack)) return

    PageTitle("About you")
    Text("The coach estimates the calories you burn from these.", style = MaterialTheme.typography.bodyMedium)
    OneOf(listOf("female" to "Female", "male" to "Male"), sex) { sex = it }
    val number = KeyboardOptions(keyboardType = KeyboardType.Number)
    Field(born, { born = it.filter(Char::isDigit).take(4) }, Modifier.fillMaxWidth(),
        label = "Birth year", singleLine = true, keyboardOptions = number)
    Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        Field(feet, { feet = it.filter(Char::isDigit).take(1) }, Modifier.weight(1f),
            label = "Height, ft", singleLine = true, keyboardOptions = number)
        Field(inches, { inches = it.filter(Char::isDigit).take(2) }, Modifier.weight(1f),
            label = "in", singleLine = true, keyboardOptions = number)
    }
    Field(pounds, { pounds = it.filter { c -> c.isDigit() || c == '.' }.take(5) }, Modifier.fillMaxWidth(),
        label = "Weight, lb", singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal))
    WhatIsWrong(leaving, problem.takeIf { leaving.hasTried })
    Button(enabled = problem == null && !busy, onClick = ::save) { Text("Save") }
    onBack?.let { back ->
        OutlinedButton(onClick = { leaving.back(isChanged, back) }) { Text("Back") }
    }
    WhatIsWrong(leaving, error)
}

/**
 * Photo → what it is, in words → estimate → remaining budget. With [openCamera] (from the widget or tile) the camera
 * opens at once. When the photo comes back the screen shows it and asks for details (optional: a photo alone rarely
 * tells one soup from another) before estimating; the words go with the photo. On a photo with food they didn't eat,
 * the user can circle or shade what they did ([MarkedPhoto]), and only that is estimated. With no plate to photograph, the
 * words alone are estimated. One eaten before is logged with a tap, and has its calories at once. The meal is queued on
 * the phone before it is sent, so with the server out of reach it is logged all the same, and goes later on its own ([MealUploadWorker]),
 * stamped with the time it was taken, or with [at] (a missed meal, eaten when its glucose rise started). If the
 * estimate got the food wrong, the user says so under it and it is made again, as often as it takes ([NotRight]).
 *
 * Without [ai] (the owner said no to it) there is no photo and no estimate: they type what it was and its calories. [onPrivacy] opens
 * where they can change that.
 */
@Composable
fun MealCaptureScreen(
    openCamera: Boolean,
    onCameraOpened: () -> Unit,
    onUnpaired: () -> Unit,
    onDone: () -> Unit,
    ai: Boolean,
    onShowMeals: (yesterday: Boolean) -> Unit,
    onPrivacy: () -> Unit,
    at: OffsetDateTime? = null,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var caption by rememberSaveable { mutableStateOf("") }
    var kcalText by rememberSaveable { mutableStateOf("") }
    // Saveable: the camera app may run long enough for Android to recreate this screen.
    var pendingCapture by rememberSaveable { mutableStateOf<String?>(null) }
    var photo by rememberSaveable { mutableStateOf<String?>(null) }
    // When the photo came back (ISO): the meal's time, however long the details take to type.
    var photoAt by rememberSaveable { mutableStateOf<String?>(null) }
    // What the user marked on the photo ([PhotoMarks] as text), and whether they are marking it now.
    var markText by rememberSaveable { mutableStateOf("") }
    val marks = remember(markText) { PhotoMarks.decode(markText) }
    var marking by rememberSaveable { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    // Saveable: after a rotation the result, and undoing "Didn't eat", are still there, and the photo isn't sent again.
    var logged by rememberSaveable { mutableStateOf<LoggedMeal?>(null) }
    var preview by remember { mutableStateOf<ImageBitmap?>(null) }
    // The meal's id once it is queued: from then on it is logged, whether or not the server has it yet. Null again when it has answered.
    var queuedId by rememberSaveable { mutableStateOf<String?>(null) }

    /** Sends the queue, to show the estimate of meal [id] if it comes now. */
    suspend fun sendQueued(id: String) {
        val result = try {
            attempt(onUnpaired) { MealUploads.send(context) }.getOrNull()
        } finally {
            // Also when the screen is left before the server answered.
            if (MealUploads.queue(context).has(id)) MealUploadWorker.schedule(context)
        }
        val mine = result?.logged?.lastOrNull { it.meal.id == id }
        if (mine != null) {
            logged = mine
            queuedId = null
        } else if (result?.dropped.orEmpty().any { it.id == id }) {
            queuedId = null
            error = if (photo != null) "The server couldn't use this photo. Try another one."
            else "The server couldn't use that description. Try a few more words."
        }
    }

    fun clearPhoto() {
        photo = null
        photoAt = null
        preview = null
        markText = ""
        marking = false
        error = null
    }

    /** A photo came back: show it and ask what it is; [estimate] sends it. */
    fun picked(uri: Uri) {
        clearPhoto()
        photo = uri.toString()
        photoAt = OffsetDateTime.now().toString()
    }

    LaunchedEffect(photo) {
        val uri = photo?.let(Uri::parse) ?: return@LaunchedEffect
        preview = try {
            Photos.decode(context, uri, 720).asImageBitmap()
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            null
        }
    }

    fun estimate(uri: Uri) {
        busy = true
        error = null
        scope.launch {
            attempt(onUnpaired) {
                val jpeg = Photos.jpegForUpload(context, uri)
                val eaten = at ?: photoAt?.let(OffsetDateTime::parse) ?: OffsetDateTime.now()
                val meal = MealUploads.add(context, Photos.forModel(jpeg, marks), caption, eaten, ZoneId.systemDefault())
                // The clean photo and its marks are for correcting the estimate, the thumbnail for "same again" later;
                // the meal is queued whether or not they can be kept.
                try {
                    MealPhotos.save(context, meal.id, jpeg, marks)
                    MealThumbs.save(context, meal.id, uri)
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Exception) {
                    // Without them, a correction goes without the photo and "same again" shows the meal's name.
                }
                meal
            }.onSuccess { queuedId = it.id; sendQueued(it.id) }
                .onFailure { error = "Couldn't read this photo: ${it.reason()}. Try again or pick another." }
            busy = false
        }
    }

    /** No photo: the caption alone is the estimate's source, or names the meal whose calories were typed ([kcal]). */
    fun describe(kcal: Int? = null) {
        clearPhoto()
        busy = true
        error = null
        scope.launch {
            attempt(onUnpaired) { MealUploads.add(context, null, caption, at ?: OffsetDateTime.now(), ZoneId.systemDefault(), kcal = kcal) }
                .onSuccess { queuedId = it.id; sendQueued(it.id) }
                .onFailure { error = "Couldn't save the meal: ${it.reason()}." }
            busy = false
        }
    }

    val camera = rememberLauncherForActivityResult(ActivityResultContracts.TakePicture()) { taken ->
        val uri = pendingCapture?.let(Uri::parse)
        pendingCapture = null
        if (taken && uri != null) picked(uri)
    }
    val gallery = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
        if (uri != null) picked(uri)
    }
    fun takePhoto() {
        clearPhoto() // newCaptureUri deletes the last capture
        val uri = Photos.newCaptureUri(context)
        pendingCapture = uri.toString()
        camera.launch(uri)
    }
    // Once per widget/tile request: the caller stops asking as soon as the camera is open.
    LaunchedEffect(openCamera) {
        if (openCamera) {
            onCameraOpened()
            if (ai) takePhoto()
        }
    }

    /** Eaten before: logged as it is now, and shown on Home. */
    fun again(meal: Meal) {
        try {
            MealUploads.again(context, meal, at ?: OffsetDateTime.now())
            onDone()
        } catch (e: Exception) {
            error = "Couldn't save the meal: ${e.reason()}."
        }
    }

    if (queuedId != null && !busy) {
        val isYesterdays = at != null && at.atZoneSameInstant(ZoneId.systemDefault()).toLocalDate() < LocalDate.now()
        PageTitle("Your meal is logged")
        Text(if (isYesterdays) "It's in yesterday's meals." else "It's in today's meals.")
        Button(onClick = onDone, Modifier.fillMaxWidth()) { Text("Done") }
        OutlinedButton(onClick = { onShowMeals(isYesterdays) }, Modifier.fillMaxWidth()) { Text(if (isYesterdays) "Yesterday's meals" else "Today's meals") }
        return
    }
    val result = logged
    if (result != null) {
        var changing by remember { mutableStateOf(false) }
        fun changed(meal: Meal) { logged = result.with(meal, LocalDate.now(), ZoneId.systemDefault()) }
        MealReview(result, preview, marks, enabled = !changing, onChanged = ::changed, onDeleted = onDone, estimated = ai)
        if (ai) NotRight(result.meal, onUnpaired, enabled = !changing, onBusy = { changing = it }, onEstimated = ::changed, onLater = onDone)
        Button(enabled = !changing, onClick = onDone) { Text("Done") }
        return
    }

    PageTitle(at?.let { "What did you eat around ${it.atZoneSameInstant(ZoneId.systemDefault()).format(DateTimeFormatter.ofPattern("HH:mm"))}?" }
        ?: "Log a meal")
    val markable = photo != null && queuedId == null && !busy
    preview?.let { shown ->
        if (marking && markable) {
            Text("Circle or shade the food you ate. Only that is counted.", style = MaterialTheme.typography.bodyMedium)
            MarkedPhoto(shown, marks, maxHeight = 480.dp, onStroke = { markText = (marks + it).encode() })
            Button(onClick = { marking = false }) { Text("Done marking") }
            SideBySide {
                OutlinedButton(enabled = !marks.isEmpty, onClick = { markText = marks.undo().encode() }) { Text("Undo") }
                OutlinedButton(enabled = !marks.isEmpty, onClick = { markText = "" }) { Text("Clear") }
            }
        } else {
            MarkedPhoto(shown, marks, maxHeight = 240.dp)
            if (markable) {
                OutlinedButton(onClick = { marking = true }) { Text(if (marks.isEmpty) "Mark what I ate" else "Change the marks") }
            }
        }
    }
    if (busy) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            CircularProgressIndicator()
            Spacer(Modifier.width(12.dp))
            Text(if (ai) "Estimating… usually under 15 seconds." else "Saving…")
        }
        return
    }
    val ready = photo
    if (ready != null) {
        Field(caption, { caption = it.take(500) }, Modifier.fillMaxWidth(),
            label = "What is it? (optional)", placeholder = "Efo riro with 2 pieces of beef, 1 wrap of semo")
        error?.let { Problem(it) }
        // While they mark the photo, "Done marking" is the main button.
        Button(onClick = { estimate(Uri.parse(ready)) }, isFilled = !marking) { Text("Estimate") }
        OutlinedButton(onClick = { clearPhoto() }) { Text("Different photo") }
        OutlinedButton(onClick = onDone) { Text("Cancel") }
        return
    }
    if (!ai) {
        val kcal = kcalText.toIntOrNull()?.takeIf { it in 0..KCAL_MAX }
        Field(caption, { caption = it.take(200) }, Modifier.fillMaxWidth(),
            label = "What it was", placeholder = "2 wraps of semo, egusi with beef")
        Field(kcalText, { kcalText = it.filter(Char::isDigit).take(4) }, Modifier.fillMaxWidth(),
            label = "Calories", singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
            help = "You said no to AI, so nothing is estimated.")
        TextButton(onClick = onPrivacy) { Text("Change what AI may do") }
        Button(enabled = caption.isNotBlank() && kcal != null, onClick = { describe(kcal) }) { Text("Log it") }
        error?.let { Problem(it) }
        EatenBefore("Eaten before", eatenBefore(onUnpaired), ::again)
        OutlinedButton(onClick = onDone) { Text("Cancel") }
        return
    }
    Field(caption, { caption = it.take(500) }, Modifier.fillMaxWidth(),
        label = "What it was (optional with a photo)", placeholder = "2 wraps of semo, egusi with beef")
    Button(onClick = { takePhoto() }) { ButtonText("Take photo", CoachIcon.CAMERA) }
    OutlinedButton(onClick = {
        gallery.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))
    }) { Text("Choose photo") }
    // No plate left to photograph: the words alone, estimated on the high side.
    OutlinedButton(enabled = caption.isNotBlank(), onClick = { describe() }) { Text("Estimate from these words") }
    error?.let { Problem(it) }
    EatenBefore("Eaten before", eatenBefore(onUnpaired), ::again)
    OutlinedButton(onClick = onDone) { Text("Cancel") }
}

/** The meals logged lately, as this phone last heard of them, and asked for again. */
@Composable
internal fun eatenBefore(onUnpaired: () -> Unit): List<Meal> {
    val context = LocalContext.current
    val changed by SavedAnswers.changed.collectAsState()
    LaunchedEffect(Unit) { attempt(onUnpaired) { SavedAnswers.refresh(context, listOf(Answer.RECENT_MEALS)) } }
    val mealsChanged by MealUploads.changed.collectAsState()
    return remember(changed, mealsChanged) {
        SavedAnswers.on(context).read(Answer.RECENT_MEALS) { it.list("meals", Meal::parse) }.orEmpty().corrected(MealUploads.queue(context).corrections())
    }
}

/** Earlier meals with their calories, each one tap; nothing without any. */
@Composable
private fun EatenBefore(title: String, meals: List<Meal>, onPick: (Meal) -> Unit) {
    if (meals.isEmpty()) return
    PartTitle(title)
    Rows { meals.forEach { meal -> BigRow(Labels.meal(meal), "%,d kcal".format(meal.totalKcal), CoachIcon.CHECK) { onPick(meal) } } }
}

/** On Home: the meals without calories for a while, each with a way to add them. */
@Composable
fun UncountedMeals(meals: List<PendingMeal>, onAdd: (PendingMeal) -> Unit) {
    meals.forEach { meal ->
        Text("The meal at ${mealClock(meal.time)} has no calories yet, so it isn't counted.")
        OutlinedButton(onClick = { onAdd(meal) }) { Text("Add its calories") }
    }
}

/** On Home, when the phone shows no notifications: a change the server refused (the approved wireframe `of-refh`). [isMain]: as for [CareAlertCard]. */
@Composable
fun RefusedChangeCard(change: RefusedChange, isMain: Boolean, onAgain: () -> Unit, onOk: () -> Unit) {
    Card {
        ProblemTitle(change.title(ZoneId.systemDefault()))
        Text(change.body)
        if (!change.isGone) Button(onClick = onAgain, isFilled = isMain) { Text("Change it again") }
        OutlinedButton(onClick = onOk) { Text("OK") }
    }
}

/** "1:15 pm", where the phone is now. */
private fun mealClock(t: OffsetDateTime) = Words.clock(t.atZoneSameInstant(ZoneId.systemDefault()).toOffsetDateTime())

/**
 * The calories of meal [id], which has none yet: those of a meal eaten before, or typed (the approved wireframe `of-cal`). They stay: no estimate
 * replaces them.
 */
@Composable
fun AddCaloriesScreen(id: String, onUnpaired: () -> Unit, onDone: () -> Unit) {
    val context = LocalContext.current
    // As it was when the screen opened: it may be sent meanwhile.
    val meal = remember(id) { MealUploads.queue(context).find(id) }
    // The server had it before the screen opened: it has its calories.
    if (meal == null) return LaunchedEffect(Unit) { onDone() }
    var typed by rememberSaveable { mutableStateOf("") }
    var error by remember { mutableStateOf<String?>(null) }
    var confirmDelete by remember { mutableStateOf(false) }
    val picture = remember(id) { MealUploads.queue(context).photo(id)?.let { BitmapFactory.decodeByteArray(it, 0, it.size)?.asImageBitmap() } }
    fun give(kcal: Int, like: String? = null) {
        try {
            MealUploads.giveCalories(context, meal, kcal, like)
            onDone()
        } catch (e: Exception) {
            error = "Couldn't save it on this phone: ${e.reason()}."
        }
    }

    PageTitle("What was it like?")
    if (picture != null) Image(picture, null, Modifier.fillMaxWidth().heightIn(max = 240.dp))
    Text((meal.caption?.let { "“$it”" } ?: "Your photo") + ", ${mealClock(meal.time)}", style = MaterialTheme.typography.bodyMedium)
    EatenBefore("Like one you've had before", eatenBefore(onUnpaired)) { give(it.totalKcal, Labels.meal(it)) }
    PartTitle("Or type the calories")
    val kcal = typed.toIntOrNull()?.takeIf { it in 0..KCAL_MAX }
    Field(typed, { typed = it.filter(Char::isDigit).take(4) }, Modifier.fillMaxWidth(), label = "Calories, for example 500",
        singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number), isError = typed.isNotEmpty() && kcal == null)
    if (typed.isNotEmpty() && kcal == null) Problem("Type a number up to %,d.".format(KCAL_MAX))
    error?.let { Problem(it) }
    Button(enabled = kcal != null, modifier = Modifier.fillMaxWidth(), onClick = { give(kcal!!) }) { Text("Save") }
    OutlinedButton(onClick = onDone, Modifier.fillMaxWidth()) { Text("Leave it for now") }
    StopButton("Delete this meal") { confirmDelete = true }
    if (confirmDelete) DeleteMealDialog("It comes off the list.", onDismiss = { confirmDelete = false }, onDelete = {
        MealUploads.delete(context, meal.asMeal())
        onDone()
    })
}

/**
 * The itemised estimate, its total, and what's left today. "Didn't eat" takes an item off at once, without another
 * estimate, and can be undone here; on the last one it offers to delete the meal instead.
 */
@Composable
private fun MealReview(
    logged: LoggedMeal,
    preview: ImageBitmap?,
    marks: PhotoMarks,
    enabled: Boolean,
    onChanged: (Meal) -> Unit,
    onDeleted: () -> Unit,
    estimated: Boolean,
) {
    val context = LocalContext.current
    var error by remember { mutableStateOf<String?>(null) }
    var confirmDelete by remember { mutableStateOf(false) }
    val meal = logged.meal

    /** Runs [keep], which saves a change on the phone; a failure says the meal is as it was. */
    fun change(keep: () -> Unit) {
        error = try {
            keep()
            null
        } catch (e: Exception) {
            "Couldn't save it on this phone: ${e.reason()}. The meal is as it was."
        }
    }
    fun save(changed: Meal) = change {
        val edit = MealEdit(items = changed.items, notEaten = changed.notEaten)
        MealUploads.edit(context, meal, edit)
        onChanged(edit.applyTo(meal))
    }

    PageTitle("Logged at ${meal.time.format(DateTimeFormatter.ofPattern("HH:mm"))}")
    preview?.let { MarkedPhoto(it, marks, maxHeight = 200.dp) }
    meal.caption?.let { Text("“$it”", style = MaterialTheme.typography.bodyMedium) }
    Rows {
        meal.items.forEachIndexed { i, item ->
            ListRow {
                BesideOrUnder({ Text(item.name) }) {
                    Text("%,d kcal".format(item.kcal))
                    TextButton(enabled = enabled, onClick = { if (meal.items.size == 1) confirmDelete = true else save(meal.takeOff(i)) }) { Text("Didn't eat") }
                }
            }
        }
        meal.notEaten.forEachIndexed { i, item ->
            ListRow {
                BesideOrUnder({ Text(item.name, color = MaterialTheme.colorScheme.onSurfaceVariant, textDecoration = TextDecoration.LineThrough) }) {
                    TextButton(enabled = enabled, onClick = { save(meal.putBack(i)) }) { Text("Undo") }
                }
            }
        }
        ListRow {
            FlowRow(Modifier.fillMaxWidth(), Arrangement.SpaceBetween) {
                Text("Total", fontWeight = FontWeight.Bold)
                Text("%,d kcal".format(meal.totalKcal), fontWeight = FontWeight.Bold)
            }
        }
    }
    error?.let { Problem(it) }
    if (estimated) Text("Estimated on the high side on purpose, so a deficit stays a deficit.", style = MaterialTheme.typography.bodySmall)
    BudgetLines(logged.budget, big = false)

    if (confirmDelete) {
        DeleteMealDialog(
            "That's the only item left. Without it the meal comes off today's list and out of the budget.",
            onDismiss = { confirmDelete = false },
            onDelete = {
                confirmDelete = false
                change {
                    MealUploads.delete(context, meal)
                    onDeleted()
                }
            },
        )
    }
}

/** Asks before a meal is deleted; [text] says what happens. */
@Composable
private fun DeleteMealDialog(text: String, onDismiss: () -> Unit, onDelete: () -> Unit) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Delete this meal?") },
        text = { Text(text) },
        confirmButton = { TextButton(onClick = onDelete, isStop = true) { Text("Delete") } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Keep") } },
    )
}

/**
 * "Not right?": the user says in words what the estimate of [meal] got wrong (a photo alone rarely tells one soup from
 * another) and it is made again from the same photo, with its marks. Each note adds to the ones before. The note is kept on the phone first. The
 * new estimate goes to [onEstimated] if it comes now; otherwise they are thanked, and [onLater] closes the meal, which keeps its calories until it
 * comes. [saveEdits] saves what they changed on the screen before, to start from.
 */
@Composable
private fun NotRight(
    meal: Meal,
    onUnpaired: () -> Unit,
    enabled: Boolean,
    onBusy: (Boolean) -> Unit,
    onEstimated: (Meal) -> Unit,
    onLater: () -> Unit,
    saveEdits: () -> Unit = {},
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var note by rememberSaveable(meal.id) { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }

    PartTitle("Not right?")
    val changed by MealUploads.changed.collectAsState()
    // Those the server doesn't have yet look the same.
    val notes = meal.notes + remember(meal.id, changed) { MealUploads.queue(context).correction(meal.id)?.newEstimate?.notes.orEmpty() }
    if (!busy) notes.forEach { Text("You said: “$it”", style = MaterialTheme.typography.bodySmall) }
    Field(note, { note = it.take(500) }, Modifier.fillMaxWidth(), enabled = !busy,
        label = if (notes.isEmpty() || busy) "Tell the coach what it is" else "Tell the coach more",
        placeholder = if (notes.isEmpty() || busy) "It's efo riro, not egusi, with 2 pieces of beef" else "With 2 pieces of beef")
    if (busy) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            CircularProgressIndicator()
            Spacer(Modifier.width(12.dp))
            Text("Estimating again… usually under 15 seconds.")
        }
    } else {
        OutlinedButton(enabled = enabled && note.isNotBlank(), onClick = {
            busy = true
            onBusy(true)
            error = null
            scope.launch {
                try {
                    saveEdits()
                    val asked = MealUploads.estimateAgain(context, meal, note)
                    // A failure to send it, whatever the reason, leaves it waiting.
                    attempt(onUnpaired) { MealUploads.send(context) }.onFailure { if (it is NotPairedException) return@launch }
                    val queue = MealUploads.queue(context)
                    val estimated = MealUploads.saved(context)?.meals?.firstOrNull { it.id == meal.id }
                    note = ""
                    if (queue.correction(meal.id)?.newEstimate?.id == asked) {
                        Toast.makeText(context, "Thank you for the note.", Toast.LENGTH_LONG).show()
                        onLater()
                    } else if (estimated == null || queue.refusedChange(meal.id) != null) onLater() // A notification or Home says so.
                    else onEstimated(estimated)
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Exception) {
                    error = "Couldn't save it on this phone: ${e.reason()}. The meal is as it was."
                } finally {
                    busy = false
                    onBusy(false)
                }
            }
        }) { Text("Estimate again") }
    }
    error?.let { Problem(it) }
}

/**
 * Today's or yesterday's meals, oldest first, with those that only this phone has yet. It shows what the phone knows at once and then asks the
 * server. Tap a meal to correct it, or to add the calories of one that has none. Yesterday is here so a meal moved to last night can still be
 * found and fixed.
 */
@Composable
fun MealsScreen(
    api: CoachApi,
    yesterday: Boolean,
    onDayChange: (yesterday: Boolean) -> Unit,
    onUnpaired: () -> Unit,
    onEdit: (Meal) -> Unit,
    onAddCalories: (PendingMeal) -> Unit,
    onLogMeal: () -> Unit,
    onBack: () -> Unit,
) {
    val context = LocalContext.current
    val zone = ZoneId.systemDefault()
    val answersChanged by SavedAnswers.changed.collectAsState()
    val mealsChanged by MealUploads.changed.collectAsState()
    val served = remember(answersChanged, mealsChanged) { MealUploads.saved(context) }
    val waiting = remember(answersChanged, mealsChanged) { MealUploads.queue(context).pending() }
    var error by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(api, yesterday) {
        val asked = attempt(onUnpaired) { SavedAnswers.refresh(context, listOf(Answer.MEALS)) }
        // Only with nothing to show: otherwise what was there stays, and nothing is said.
        error = "Couldn't load the meals" + (asked.exceptionOrNull()?.let { ": ${it.reason()}." } ?: ". Try again later.")
    }
    val today = LocalDate.now(zone)
    val day = DayOfMeals.of(served, waiting, if (yesterday) today.minusDays(1) else today, today, zone)

    PageTitle(if (yesterday) "Yesterday's meals" else "Today's meals")
    OneOf(listOf(false to "Today", true to "Yesterday"), yesterday, onDayChange)
    if (served != null || day.meals.isNotEmpty()) {
        val target = day.budget.target
        if (!yesterday) BudgetLines(day.budget, big = false)
        else Text(if (target == null) "%,d kcal eaten".format(day.budget.eaten) else "%,d eaten of %,d target".format(day.budget.eaten, target))
        if (day.meals.isEmpty()) Text(if (yesterday) "Nothing logged yesterday." else "Nothing logged yet today.")
    } else if (error == null) Text("…")
    if (day.meals.isNotEmpty()) Rows {
        day.meals.forEach { meal ->
            BigRow(meal.name, listOfNotNull(mealClock(meal.time), meal.kcal?.let { "%,d kcal".format(it) }).joinToString(", "), CoachIcon.FORK) {
                meal.toCorrect?.let(onEdit) ?: onAddCalories(meal.waiting!!)
            }
        }
    }
    if (served == null) error?.let { Problem(it) }
    Button(onClick = onLogMeal) { Text("Log a meal") }
    OutlinedButton(onClick = onBack) { Text("Back") }
}

/** One line of a meal being corrected; kcal stays text while it's typed. */
private data class ItemDraft(val name: String, val kcal: String)

/**
 * Fix what the model got wrong: rename or re-weigh items, add or remove them, or just type the total. The time can
 * move to earlier today or yesterday, for a meal logged late; an older meal keeps its own ([MealTime]). Or say what it was and have it estimated again
 * ([NotRight], only with [ai]), which saves the new items at once. Delete takes the meal out of the budget. Everything is kept on the phone and
 * sent when it can be ([MealUploads]), which the screen doesn't mention.
 */
@Composable
fun EditMealScreen(meal: Meal, ai: Boolean, onUnpaired: () -> Unit, onDone: () -> Unit) {
    val context = LocalContext.current
    val zone = ZoneId.systemDefault()
    // "Today" is the day the screen opened, so an edit that runs past midnight keeps its meaning.
    val mealTime = remember(meal.id) { MealTime(meal.time, ZonedDateTime.now(zone)) }
    val items = remember(meal.id) { mutableStateListOf(*meal.items.map { ItemDraft(it.name, it.kcal.toString()) }.toTypedArray()) }
    var itemsTouched by remember(meal.id) { mutableStateOf(false) }
    // Empty until the user types a total; then it wins over the items' sum.
    var total by remember(meal.id) { mutableStateOf("") }
    var yesterday by remember(meal.id) { mutableStateOf(mealTime.isYesterday) }
    // Only a time the user changed is sent: re-sending it would drop the seconds and swap the offset it was eaten at.
    var timeTouched by remember(meal.id) { mutableStateOf(false) }
    var hour by remember(meal.id) { mutableStateOf(mealTime.hour) }
    var minute by remember(meal.id) { mutableStateOf(mealTime.minute) }
    var busy by remember { mutableStateOf(false) }
    var confirmDelete by remember { mutableStateOf(false) }
    // The meal as the server has it: [meal], or the latest re-estimate.
    var stored by remember(meal.id) { mutableStateOf(meal) }
    var error by remember { mutableStateOf<String?>(null) }

    val parsed = items.map { it.name.trim() to it.kcal.toIntOrNull() }
    val itemsValid = parsed.all { (name, kcal) -> name.isNotEmpty() && kcal != null && kcal in 0..KCAL_MAX }
    val sum = parsed.sumOf { it.second ?: 0 }
    val typedTotal = total.toIntOrNull()
    val shownTotal = typedTotal ?: if (itemsTouched) sum else stored.totalKcal
    val time = mealTime.typed(yesterday, hour, minute)
    val timeError = if (timeTouched) MealTime.problem(time, ZonedDateTime.now(zone)) else null
    val valid = itemsValid && timeError == null && (total.isEmpty() || (typedTotal != null && typedTotal in 0..CoachApi.MEAL_KCAL_MAX))
    val edit = {
        MealEdit(if (itemsTouched) parsed.map { (name, kcal) -> MealItem(name, kcal!!) } else null, totalKcal = typedTotal,
            time = if (timeTouched) time!!.toOffsetDateTime() else null)
    }
    /** Runs [keep], which saves a change on the phone, and leaves. */
    fun leaveWith(keep: () -> Unit) {
        try {
            keep()
            onDone()
        } catch (e: Exception) {
            error = "Couldn't save it on this phone: ${e.reason()}."
        }
    }
    var picture by remember(meal.id) { mutableStateOf<ImageBitmap?>(null) }
    LaunchedEffect(meal.id) { picture = MealPhotos.forModel(context, meal.id)?.jpeg?.let { BitmapFactory.decodeByteArray(it, 0, it.size)?.asImageBitmap() } }

    PageTitle("Correct this meal")
    picture?.let {
        Image(it, null, Modifier.fillMaxWidth().heightIn(max = 240.dp))
        Text("Your photo, ${mealClock(meal.time)}", style = MaterialTheme.typography.bodyMedium)
    }
    meal.caption?.let { Text("“$it”", style = MaterialTheme.typography.bodyMedium) }
    val number = KeyboardOptions(keyboardType = KeyboardType.Number)
    items.forEachIndexed { i, item ->
        val name = @Composable { modifier: Modifier ->
            Field(item.name, { items[i] = item.copy(name = it.take(200)); itemsTouched = true }, modifier, label = "Item", singleLine = true)
        }
        val rest = @Composable { modifier: Modifier ->
            Field(item.kcal, { items[i] = item.copy(kcal = it.filter(Char::isDigit).take(4)); itemsTouched = true },
                modifier, label = "kcal", singleLine = true, keyboardOptions = number)
            TextButton(onClick = { items.removeAt(i); itemsTouched = true }) { Text("Remove") }
        }
        if (isLargeText()) {
            name(Modifier.fillMaxWidth())
            Row(verticalAlignment = Alignment.Bottom, horizontalArrangement = Arrangement.spacedBy(8.dp)) { rest(Modifier.weight(1f)) }
        } else Row(verticalAlignment = Alignment.Bottom, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            name(Modifier.weight(1f))
            rest(Modifier.width(84.dp))
        }
    }
    TextButton(onClick = { items.add(ItemDraft("", "")); itemsTouched = true }) { Text("Add an item") }
    // Once an item is changed the total is their sum again, or the one typed below.
    if (!itemsTouched && total.isEmpty()) Labels.totalByHand(stored)?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
    Field(total, { total = it.filter(Char::isDigit).take(5) }, Modifier.fillMaxWidth(),
        label = "Total kcal", placeholder = "%,d".format(shownTotal), singleLine = true,
        keyboardOptions = number,
        help = if (typedTotal != null) "Your total wins over the items." else "Type a total to override the items' sum.")
    if (ai) NotRight(stored, onUnpaired, enabled = valid && !busy, onBusy = { busy = it }, onEstimated = { again ->
        stored = again
        items.clear()
        items.addAll(again.items.map { ItemDraft(it.name, it.kcal.toString()) })
        itemsTouched = false
        timeTouched = false
        total = ""
    }, onLater = onDone, saveEdits = { MealUploads.edit(context, stored, edit()) })

    PartTitle("Eaten")
    if (!mealTime.canChange) Text(mealTime.shown) else {
        OneOf(listOf(false to "Today", true to "Yesterday"), yesterday) { yesterday = it; timeTouched = true }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
            Field(hour, { hour = it.filter(Char::isDigit).take(2); timeTouched = true }, Modifier.weight(1f),
                label = "Hour", singleLine = true, keyboardOptions = number)
            Field(minute, { minute = it.filter(Char::isDigit).take(2); timeTouched = true }, Modifier.weight(1f),
                label = "Min", singleLine = true, keyboardOptions = number)
        }
    }
    timeError?.let { Problem(it) }

    Button(enabled = valid && !busy, onClick = { leaveWith { MealUploads.edit(context, stored, edit()) } }) { Text("Save") }
    // A re-estimate is saved already: leaving keeps it.
    OutlinedButton(enabled = !busy, onClick = onDone) { Text(if (stored === meal) "Cancel" else "Back") }
    StopButton("Delete this meal", enabled = !busy) { confirmDelete = true }
    error?.let { Problem(it) }

    if (confirmDelete) {
        DeleteMealDialog(
            if (mealTime.canChange) "It comes off today's list and out of the budget." else "It comes off that day's list.",
            onDismiss = { confirmDelete = false },
            onDelete = {
                confirmDelete = false
                leaveWith { MealUploads.delete(context, stored) }
            },
        )
    }
}

/** The budget's settings as typed, with the server's bounds. */
object BudgetInput {
    fun settings(deficit: String, floor: String, factor: String): BudgetSettings? =
        if (problem(deficit, floor, factor) != null) null else BudgetSettings(deficit.toInt(), floor.toInt(), factor.toDouble())

    /** What can't be right, the first of it; null if it can be saved. */
    fun problem(deficit: String, floor: String, factor: String): String? = when {
        deficit.toIntOrNull() !in 0..1000 -> "The deficit must be from 0 to 1,000."
        floor.toIntOrNull() !in 1000..3000 -> "The floor must be from 1,000 to 3,000."
        factor.toDoubleOrNull()?.let { it in 1.0..2.0 } != true -> "The activity factor must be from 1.0 to 2.0."
        else -> null
    }
}

/** Deficit, floor and activity factor: how the server turns the day's burn into a target. */
@Composable
fun BudgetSettingsScreen(api: CoachApi, onUnpaired: () -> Unit, onDone: () -> Unit) {
    val scope = rememberCoroutineScope()
    var deficit by rememberSaveable { mutableStateOf("") }
    var floor by rememberSaveable { mutableStateOf("") }
    var factor by rememberSaveable { mutableStateOf("") }
    var loaded by rememberSaveable { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    val leaving = remember { Leaving() }
    // What is on the page, and what was there before anything was changed.
    val typed = listOf(deficit, floor, factor)
    var before by rememberSaveable { mutableStateOf(typed) }

    LaunchedEffect(Unit) {
        if (loaded) return@LaunchedEffect
        attempt(onUnpaired) { api.budgetSettings() }.onSuccess { s ->
            deficit = s.deficit.toString()
            floor = s.floor.toString()
            factor = s.activityFactor.toString()
            before = listOf(deficit, floor, factor)
            loaded = true
        }.onFailure { if (it !is NotPairedException) error = "Couldn't load the settings: ${it.reason()}" }
    }

    val settings = BudgetInput.settings(deficit, floor, factor)
    fun save() {
        busy = true
        error = null
        scope.launch {
            attempt(onUnpaired) { api.saveBudgetSettings(settings!!) }
                .onSuccess { onDone() }
                .onFailure { if (it !is NotPairedException) error = "Couldn't save: ${it.reason()}." }
            busy = false
        }
    }
    val isChanged = loaded && typed != before
    if (asksToSave(leaving, isChanged, canSave = settings != null, busy, ::save, onDone)) return

    PageTitle("Budget settings")
    Text(
        "Today's target is what you burn minus the deficit, never under the floor. 500 kcal a day is about 1 lb a " +
            "week; bigger deficits tend to backfire. The activity factor only matters when no calories are measured.",
        style = MaterialTheme.typography.bodyMedium,
    )
    val number = KeyboardOptions(keyboardType = KeyboardType.Number)
    Field(deficit, { deficit = it.filter(Char::isDigit).take(4) }, Modifier.fillMaxWidth(),
        label = "Deficit, kcal (0–1,000)", singleLine = true, keyboardOptions = number)
    Field(floor, { floor = it.filter(Char::isDigit).take(4) }, Modifier.fillMaxWidth(),
        label = "Floor, kcal (1,000–3,000)", singleLine = true, keyboardOptions = number)
    Field(factor, { factor = it.filter { c -> c.isDigit() || c == '.' }.take(4) }, Modifier.fillMaxWidth(),
        label = "Activity factor (1.0–2.0; 1.2 is desk days)", singleLine = true,
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal))
    WhatIsWrong(leaving, BudgetInput.problem(deficit, floor, factor).takeIf { leaving.hasTried })
    Button(enabled = loaded && settings != null && !busy, onClick = ::save) { Text("Save") }
    OutlinedButton(onClick = { leaving.back(isChanged, onDone) }) { Text("Back") }
    WhatIsWrong(leaving, error)
}

/** A row of the meal-times screen: on or off, with its times as typed. */
private data class WindowRow(val name: String, val on: Boolean, val start: String, val end: String)

/** What would be saved of these rows: the times of a meal that is off don't count. */
private fun List<WindowRow>.saved() = filter { it.on }

private val usualMeals = listOf(
    WindowRow("Breakfast", true, "07:00", "09:00"),
    WindowRow("Lunch", true, "12:00", "14:00"),
    WindowRow("Snack", false, "15:00", "16:00"),
    WindowRow("Dinner", true, "18:00", "20:00"),
)

private fun MealWindow.toRow() = WindowRow(name, true, start.format(MealWindow.HHMM), end.format(MealWindow.HHMM))

/** What a time field keeps of what is typed: digits and a colon, HH:MM at most. */
internal fun timeTyped(text: String) = text.filter { it.isDigit() || it == ':' }.take(5)

internal fun parseTime(text: String): LocalTime? =
    runCatching { LocalTime.parse(text.trim().padStart(5, '0')) }.getOrNull()

/**
 * The user's usual meal times. Halfway through each one, if no meal eaten in it is logged, the coach asks "have you
 * eaten?". Part of onboarding ([onBack] null) and of settings. Bounds match the server's: start before end within the
 * day, no overlaps.
 */
@Composable
fun MealTimesScreen(api: CoachApi, onUnpaired: () -> Unit, onSaved: () -> Unit, onBack: (() -> Unit)?) {
    val scope = rememberCoroutineScope()
    val rows = remember { mutableStateListOf(*usualMeals.toTypedArray()) }
    var current by remember { mutableStateOf<MealTimes?>(null) }
    var loaded by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    val leaving = remember { Leaving() }
    // What there was to save before anything was changed.
    var before by remember { mutableStateOf(rows.saved()) }

    LaunchedEffect(Unit) {
        attempt(onUnpaired) { api.mealTimes() }.onSuccess { times ->
            current = times
            val stored = times.own
            if (stored != null) {
                // The usual four, set as stored (off if not), then any others the server has.
                val byName = stored.associateBy { it.name.lowercase() }
                val merged = usualMeals.map { row -> byName[row.name.lowercase()]?.toRow()?.copy(name = row.name) ?: row.copy(on = false) } +
                    stored.filter { w -> usualMeals.none { it.name.equals(w.name, ignoreCase = true) } }.map { it.toRow() }
                rows.clear()
                rows.addAll(merged)
                before = merged.saved()
            }
            loaded = true
        }.onFailure {
            if (it !is NotPairedException) error = "Couldn't load your meal times: ${it.reason()}"
            // During onboarding there is nothing stored to overwrite: let the usual times be saved rather than strand
            // the user on a screen with no way out.
            if (onBack == null) loaded = true
        }
    }

    val chosen = rows.filter { it.on }.map { Triple(it.name, parseTime(it.start), parseTime(it.end)) }
    val windows = chosen.mapNotNull { (name, start, end) -> if (start != null && end != null) MealWindow(name, start, end) else null }
    val sorted = windows.sortedBy { it.start }
    val problem = when {
        windows.size < chosen.size -> "Times are 24-hour, like 07:30 or 18:00."
        windows.any { !it.start.isBefore(it.end) } -> "Each meal needs to end after it starts."
        sorted.zipWithNext().any { (a, b) -> a.end.isAfter(b.start) } -> "Two meals overlap."
        else -> null
    }

    fun save() {
        busy = true
        error = null
        scope.launch {
            attempt(onUnpaired) { api.saveMealWindows(sorted) }
                .onSuccess { onSaved() }
                .onFailure { if (it !is NotPairedException) error = "Couldn't save: ${it.reason()}." }
            busy = false
        }
    }
    val isChanged = loaded && rows.saved() != before
    if (onBack != null && asksToSave(leaving, isChanged, canSave = problem == null, busy, ::save, onBack)) return

    PageTitle("Your usual meal times")
    // In settings, once there are times to show: the ones the coach uses now, and whether they're learned.
    val times = current
    val inUse = times?.current?.takeIf { onBack != null && it.isNotEmpty() }
    if (times != null && inUse != null) {
        val learned = inUse.any { it.learned }
        Text(Labels.mealTimes(times), style = MaterialTheme.typography.bodyMedium)
        if (learned) {
            inUse.forEach { Text(Labels.mealWindow(it)) }
            Text(
                "Your own times below still count for meals without a regular time yet, and whenever there are fewer days of meals.",
                style = MaterialTheme.typography.bodySmall,
            )
        }
    }
    Text(
        "Roughly when you tend to eat. Halfway through each one, if nothing is logged yet, the coach asks " +
            "\"Have you eaten?\" once, and a tap opens the camera. Untick a meal you don't usually have.",
        style = MaterialTheme.typography.bodyMedium,
    )
    rows.forEachIndexed { i, row ->
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Checkbox(checked = row.on, onCheckedChange = { rows[i] = row.copy(on = it) })
            Text(row.name, fontWeight = FontWeight.SemiBold)
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Field(row.start, { rows[i] = row.copy(start = timeTyped(it)) },
                Modifier.weight(1f), enabled = row.on, label = "From", singleLine = true)
            Field(row.end, { rows[i] = row.copy(end = timeTyped(it)) },
                Modifier.weight(1f), enabled = row.on, label = "To", singleLine = true)
        }
    }
    WhatIsWrong(leaving, problem)
    Button(enabled = loaded && problem == null && !busy, onClick = ::save) { Text("Save") }
    onBack?.let { back ->
        OutlinedButton(onClick = { leaving.back(isChanged, back) }) { Text("Back") }
    }
    WhatIsWrong(leaving, error)
}

/** The longest bedtime check the server takes. */
private const val WIND_DOWN_CHECK_MAX = 120

/**
 * The user's set bedtime and wake time. Between them the coach stays quiet unless steps show the user is up, because
 * a watch's sleep data only reaches the coach after waking. Part of onboarding ([onBack] null) and of settings.
 * [windDown]: whether to ask for the wind-down reminder's check; without, the stored one stays.
 */
@Composable
fun SleepTimesScreen(api: CoachApi, windDown: Boolean, onUnpaired: () -> Unit, onSaved: (SleepTimes) -> Unit, onBack: (() -> Unit)?) {
    val scope = rememberCoroutineScope()
    var bedtime by remember { mutableStateOf("23:00") }
    var wake by remember { mutableStateOf("07:00") }
    var check by remember { mutableStateOf("") }
    var hasWatch by remember { mutableStateOf(false) }
    var loaded by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    val leaving = remember { Leaving() }
    // What is on the page, and what was there before anything was changed.
    val typed = Triple(bedtime, wake, check.trim())
    var before by remember { mutableStateOf(typed) }

    LaunchedEffect(Unit) {
        attempt(onUnpaired) { api.sleepSettings() }.onSuccess { stored ->
            hasWatch = stored.hasWatch
            stored.times?.let {
                bedtime = it.bedtime.format(MealWindow.HHMM)
                wake = it.wake.format(MealWindow.HHMM)
                check = it.windDownCheck.orEmpty()
                before = Triple(bedtime, wake, check.trim())
            }
            loaded = true
        }.onFailure {
            if (it !is NotPairedException) error = "Couldn't load your sleep times: ${it.reason()}"
            // As with meal times: during onboarding, let the usual times be saved rather than strand the user.
            if (onBack == null) loaded = true
        }
    }

    val bed = parseTime(bedtime)
    val up = parseTime(wake)
    val problem = when {
        bed == null || up == null -> "Times are 24-hour, like 23:00 or 07:30."
        bed == up -> "Bedtime and wake time need to differ."
        check.trim().length > WIND_DOWN_CHECK_MAX -> "Keep the bedtime check under $WIND_DOWN_CHECK_MAX characters."
        else -> null
    }

    fun save() {
        busy = true
        error = null
        scope.launch {
            val times = SleepTimes(bed!!, up!!, check.trim().ifBlank { null })
            attempt(onUnpaired) { api.saveSleepTimes(times) }
                .onSuccess { onSaved(times) }
                .onFailure { if (it !is NotPairedException) error = "Couldn't save: ${it.reason()}." }
            busy = false
        }
    }
    val isChanged = loaded && typed != before
    if (onBack != null && asksToSave(leaving, isChanged, canSave = problem == null, busy, ::save, onBack)) return

    PageTitle("When you usually sleep")
    Text(
        Labels.quietHours(hasWatch),
        style = MaterialTheme.typography.bodyMedium,
    )
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Field(bedtime, { bedtime = timeTyped(it) }, Modifier.weight(1f), label = "Bedtime", singleLine = true)
        Field(wake, { wake = timeTyped(it) }, Modifier.weight(1f), label = "Wake", singleLine = true)
    }
    if (windDown) {
        Text(
            "Half an hour before bedtime the coach reminds you to wind down. Add a check for it to name, if you like.",
            style = MaterialTheme.typography.bodyMedium,
        )
        Field(
            check, { check = it.take(WIND_DOWN_CHECK_MAX + 20) }, Modifier.fillMaxWidth(),
            label = "Bedtime check (optional)", placeholder = "e.g. phone on charge in the kitchen",
            singleLine = true,
        )
    }
    WhatIsWrong(leaving, problem)
    Button(enabled = loaded && problem == null && !busy, onClick = ::save) { Text("Save") }
    onBack?.let { back ->
        OutlinedButton(onClick = { leaving.back(isChanged, back) }) { Text("Back") }
    }
    WhatIsWrong(leaving, error)
}
