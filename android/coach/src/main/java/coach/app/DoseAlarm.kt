package coach.app

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.Color
import android.media.AudioAttributes
import android.media.MediaPlayer
import android.media.RingtoneManager
import android.media.ToneGenerator
import android.media.AudioManager
import android.net.Uri
import android.os.Bundle
import android.os.CombinedVibration
import android.os.IBinder
import android.os.VibrationAttributes
import android.os.VibrationEffect
import android.os.VibratorManager
import android.provider.Settings as AndroidSettings
import android.util.Log
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.LocalTextStyle
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ProvideTextStyle
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.LineBreak
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.app.NotificationCompat
import java.time.OffsetDateTime
import kotlin.coroutines.resume
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withTimeoutOrNull

/** The last step of a medicine's reminder: rings like an alarm clock and says what is due, over the lock screen or with a notification to answer. */
object DoseAlarm {
    /** While [DoseAlarmService] has its notification up. */
    @Volatile var ringing = false
        internal set

    /** Whether Android lets the alarm fill the screen. Without, it is a notification that rings and speaks all the same. */
    fun mayFillScreen(context: Context) = context.getSystemService(NotificationManager::class.java).canUseFullScreenIntent()

    fun allowIntent(context: Context) = Intent(AndroidSettings.ACTION_MANAGE_APP_USE_FULL_SCREEN_INTENT, Uri.parse("package:${context.packageName}"))

    /** A dose has just come to this step ([rings]), or what is due has changed: an alarm with nothing left to ask stops. */
    fun update(context: Context, rings: Boolean) {
        if (rings) try {
            context.startForegroundService(Intent(context, DoseAlarmService::class.java))
        } catch (e: IllegalStateException) {
            // Only where Android gave no exact alarm: the notification is there.
            Log.i("Coach", "medicine alarm: couldn't start (${e.javaClass.simpleName})")
        } else if (DoseReminders.speaking(context).isEmpty()) silence(context)
    }

    /** Quiet until the next repeat. */
    fun silence(context: Context) {
        context.stopService(Intent(context, DoseAlarmService::class.java))
    }
}

