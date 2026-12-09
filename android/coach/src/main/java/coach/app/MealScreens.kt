package coach.app

import android.content.Context
import android.graphics.ImageDecoder
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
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
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import java.time.format.DateTimeFormatter
import kotlin.coroutines.cancellation.CancellationException
import kotlin.math.roundToInt
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

private const val KG_PER_LB = 0.45359237
private const val CM_PER_INCH = 2.54

/** Runs a server call, turning a refused token into [onUnpaired] and any other failure into a message. */
private suspend fun <T> attempt(onUnpaired: () -> Unit, block: suspend () -> T): Result<T> = try {
    Result.success(block())
} catch (e: CancellationException) {
    throw e
} catch (e: NotPairedException) {
    onUnpaired()
    Result.failure(e)
} catch (e: Exception) {
    Result.failure(e)
}

private fun Throwable.reason() = message ?: javaClass.simpleName

/** "1,240 eaten of 1,726 · 486 left", or the overshoot as a plan for the next meal. */
@Composable
fun BudgetLines(budget: Budget, big: Boolean = true) {
    val target = budget.target
    val remaining = budget.remaining
    if (target == null || remaining == null) {
        Text("%,d kcal eaten today".format(budget.eaten))
        return
    }
    if (remaining >= 0) {
        Text("%,d kcal left".format(remaining),
            style = if (big) MaterialTheme.typography.displaySmall else MaterialTheme.typography.headlineSmall)
    } else {
        Text("%,d over today's target".format(-remaining),
            style = if (big) MaterialTheme.typography.headlineMedium else MaterialTheme.typography.titleLarge)
        Text("Keep the next meal light: vegetables and protein, a smaller swallow. Tomorrow starts fresh.")
    }
    Text("%,d eaten of %,d target".format(budget.eaten, target), style = MaterialTheme.typography.bodyMedium)
}

/** Sex, age, height and weight: the server's fallback for calories burned, so the budget works from day one. */
@Composable
fun ProfileScreen(api: CoachApi, onUnpaired: () -> Unit, onSaved: () -> Unit, onBack: (() -> Unit)?) {
    val scope = rememberCoroutineScope()
    var sex by rememberSaveable { mutableStateOf<String?>(null) }
    var age by rememberSaveable { mutableStateOf("") }
    var feet by rememberSaveable { mutableStateOf("") }
    var inches by rememberSaveable { mutableStateOf("") }
    var pounds by rememberSaveable { mutableStateOf("") }
    var loaded by rememberSaveable { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }

    LaunchedEffect(Unit) {
        if (loaded) return@LaunchedEffect
        attempt(onUnpaired) { api.profile() }.onSuccess { p ->
            if (p != null) {
                sex = p.sex
                age = p.age.toString()
                val totalInches = (p.heightCm / CM_PER_INCH).roundToInt()
                feet = (totalInches / 12).toString()
                inches = (totalInches % 12).toString()
                pounds = (p.weightKg / KG_PER_LB).roundToInt().toString()
            }
            loaded = true
        }.onFailure { if (it !is NotPairedException) error = "Couldn't load your profile: ${it.reason()}" }
    }

    val ageN = age.toIntOrNull()
    val heightIn = feet.toIntOrNull()?.let { f -> f * 12 + (inches.toIntOrNull() ?: 0) }
    val poundsN = pounds.toDoubleOrNull()
    val valid = sex != null && ageN in 18..110 && heightIn in 48..90 && poundsN != null && poundsN in 80.0..660.0

    Text("About you", style = MaterialTheme.typography.titleLarge)
    Text(
        "The coach estimates what you burn from these until Fitbit's numbers take over, then sets today's " +
            "budget 500 kcal under it (never below 1,500).",
        style = MaterialTheme.typography.bodyMedium,
    )
    Row(verticalAlignment = Alignment.CenterVertically) {
        listOf("female" to "Female", "male" to "Male").forEach { (value, label) ->
            Row(
                Modifier.selectable(selected = sex == value, onClick = { sex = value }),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                RadioButton(selected = sex == value, onClick = { sex = value })
                Text(label)
                Spacer(Modifier.width(16.dp))
            }
        }
    }
    val number = KeyboardOptions(keyboardType = KeyboardType.Number)
    OutlinedTextField(age, { age = it.filter(Char::isDigit).take(3) }, Modifier.fillMaxWidth(),
        label = { Text("Age") }, singleLine = true, keyboardOptions = number)
    Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        OutlinedTextField(feet, { feet = it.filter(Char::isDigit).take(1) }, Modifier.weight(1f),
            label = { Text("Height, ft") }, singleLine = true, keyboardOptions = number)
        OutlinedTextField(inches, { inches = it.filter(Char::isDigit).take(2) }, Modifier.weight(1f),
            label = { Text("in") }, singleLine = true, keyboardOptions = number)
    }
    OutlinedTextField(pounds, { pounds = it.filter { c -> c.isDigit() || c == '.' }.take(5) }, Modifier.fillMaxWidth(),
        label = { Text("Weight, lb") }, singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal))
    Row {
        Button(enabled = valid && !busy, onClick = {
            busy = true
            scope.launch {
                val profile = Profile(sex!!, ageN!!, heightIn!! * CM_PER_INCH, poundsN!! * KG_PER_LB)
                attempt(onUnpaired) { api.saveProfile(profile) }
                    .onSuccess { onSaved() }
                    .onFailure { if (it !is NotPairedException) error = "Couldn't save: ${it.reason()}. Is Tailscale on?" }
                busy = false
            }
        }) { Text("Save") }
        onBack?.let {
            Spacer(Modifier.width(12.dp))
            OutlinedButton(onClick = it) { Text("Back") }
        }
    }
    error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
}

