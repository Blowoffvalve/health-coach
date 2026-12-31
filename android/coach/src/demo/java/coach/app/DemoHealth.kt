package coach.app

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Build
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.records.BloodGlucoseRecord
import androidx.health.connect.client.records.HeartRateRecord
import androidx.health.connect.client.records.Record
import androidx.health.connect.client.records.RestingHeartRateRecord
import androidx.health.connect.client.records.SleepSessionRecord
import androidx.health.connect.client.records.StepsRecord
import androidx.health.connect.client.records.metadata.Device
import androidx.health.connect.client.records.metadata.Metadata
import androidx.health.connect.client.units.BloodGlucose
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import kotlin.math.PI
import kotlin.math.sin
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch

/**
 * Fills an emulator's Health Connect with two made-up weeks, so that the charts have something to show. Never on a real phone, where they
 * would mix with someone's own readings: it isn't in the builds phones get, and it refuses there too.
 */
class DemoHealth : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (Build.HARDWARE !in setOf("ranchu", "goldfish")) {
            resultData = "only on an emulator"
            return
        }
        val waiting = goAsync()
        CoroutineScope(Dispatchers.IO).launch {
            waiting.resultData = try {
                val client = HealthConnectClient.getOrCreate(context)
                records(Instant.now(), ZoneId.systemDefault()).chunked(500).forEach { client.insertRecords(it) }
                "done"
            } catch (e: Exception) {
                "failed: $e"
            }
            waiting.finish()
        }
    }

    companion object {
        /**
         * A watch and a sensor whose readings come 3 hours late. The watch was off the wrist yesterday from 12 to 1 pm and from 10 pm until
         * midnight, and for one whole day.
         */
        fun records(now: Instant, zone: ZoneId): List<Record> = buildList {
            val today = now.atZone(zone).toLocalDate()
            val metadata = { Metadata.autoRecorded(Device(type = Device.TYPE_WATCH)) }
            fun at(day: LocalDate, hours: Double) = day.atStartOfDay(zone).toInstant().plusSeconds((hours * 3600).toLong())
            for (back in 13 downTo 0) {
                val day = today.minusDays(back.toLong())
                if (back == 4) continue
                val sleptAt = at(day, -1.4 + back % 3 * .4)
                val wokeAt = at(day, 6.0 + back % 2 * .5)
                if (wokeAt < now) {
                    add(SleepSessionRecord(sleptAt, null, wokeAt, null, metadata()))
                    add(RestingHeartRateRecord(wokeAt, null, 64L + back * 5 % 6, metadata()))
                }
                for (hour in 0..23) {
                    if (back == 1 && (hour == 12 || hour >= 22)) continue
                    val beats = (0 until 12).map { at(day, hour + it / 12.0) }.filter { it < now }
                        .map { HeartRateRecord.Sample(it, Math.round((if (hour < 7) 58 else 76) + 9 * sin(it.epochSecond / 2500.0))) }
                    if (beats.isNotEmpty()) add(HeartRateRecord(beats.first().time, null, beats.last().time.plusSeconds(1), null, beats, metadata()))
                    val end = at(day, hour + .75)
                    if (hour in 7..21 && end < now) add(StepsRecord(at(day, hour.toDouble()), null, end, null, 120L + (hour * 97 + back * 61) % 400, metadata()))
                }
            }
            for (n in 0 until 14 * 96) {
                val time = now.minus(Duration.ofMinutes(180L + 15 * n))
                val hour = time.atZone(zone).let { it.hour + it.minute / 60.0 }
                val meals = listOf(8.5, 13.0, 19.0).sumOf { eaten -> if (hour in eaten..eaten + 2) 48 * sin((hour - eaten) / 2 * PI) else 0.0 }
                add(BloodGlucoseRecord(time, null, metadata(), BloodGlucose.milligramsPerDeciliter(96 + 5 * sin(n / 7.0) + meals)))
            }
        }
    }
}