/** Holds the alarm while it rings: the phone's alarm sound, then the sentence, over and over for [RINGS_FOR]. */
class DoseAlarmService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private var ringing: Job? = null
    private var player: MediaPlayer? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        startForeground(NOTIFICATION, notification(), ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
        // Only once it is up, so that a dose always has one of the two.
        DoseAlarm.ringing = true
        DoseReminders.showAgain(this)
        ringing?.cancel()
        ringing = scope.launch {
            withTimeoutOrNull(RINGS_FOR) { ring() }
            stopSelf()
        }
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        scope.cancel()
        player?.release()
        getSystemService(VibratorManager::class.java).cancel()
        DoseAlarm.ringing = false
        DoseReminders.showAgain(this)
        super.onDestroy()
    }

    private suspend fun ring() {
        val name = DoseReminders.plan(this)?.name
        // One of each medicine's sentences: any that has been read already, else read now, while it rings.
        val said = mutableMapOf<String, String>()
        while (true) {
            for (r in DoseReminders.speaking(this)) said.getOrPut(r.dose.id) {
                val sentences = r.say.map { ReminderWords.spoken(name, it, r.medicine.name) }
                sentences.filter { DoseVoice.file(this, it).exists() }.ifEmpty { sentences }.random()
            }
            val reading = scope.launch { DoseVoice.read(this@DoseAlarmService, said.values) }
            vibrate()
            play(RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM), RING_MS)
            withTimeoutOrNull(WAIT_FOR_VOICE_MS) { reading.join() }
            for ((dose, sentence) in said) {
                // Asked again each time: one that was taken meanwhile mustn't be called for.
                val file = DoseVoice.file(this, sentence)
                if (file.exists() && DoseReminders.speaking(this).any { it.dose.id == dose }) play(Uri.fromFile(file), null)
            }
            delay(PAUSE_MS)
        }
    }

    private fun vibrate() {
        val pattern = VibrationEffect.createWaveform(longArrayOf(0, 700, 500, 700, 500, 700), -1)
        getSystemService(VibratorManager::class.java).vibrate(CombinedVibration.createParallel(pattern), VibrationAttributes.createForUsage(VibrationAttributes.USAGE_ALARM))
    }

    /** Plays [sound] as an alarm, heard in silent mode too: to its end, or in a loop [forMs] long. */
    private suspend fun play(sound: Uri?, forMs: Long?) {
        player?.release()
        val opened = MediaPlayer().also { player = it }
        try {
            opened.setAudioAttributes(ALARM_SOUND)
            opened.setDataSource(this, requireNotNull(sound))
            opened.prepare()
            opened.isLooping = forMs != null
            if (forMs != null) {
                opened.start()
                delay(forMs)
                opened.stop()
            } else suspendCancellableCoroutine { done ->
                opened.setOnCompletionListener { if (done.isActive) done.resume(Unit) }
                opened.setOnErrorListener { _, _, _ -> if (done.isActive) done.resume(Unit); true }
                opened.start()
            }
        } catch (e: Exception) {
            if (e is kotlinx.coroutines.CancellationException) throw e
            // No alarm sound chosen, or it can't be read before the first unlock.
            Log.i("Coach", "medicine alarm: couldn't play (${e.javaClass.simpleName})")
            if (forMs != null) {
                val tone = ToneGenerator(AudioManager.STREAM_ALARM, ToneGenerator.MAX_VOLUME)
                try {
                    tone.startTone(ToneGenerator.TONE_CDMA_ALERT_CALL_GUARD, forMs.toInt())
                    delay(forMs)
                } finally {
                    tone.release()
                }
            }
        }
    }

    private fun notification(): Notification {
        getSystemService(NotificationManager::class.java).createNotificationChannel(
            // The service makes the sound, also where notifications are silenced.
            NotificationChannel(CHANNEL, "Medicine alarm", NotificationManager.IMPORTANCE_HIGH).apply {
                setSound(null, null)
                enableVibration(false)
                lockscreenVisibility = Notification.VISIBILITY_PUBLIC
            },
        )
        val due = DoseReminders.speaking(this)
        val screen = PendingIntent.getActivity(this, 0, Intent(this, DoseAlarmActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val plan = DoseReminders.plan(this)
        val showName = plan?.showName ?: true
        return NotificationCompat.Builder(this, CHANNEL)
            .setSmallIcon(R.drawable.ic_medicine)
            .setContentTitle(if (due.isEmpty()) "Medicines" else ReminderWords.timeFor(due))
            .setContentText(if (showName) due.joinToString { it.dose.name } else null)
            .setCategory(NotificationCompat.CATEGORY_ALARM)
            .setPriority(NotificationCompat.PRIORITY_MAX)
            .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
            .setOngoing(true)
            .setContentIntent(screen)
            .setForegroundServiceBehavior(NotificationCompat.FOREGROUND_SERVICE_IMMEDIATE)
            // In a color it stands on its own. Android puts a plain one in a group with any other message of Coach's, its buttons folded away.
            .setColorized(true).setColor(BLUE)
            .apply {
                if (plan?.fullScreen != false) setFullScreenIntent(screen, true)
                // For several, the screen has a button for each.
                due.singleOrNull()?.let { addAction(R.drawable.ic_medicine, "Taken", DoseReminders.answerIntent(this@DoseAlarmService, it.dose.id, taken = true)) }
                addAction(0, "Not now", PendingIntent.getBroadcast(this@DoseAlarmService, 0,
                    Intent(this@DoseAlarmService, DoseReceiver::class.java).setAction(DoseReceiver.NOT_NOW), PendingIntent.FLAG_IMMUTABLE))
            }
            .build()
    }

    private companion object {
        const val NOTIFICATION = 4 // the connection's have 1 and 3, LingoAlert has 2
        const val CHANNEL = "medicine-alarm"
        const val RINGS_FOR = 120_000L
        const val RING_MS = 6_000L
        const val PAUSE_MS = 2_000L
        const val WAIT_FOR_VOICE_MS = 5_000L
        const val BLUE = 0xFF0B4FC4.toInt()  // the app's own (CoachTheme)
        val ALARM_SOUND: AudioAttributes = AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ALARM)
            .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build()
    }
}

/** The alarm's screen, over the lock screen too. It opens by itself on a locked phone, or from the notification: what to take, "Taken", and "Not now". */
class DoseAlarmActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // White icons on the bars, in light and dark.
        enableEdgeToEdge(SystemBarStyle.dark(Color.TRANSPARENT), SystemBarStyle.dark(Color.TRANSPARENT))
        setShowWhenLocked(true)
        setTurnScreenOn(true)
        setContent { AlarmTheme { Surface(Modifier.fillMaxSize()) { AlarmScreen() } } }
    }

    @Composable
    private fun AlarmScreen() {
        val changed by DoseReminders.changed.collectAsState()
        val due = remember(changed) { DoseReminders.speaking(this) }
        val name = remember { DoseReminders.plan(this)?.name }
        var alarm by remember { mutableStateOf(AskedFor()) }
        var taken by remember { mutableStateOf<Set<String>>(emptySet()) }
        LaunchedEffect(due) {
            if (alarm.isOver(due)) taken = emptySet()
            alarm = alarm.with(due)
            if (due.isEmpty() && taken.isEmpty()) finish()
        }
        val answer = { dose: String, was: Boolean ->
            taken = if (was) taken + dose else taken - dose
            DoseReminders.answer(this, dose, was)
        }
        val shown = alarm.asked.filter { a -> a.dose.id in taken || due.any { it.dose.id == a.dose.id } }
        if (due.isEmpty()) {
            val names = shown.map { it.dose.name }
            return AlarmPage(
                words = {
                    AlarmTitle(if (name == null) "Well done" else "Well done, $name")
                    Text("${names.joinToString(" and ")} ${if (names.size > 1) "are" else "is"} marked as taken.")
                },
                buttons = {
                    Button(onClick = ::finish) { ButtonText("Close") }
                    OutlinedButton(onClick = { taken.forEach { answer(it, false) } }) { ButtonText("Undo: I haven't taken ${if (names.size > 1) "them" else "it"}") }
                },
            )
        }
        val (atBottom, others) = shown.partition { it.dose.id == alarm.alone }
        val hasJoined = alarm.asked.size > 1
        AlarmPage(
            keepsBottom = alarm.alone != null,
            words = {
                Text(Words.clock(OffsetDateTime.now()))
                AlarmTitle(ReminderWords.timeFor(due))
                if (!hasJoined) atBottom.forEach { MedicineWords(it) }
                for (r in others) key(r.dose.id) {
                    MedicineWords(r)
                    TakenButton(r.dose.id in taken) { answer(r.dose.id, it) }
                }
            },
            buttons = {
                for (r in atBottom) key(r.dose.id) {
                    if (hasJoined) MedicineWords(r)
                    TakenButton(r.dose.id in taken) { answer(r.dose.id, it) }
                }
                OutlinedButton(onClick = {
                    DoseAlarm.silence(this@DoseAlarmActivity)
                    finish()
                }) { ButtonText(ReminderWords.notNow(due.mapNotNull { it.nextRepeat }.minOrNull())) }
            },
        )
    }
}