/**
 * Photo → estimate → remaining budget. With [openCamera] (from the widget or tile) the camera opens at once, and
 * the estimate starts as soon as the photo comes back: a plate is logged in two taps. A caption typed before
 * taking the photo goes with it.
 */
@Composable
fun MealCaptureScreen(
    api: CoachApi,
    openCamera: Boolean,
    onCameraOpened: () -> Unit,
    onUnpaired: () -> Unit,
    onDone: () -> Unit,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var caption by rememberSaveable { mutableStateOf("") }
    // Saveable: the camera app may run long enough for Android to recreate this screen.
    var pendingCapture by rememberSaveable { mutableStateOf<String?>(null) }
    var photo by rememberSaveable { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var logged by remember { mutableStateOf<LoggedMeal?>(null) }
    var preview by remember { mutableStateOf<ImageBitmap?>(null) }

    fun estimate(uri: Uri) {
        photo = uri.toString()
        busy = true
        error = null
        scope.launch {
            preview = runCatching { thumbnail(context, uri) }.getOrNull()
            attempt(onUnpaired) { api.logMeal(Photos.jpegForUpload(context, uri), caption) }
                .onSuccess { logged = it }
                .onFailure {
                    if (it !is NotPairedException) {
                        error = "Couldn't estimate this meal: ${it.reason()}. Nothing was saved; try again, or check Tailscale."
                    }
                }
            busy = false
        }
    }

    val camera = rememberLauncherForActivityResult(ActivityResultContracts.TakePicture()) { taken ->
        val uri = pendingCapture?.let(Uri::parse)
        pendingCapture = null
        if (taken && uri != null) estimate(uri)
    }
    val gallery = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
        if (uri != null) estimate(uri)
    }
    fun takePhoto() {
        val uri = Photos.newCaptureUri(context)
        pendingCapture = uri.toString()
        camera.launch(uri)
    }
    // Once per widget/tile request: the caller stops asking as soon as the camera is open.
    LaunchedEffect(openCamera) {
        if (openCamera) {
            onCameraOpened()
            takePhoto()
        }
    }

    val result = logged
    if (result != null) {
        MealReview(result, preview)
        Button(onClick = onDone) { Text("Done") }
        return
    }

    Text("Log a meal", style = MaterialTheme.typography.titleLarge)
    preview?.let { Image(it, "Your plate", Modifier.fillMaxWidth().heightIn(max = 240.dp), contentScale = ContentScale.Fit) }
    if (busy) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            CircularProgressIndicator()
            Spacer(Modifier.width(12.dp))
            Text("Estimating… usually under 15 seconds.")
        }
        return
    }
    OutlinedTextField(caption, { caption = it.take(500) }, Modifier.fillMaxWidth(),
        label = { Text("Caption (optional)") }, placeholder = { Text("2 wraps of semo, egusi with beef") })
    Row {
        Button(onClick = { takePhoto() }) { Text("Take photo") }
        Spacer(Modifier.width(12.dp))
        OutlinedButton(onClick = {
            gallery.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))
        }) { Text("Choose photo") }
    }
    error?.let { message ->
        Text(message, color = MaterialTheme.colorScheme.error)
        photo?.let { last -> OutlinedButton(onClick = { estimate(Uri.parse(last)) }) { Text("Try again") } }
    }
    OutlinedButton(onClick = onDone) { Text("Cancel") }
}

/** The itemised estimate, its total, and what's left today. */
@Composable
private fun MealReview(logged: LoggedMeal, preview: ImageBitmap?) {
    val meal = logged.meal
    Text("Logged at ${meal.time.format(DateTimeFormatter.ofPattern("HH:mm"))}", style = MaterialTheme.typography.titleLarge)
    preview?.let { Image(it, "Your plate", Modifier.fillMaxWidth().heightIn(max = 200.dp), contentScale = ContentScale.Fit) }
    meal.caption?.let { Text("“$it”", style = MaterialTheme.typography.bodyMedium) }
    meal.items.forEach { item ->
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text(item.name, Modifier.weight(1f))
            Text("%,d kcal".format(item.kcal))
        }
    }
    HorizontalDivider()
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
        Text("Total", style = MaterialTheme.typography.titleMedium)
        Text("%,d kcal".format(meal.totalKcal), style = MaterialTheme.typography.titleMedium)
    }
    Text("Estimated on the high side on purpose, so a deficit stays a deficit.", style = MaterialTheme.typography.bodySmall)
    Spacer(Modifier.width(8.dp))
    BudgetLines(logged.budget, big = false)
}

private suspend fun thumbnail(context: Context, uri: Uri): ImageBitmap = withContext(Dispatchers.IO) {
    ImageDecoder.decodeBitmap(ImageDecoder.createSource(context.contentResolver, uri)) { decoder, info, _ ->
        val scale = minOf(1.0, 720.0 / maxOf(info.size.width, info.size.height))
        decoder.setTargetSize(maxOf(1, (info.size.width * scale).toInt()), maxOf(1, (info.size.height * scale).toInt()))
    }.asImageBitmap()
}
