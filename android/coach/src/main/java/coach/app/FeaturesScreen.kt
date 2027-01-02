package coach.app

import android.annotation.SuppressLint
import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.ClipData
import android.content.Intent
import android.net.Uri
import android.provider.MediaStore
import android.view.ContextThemeWrapper
import android.webkit.CookieManager
import android.webkit.URLUtil
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import java.net.URI
import java.net.URLDecoder
import kotlin.math.roundToInt
import kotlinx.coroutines.launch

/**
 * The owner's pages on the server (`coach/web.py`) that the app shows as its own: conditions, measurements, features, the
 * choice of Home, their preferences, the record of changes, the medicines, the blood pressure,
 * the lab reports, and  * who can see the data. Caregivers use some of them in a browser.
 */
object FeaturePages {
    const val FEATURES = "/people/mine/features"

    /** Text or voice, and quiet hours: the owner's own, the same in every circle they are in. */
    const val PREFERENCES = "/people/mine/preferences"
    const val SET_UP = "/people/mine/setup"

    /** Who can see the owner's data, with the ways to add someone and to stop. */
    const val WHO = "/people/mine/who"
    const val ADD = "$WHO/add"

    const val MEDICINES = "/people/mine/medicines"

    /** How medicine reminders reach the owner. */
    const val REMINDERS = "/people/mine/reminders"
    const val BLOOD_PRESSURE = "/people/mine/blood-pressure/readings"
    const val TYPE_READING = "$BLOOD_PRESSURE/add"
    const val VERY_HIGH = "/people/mine/blood-pressure/very-high"

    /** Saying a reading aloud: the app has its own screen for it ([SayReadingScreen]). */
    const val SAY_READING = "$BLOOD_PRESSURE/say"
    const val LAB_REPORTS = "/people/mine/lab-reports"

    /** Counts what is left again, after coach was off. */
    const val RECOUNT = "$MEDICINES/recount"

    /** Saving a copy: the app has its own screen for it ([ExportScreen]). */
    const val COPY = "/people/mine/copy"

    /** Whether [page] is one of the owner's, and nothing that would lead to another server. */
    fun isMine(page: String): Boolean = Regex("/people/mine/[a-z/-]+").matches(page)

    fun medicine(id: Long) = "$MEDICINES/$id"

    /** Asks whether to let in someone who has joined. */
    fun allow(caregiver: Long) = "$WHO/$caregiver/allow"

    /** Says that sharing with someone has stopped. */
    fun stopped(caregiver: Long) = "$WHO/$caregiver/stopped"

    /** The message in a `coach://share` link, which the invitation page has for the phone's share sheet; null for any other. */
    fun shared(url: String): String? {
        val link = runCatching { URI(url) }.getOrNull()?.takeIf { it.scheme == "coach" && it.host == "share" } ?: return null
        return link.rawQuery?.takeIf { it.startsWith("text=") }?.let { URLDecoder.decode(it.removePrefix("text="), Charsets.UTF_8) }
    }

    /** Whether the web view may open [url]: only these pages, on the paired [server]. Anything else closes it. */
    fun shows(server: String, url: String): Boolean {
        val asked = runCatching { URI(url) }.getOrNull() ?: return false
        val own = URI(server)
        return asked.scheme == own.scheme && asked.rawAuthority == own.rawAuthority && asked.path.orEmpty().startsWith("/people/")
    }

    /** Whether [url] is the page of the paired [server] that stands for [SayReadingScreen]. */
    fun isSayReading(server: String, url: String): Boolean = shows(server, url) && URI(url).path.endsWith("/blood-pressure/readings/say")

    /** Where Android's back goes from [page] when it is the first one shown, as its own link at the top does; null: out of the pages. */
    fun above(page: String): String? = if (page == TYPE_READING || page == VERY_HIGH) BLOOD_PRESSURE else null

    /** The path of a file to download at [url], to fetch as this phone; null if it isn't one of these pages, which mustn't get its token. */
    fun file(server: String, url: String): String? = if (shows(server, url)) URI(url).rawPath else null

    /** Signs the web view in as this phone. Out of reach of scripts, and only until the app ends. */
    fun cookie(server: String, token: String): String =
        "coach_phone=$token; Path=/people/; HttpOnly; SameSite=Strict" + if (URI(server).scheme == "https") "; Secure" else ""
}

/** A browser's text size without a choice of its own, which the pages' sizes go by. */
private const val BASE_FONT = 16