/**
 * What an open alarm has [asked] for, each in its place also once taken. [alone]: the one it opened for, if that was a single one. Its "Taken"
 * is at the bottom and stays there when others join, which go above it: where a button was, there is never one for another medicine.
 */
data class AskedFor(val asked: List<Reminding> = emptyList(), val alone: String? = null) {
    /** Whether [due] is a new alarm: what this one asked for is no longer its business. */
    fun isOver(due: List<Reminding>) = due.isNotEmpty() && asked.none { a -> due.any { it.dose.id == a.dose.id } }

    fun with(due: List<Reminding>) =
        if (isOver(due)) AskedFor(due, due.singleOrNull()?.dose?.id)
        else copy(asked = asked + due.filter { d -> asked.none { it.dose.id == d.dose.id } })
}

/**
 * [words] at the top and [buttons] at the bottom, where a thumb is; they scroll together when they don't fit. With [keepsBottom], the buttons
 * stay where they are when more words come; without it, the words do.
 */
@Composable
private fun AlarmPage(keepsBottom: Boolean = false, words: @Composable ColumnScope.() -> Unit, buttons: @Composable ColumnScope.() -> Unit) = BoxWithConstraints(Modifier.fillMaxSize().safeDrawingPadding()) {
    // Counted from the bottom, the furthest there is: it opens at the top either way.
    val scroll = key(keepsBottom) { rememberScrollState(if (keepsBottom) Int.MAX_VALUE else 0) }
    Column(Modifier.verticalScroll(scroll, reverseScrolling = keepsBottom).fillMaxWidth().heightIn(min = maxHeight).padding(start = GAP, top = 36.dp, end = GAP, bottom = 25.dp), Arrangement.SpaceBetween) {
        ProvideTextStyle(LocalTextStyle.current.copy(textAlign = TextAlign.Center)) {
            Column(Modifier.fillMaxWidth(), Arrangement.spacedBy(GAP), Alignment.CenterHorizontally, words)
            Column(Modifier.fillMaxWidth().padding(top = 29.dp), Arrangement.spacedBy(13.dp), content = buttons)
        }
    }
}

@Composable
private fun MedicineWords(r: Reminding) = Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {
    Text(r.dose.fullName, textAlign = TextAlign.Center, style = MaterialTheme.typography.titleLarge.copy(fontSize = 23.sp, lineHeight = 32.sp))
    if (r.dose.howMany.isNotEmpty()) Text(r.dose.howMany, textAlign = TextAlign.Center, style = MaterialTheme.typography.bodyLarge.copy(fontSize = 23.sp, lineHeight = 32.sp))
}

private const val NEW_FOR_MS = 700L

@Composable
private fun AlarmTitle(text: String) = Text(text, Modifier.semantics { heading() }, textAlign = TextAlign.Center,
    style = MaterialTheme.typography.displaySmall.copy(fontSize = 36.sp, lineHeight = 41.sp, lineBreak = LineBreak.Heading))

/**
 * As large as unsteady hands need. Once [isTaken] it takes that back, in the same place. A tap just after it appears was meant for what was
 * there before, such as "Close", so it doesn't count.
 */
@Composable
private fun TakenButton(isTaken: Boolean, onAnswer: (Boolean) -> Unit) {
    var isNew by remember { mutableStateOf(true) }
    LaunchedEffect(Unit) {
        delay(NEW_FOR_MS)
        isNew = false
    }
    val size = Modifier.fillMaxWidth().heightIn(min = 78.dp)
    val shape = RoundedCornerShape(16.dp)
    if (isTaken) OutlinedButton(onClick = { onAnswer(false) }, size, shape = shape) { ButtonText("Marked as taken. Undo") }
    else Button(onClick = { if (!isNew) onAnswer(true) }, size, shape = shape) {
        Sign(CoachIcon.CHECK, LocalContentColor.current, Modifier.padding(end = 13.dp), size = 39.sp)
        Text("Taken", fontSize = 26.sp, lineHeight = 36.sp)
    }
}
