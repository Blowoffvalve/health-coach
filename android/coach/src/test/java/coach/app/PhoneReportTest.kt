package coach.app

import androidx.health.connect.client.permission.HealthPermission
import java.io.File
import java.io.IOException
import java.time.Instant
import kotlin.coroutines.cancellation.CancellationException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class PhoneReportTest {
    private val withoutBloodPressure = Modules(Module.entries.toSet() - Module.BLOOD_PRESSURE)
    private val all = Sync.permissions(withoutBloodPressure)
    private val report = PhoneReport(
        number = 12,
        health = HealthAccess.of(withoutBloodPressure, all - SampleType.SLEEP.permission),
        batteryExempt = false, canNotify = true, canInstall = true, version = 518000,
        update = UpdateResult("Version 518000 installed.", Instant.parse("2026-12-05T15:00:00Z"), 518000, UpdateOutcome.INSTALLED),
        maker = "samsung", model = "SM-S921B", android = "16",
        setup = mapOf(SetupStep.SAMSUNG_BATTERY to false, SetupStep.SAMSUNG_HEALTH to true),
    )

    @Test
    fun `it is the JSON the server's tests take in`() {
        val expected = JSONObject(File("../../server/tests/fixtures/phone_report.json").readText())
        assertEquals(expected.plain(), report.toJson().plain())
    }

    /** As maps, as the order of the fields says nothing. */
    private fun JSONObject.plain(): Map<String, Any> =
        keys().asSequence().associateWith { name -> get(name).let { if (it is JSONObject) it.plain() else it.toString() } }

    @Test
    fun `with no permission left it still names every type the app asks for`() {
        val none = HealthAccess.of(withoutBloodPressure, emptySet())
        assertEquals(SampleType.entries - SampleType.BLOOD_PRESSURE, none.types.keys.toList())
        assertTrue(none.types.values.none { it })
        assertFalse(none.background)
    }

    @Test
    fun `blood pressure is in it only while the app asks for it`() {
        val access = HealthAccess.of(Modules(Module.entries.toSet()), all)
        assertEquals(false, access.types[SampleType.BLOOD_PRESSURE])
        assertTrue(HealthPermission.PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND in all && access.background)
    }

    @Test
    fun `what isn't known is null, not left out`() {
        // The result is one an app from before outcomes kept.
        val sent = report.copy(health = null, update = UpdateResult("Version 7 installed.", Instant.EPOCH)).toJson()
        for (field in listOf("health", "background", "update")) assertTrue(field, sent.has(field) && sent.isNull(field))
    }

    @Test
    fun `it goes before the sync, which runs even when it fails`() = runTest {
        for (failure in listOf(null, IOException("down"), ServerError(500, "broken"), NotPairedException(), IllegalStateException())) {
            val ran = mutableListOf<String>()
            PhoneReport.first({ ran += "report"; failure?.let { throw it } }) { ran += "sync" }
            assertEquals(listOf("report", "sync"), ran)
        }
    }

    @Test
    fun `a report goes out while a sync is running, as a later one than the sync's own`() = runTest {
        var last = 0L
        val arrived = mutableListOf<Long>()
        suspend fun send() { arrived += PhoneReport.numbered({ ++last }) { report.copy(number = it) }.number }
        val uploads = CompletableDeferred<Unit>()
        val sync = launch { PhoneReport.first(::send) { uploads.await() } }
        runCurrent()

        PhoneReport.tried(::send)

        assertTrue(sync.isActive)
        assertEquals(listOf(1L, 2L), arrived)
        uploads.complete(Unit)
    }

    @Test
    fun `the settings of a report with a higher number were read later`() = runTest {
        var last = 0L
        var canNotify = false
        val slow = CompletableDeferred<Unit>()
        val first = async { PhoneReport.numbered({ ++last }) { slow.await(); report.copy(number = it, canNotify = canNotify) } }
        val second = async { PhoneReport.numbered({ ++last }) { report.copy(number = it, canNotify = canNotify) } }
        runCurrent()
        canNotify = true
        slow.complete(Unit)
        assertEquals(listOf(1L to true, 2L to true), listOf(first, second).awaitAll().map { it.number to it.canNotify })
    }

    @Test
    fun `a sync that fails still fails, and one Android stops doesn't go on`() {
        assertThrows(IOException::class.java) { runBlocking { PhoneReport.first({}) { throw IOException("down") } } }
        var synced = false
        assertThrows(CancellationException::class.java) { runBlocking { PhoneReport.first({ throw CancellationException() }) { synced = true } } }
        assertFalse(synced)
    }
}
