package coach.spike

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import androidx.core.content.ContextCompat
import androidx.health.connect.client.HealthConnectClient
import java.io.File
import java.time.Duration
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

/** One freshness snapshot: Health Connect report plus visible calendars, appended to the app-private log. */
object Snapshot {
    private const val LOG_FILE = "freshness.log"

    /**
     * Reads Health Connect and the calendar provider, renders the report, and appends it to [LOG_FILE]
     * (read with `adb shell run-as coach.spike cat files/freshness.log`). Never written to logcat: it holds health data.
     * [trigger] says whether the app or the background job took it.
     */
    suspend fun take(context: Context, trigger: String): String {
        val reader = HealthReader(HealthConnectClient.getOrCreate(context))
        val result = reader.read()
        val now = Instant.now()
        val report = "[$trigger] " + render(freshnessReport(result.samples, now), now) +
            result.failures.entries.joinToString("") { (type, why) -> "\nread failed: ${type.label}: ${why.take(120)}" } +
            "\ncalendars:\n" + calendarText(context)
        File(context.filesDir, LOG_FILE).appendText(report + "\n\n")
        return report
    }

    fun hasCalendarPermission(context: Context) =
        ContextCompat.checkSelfPermission(context, Manifest.permission.READ_CALENDAR) == PackageManager.PERMISSION_GRANTED

    private fun calendarText(context: Context): String {
        if (!hasCalendarPermission(context)) return "(no calendar permission)"
        val cals = readCalendars(context)
        return if (cals.isEmpty()) "(none)" else cals.joinToString("\n") {
            "${it.account} [${it.accountType}] ${it.name}${if (it.visible) "" else " (hidden)"}"
        }
    }

    private val TIME = DateTimeFormatter.ofPattern("EEE HH:mm").withZone(ZoneId.systemDefault())

    private fun render(rows: List<Row>, now: Instant): String = buildString {
        appendLine("checked ${TIME.format(now)} (${ZoneId.systemDefault()})")
        appendLine("age = now - newest sample; last = newest sample's delay to Health Connect; median = over ${HealthReader.WINDOW.toHours()} h")
        val fmt = "%-22s %-8s %-9s %-6s %-6s %s"
        appendLine(fmt.format("type", "source", "newest", "age", "last", "median"))
        val unknown = rows.map { it.source }.filter { '.' in it }.distinct()
        rows.forEach { r ->
            val source = if ('.' in r.source) "src${unknown.indexOf(r.source) + 1}" else r.source
            appendLine(fmt.format(r.type.label, source, r.newest?.let(TIME::format) ?: "-",
                r.age.short(), r.newestDelay.short(), r.arrivalDelay.short()))
        }
        unknown.forEachIndexed { i, pkg -> appendLine("src${i + 1} = $pkg") }
    }.trimEnd()

    private fun Duration?.short(): String = when {
        this == null -> "-"
        toMinutes() < 60 -> "${toMinutes()}m"
        toHours() < 48 -> "${toHours()}h${"%02d".format(toMinutesPart())}"
        else -> "${toDays()}d"
    }
}