/** Shows [page] and those it leads to, without an address bar. [onDone]: the owner went back past the first one. [onSayReading]: they want to say one. */
@SuppressLint("SetJavaScriptEnabled") // The server's own pages, which allow only the script they come with.
@Composable
fun FeaturesScreen(server: String, token: String, page: String, onUnpaired: () -> Unit, onSayReading: () -> Unit, onDone: () -> Unit) {
    val base = remember(server) { server.trimEnd('/') }
    var web by remember { mutableStateOf<WebView?>(null) }
    var failed by remember { mutableStateOf(false) }
    // The page with nothing behind it, and whether what was before it still has to be forgotten.
    var first by remember { mutableStateOf(page) }
    var forget by remember { mutableStateOf(false) }
    // A page asked for a photo of a medicine or a lab report: from the camera, or one on the phone. It is always answered, or it couldn't ask again.
    var waiting by remember { mutableStateOf<ValueCallback<Array<Uri>>?>(null) }
    var shot by remember { mutableStateOf<Uri?>(null) }
    val pickPhoto = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        // The camera says nothing about where it put the photo: where it was told to.
        val photo = if (result.resultCode == Activity.RESULT_OK) result.data?.data ?: shot else null
        waiting?.onReceiveValue(listOfNotNull(photo).toTypedArray())
        waiting = null
    }
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    // What is said about a file that a page offers to download, until the owner closes it; they can't while it is being saved.
    var said by remember { mutableStateOf<String?>(null) }
    var saving by remember { mutableStateOf(false) }
    var saveProblem by remember { mutableStateOf<String?>(null) }
    fun save(path: String, name: String, mime: String) {
        if (saving) return
        saving = true
        said = "Saving…"
        scope.launch {
            attempt(onUnpaired) { saveToDownloads(context, name, mime) { CoachApi(base, token).file(path, it) } }
                .onSuccess { said = "Saved in Downloads as $it." }
                .onFailure {
                    said = null
                    if (it !is NotPairedException) saveProblem = "Couldn't save it: ${it.reason()}. Try again."
                }
            saving = false
        }
    }
    BackHandler {
        val shown = web?.takeIf { !failed }
        val above = FeaturePages.above(first)
        when {
            shown == null -> onDone()
            shown.canGoBack() && !forget -> shown.goBack()
            above != null -> {
                first = above
                forget = true
                shown.loadUrl(base + above)
            }
            else -> onDone()
        }
    }
    if (failed) {
        Column(Modifier.padding(16.dp), Arrangement.spacedBy(GAP)) {
            Problem("Couldn't reach the server.")
            Button(onClick = { failed = false; forget = false }) { Text("Try again") }
            OutlinedButton(onClick = onDone) { Text("Back") }
        }
        return
    }
    val isDark = isSystemInDarkTheme()
    AndroidView(
        modifier = Modifier.fillMaxSize(),
        factory = {
            // Light or dark, as the app's own screens are: the pages follow the theme they are shown in.
            WebView(ContextThemeWrapper(context, if (isDark) android.R.style.Theme_Material_NoActionBar else android.R.style.Theme_Material_Light_NoActionBar)).apply {
                settings.javaScriptEnabled = true
                // The phone's text size, as a browser has it: the pages' own sizes, and how they lay out large text, go by the base size.
                // By itself a WebView enlarges only the letters, and the room for them stays as it was.
                settings.textZoom = 100
                settings.defaultFontSize = (BASE_FONT * resources.configuration.fontScale).roundToInt()
                // To read a lab report, whose picture opens by itself.
                settings.builtInZoomControls = true
                settings.displayZoomControls = false
                settings.allowFileAccess = false
                settings.allowContentAccess = false
                webChromeClient = object : WebChromeClient() {
                    override fun onShowFileChooser(view: WebView, callback: ValueCallback<Array<Uri>>, params: FileChooserParams): Boolean {
                        waiting?.onReceiveValue(null)
                        waiting = callback
                        val to = Photos.newCaptureUri(context).also { shot = it }
                        val camera = Intent(MediaStore.ACTION_IMAGE_CAPTURE).putExtra(MediaStore.EXTRA_OUTPUT, to)
                            .addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION or Intent.FLAG_GRANT_READ_URI_PERMISSION)
                            .apply { clipData = ClipData.newRawUri(null, to) }
                        val pick = Intent(Intent.ACTION_GET_CONTENT).setType("image/*").addCategory(Intent.CATEGORY_OPENABLE)
                        return try {
                            pickPhoto.launch(Intent.createChooser(pick, null).putExtra(Intent.EXTRA_INITIAL_INTENTS, arrayOf(camera)))
                            true
                        } catch (e: ActivityNotFoundException) {
                            waiting = null
                            false
                        }
                    }
                }
                webViewClient = object : WebViewClient() {
                    override fun onPageFinished(view: WebView, url: String) {
                        // Or back would lead from it to the page it is above.
                        if (forget && url == base + first) {
                            view.clearHistory()
                            forget = false
                        }
                    }

                    override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                        if (FeaturePages.isSayReading(base, request.url.toString())) {
                            onSayReading()
                            return true
                        }
                        if (FeaturePages.shows(base, request.url.toString())) return false
                        FeaturePages.shared(request.url.toString())?.let { message ->
                            val send = Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, message)
                            context.startActivity(Intent.createChooser(send, null))
                            return true
                        }
                        onDone()
                        return true
                    }

                    override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
                        if (request.isForMainFrame) failed = true
                    }

                    override fun onReceivedHttpError(view: WebView, request: WebResourceRequest, response: WebResourceResponse) {
                        if (!request.isForMainFrame) return
                        // Past the last page: "/" asks a browser to sign in, which says nothing about this phone.
                        if (!FeaturePages.shows(base, request.url.toString())) return onDone()
                        when (response.statusCode) {
                            401 -> onUnpaired()
                            // A server from before these pages, or one that is starting; the pages explain the others.
                            404, in 500..599 -> failed = true
                        }
                    }
                }
                setDownloadListener { url, _, disposition, mime, _ ->
                    FeaturePages.file(base, url)?.let { save(it, URLUtil.guessFileName(url, disposition, mime), mime) }
                }
                CookieManager.getInstance().setCookie(base, FeaturePages.cookie(base, token)) { loadUrl(base + first) }
                web = this
            }
        },
        onRelease = {
            CookieManager.getInstance().removeAllCookies(null)
            it.destroy()
            web = null
        },
    )
    said?.let {
        AlertDialog(
            onDismissRequest = { if (!saving) said = null },
            text = { Text(it) },
            confirmButton = { TextButton(onClick = { said = null }, enabled = !saving) { Text("OK") } },
        )
    }
    saveProblem?.let {
        AlertDialog(
            onDismissRequest = { saveProblem = null },
            text = { Problem(it) },
            confirmButton = { TextButton(onClick = { saveProblem = null }) { Text("OK") } },
        )
    }
}
