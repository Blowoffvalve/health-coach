package coach.app

import java.time.Instant
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class SetupStepsTest {
    private val modules = Modules.ALL
    private val all = Sync.permissions(modules)
    private val ready = PhoneSetup(HealthAccess.of(modules, all), batteryExempt = true, canNotify = true, canFillScreen = null,
        isSamsung = false, arrived = Arrived(), said = emptySet(), withBloodPressure = false)
    private val new = ready.copy(health = HealthAccess.of(modules, emptySet()), batteryExempt = false, canNotify = false)
    private val three = listOf(SetupStep.HEALTH, SetupStep.BACKGROUND, SetupStep.NOTIFICATIONS)
    private val watch = Arrived(samsungHealth = true, watch = true)

    private val paired = Instant.parse("2026-12-28T10:00:00Z")
    private fun sample(source: String = "com.sec.android.app.shealth", device: String = "phone", type: SampleType = SampleType.STEPS,
                       written: Instant? = paired.plusSeconds(60)) =
        HealthSample("id", type, source, device, paired.minusSeconds(3600), null, null, null, emptyMap(), written)

    @Test
    fun `every phone has three steps, and one that isn't a Samsung no more`() {
        assertEquals(three, new.steps.keys.toList())
        assertEquals(three, new.left)
        assertTrue(three.all { it.always } && (SetupStep.entries - three).none { it.always })
    }

    @Test
    fun `filling the screen is a step only while the medicine alarm is to do that`() {
        assertFalse(SetupStep.FULL_SCREEN in ready.steps)
        assertEquals(listOf(SetupStep.FULL_SCREEN), ready.copy(canFillScreen = false).left)
        assertEquals(emptyList<SetupStep>(), ready.copy(canFillScreen = true).left)
        assertEquals(true, ready.copy(canFillScreen = true).steps[SetupStep.FULL_SCREEN])
        assertFalse(SetupStep.FULL_SCREEN.always)  // so the phone's report names it
    }

    @Test
    fun `a Samsung has two more, whatever the case of its maker's name`() {
        assertEquals(three + SetupStep.SAMSUNG_BATTERY + SetupStep.SAMSUNG_HEALTH, new.copy(isSamsung = true).steps.keys.toList())
        assertTrue(PhoneSetup.isSamsung("samsung") && PhoneSetup.isSamsung("Samsung"))
        assertFalse(PhoneSetup.isSamsung("Google"))
    }

    @Test
    fun `a watch's steps join once its readings arrive, blood pressure only with the feature on`() {
        val samsung = ready.copy(isSamsung = true, arrived = Arrived(samsungHealth = true), withBloodPressure = true)
        assertTrue(samsung.steps.keys.none { it.forWatch })
        assertEquals(emptyList<SetupStep>(), samsung.newForWatch)
        val both = listOf(SetupStep.WATCH_HELP, SetupStep.BLOOD_PRESSURE)
        assertEquals(both, samsung.copy(arrived = watch).newForWatch)
        assertEquals(listOf(SetupStep.WATCH_HELP), samsung.copy(arrived = watch, withBloodPressure = false).newForWatch)
        // No news any more.
        assertEquals(emptyList<SetupStep>(), samsung.copy(arrived = watch, said = setOf(SetupStep.WATCH_HELP)).newForWatch)
    }

    @Test
    fun `a setting that is on is done without a word, and opens again when it is switched off`() {
        assertEquals(emptyList<SetupStep>(), ready.left)
        assertEquals(listOf(SetupStep.BACKGROUND), ready.copy(batteryExempt = false).left)
        assertEquals(listOf(SetupStep.NOTIFICATIONS), ready.copy(canNotify = false).left)
        assertEquals(listOf(SetupStep.HEALTH), ready.copy(health = null).left)
    }

    @Test
    fun `health readings need every type and the background, and name what is missing`() {
        fun without(vararg off: String) = ready.copy(health = HealthAccess.of(modules, all - off.toSet()))
        val background = "android.permission.health.READ_HEALTH_DATA_IN_BACKGROUND"
        for ((setup, off) in listOf(
            without(SampleType.SLEEP.permission) to "sleep",
            without(background) to "reading in the background",
            without(SampleType.SLEEP.permission, SampleType.HRV.permission, SampleType.SPO2.permission, background) to
                "HRV, sleep, blood oxygen (SpO2) and reading in the background",
        )) {
            assertEquals(off, setup.stillOff)
            assertEquals(listOf(SetupStep.HEALTH), setup.left)
        }
        assertNull(ready.stillOff)
        // Before the first try: naming everything would help nobody.
        assertNull(new.stillOff)
    }

    @Test
    fun `what the app can't check is done when the person says so`() {
        val samsung = ready.copy(isSamsung = true, arrived = watch)
        assertEquals(listOf(SetupStep.SAMSUNG_BATTERY, SetupStep.WATCH_HELP), samsung.left)
        assertEquals(emptyList<SetupStep>(), samsung.copy(said = setOf(SetupStep.SAMSUNG_BATTERY, SetupStep.WATCH_HELP)).left)
        // Saying so changes nothing for what the app can check.
        assertEquals(three, new.copy(said = SetupStep.entries.toSet()).left)
    }

    @Test
    fun `Samsung Health is done once it has written something to this phone since it was paired`() {
        assertEquals(Arrived(samsungHealth = true), Arrived().with(listOf(sample()), paired))
        assertEquals(Arrived(), Arrived().with(listOf(sample(source = "com.google.android.apps.fitness", device = "watch")), paired))
        // Copied from the old phone when this one was set up.
        for (written in listOf(paired.minusSeconds(1), null)) assertEquals(Arrived(), Arrived().with(listOf(sample(written = written)), paired))
        // Paired before the app kept when.
        assertEquals(Arrived(samsungHealth = true), Arrived().with(listOf(sample(written = paired.minusSeconds(1))), null))
    }

    @Test
    fun `a watch and a blood pressure reading are told apart from the rest, and stay known`() {
        val worn = Arrived().with(listOf(sample(device = "watch", type = SampleType.HEART_RATE)), paired)
        assertEquals(watch, worn)
        assertEquals(worn, worn.with(listOf(sample()), paired))
        assertEquals(worn, worn.with(emptyList(), paired))
        val setup = ready.copy(isSamsung = true, arrived = worn, withBloodPressure = true, said = SetupStep.entries.toSet())
        assertEquals(listOf(SetupStep.BLOOD_PRESSURE), setup.left)
        assertEquals(emptyList<SetupStep>(), setup.copy(arrived = worn.with(listOf(sample(type = SampleType.BLOOD_PRESSURE)), paired)).left)
    }

    @Test
    fun `after a step comes the next one that is open, then the last screen`() {
        assertEquals(SetupStep.BACKGROUND, new.after(SetupStep.HEALTH))
        assertEquals(SetupStep.NOTIFICATIONS, new.after(SetupStep.BACKGROUND))
        assertNull(new.copy(canNotify = true).after(SetupStep.BACKGROUND))
        assertNull(new.after(SetupStep.NOTIFICATIONS))
    }

    @Test
    fun `each step has a name of its own on the server`() {
        assertEquals(SetupStep.entries, SetupStep.entries.map { SetupStep.ofWire(it.wire) })
        assertNull(SetupStep.ofWire("zz-new"))
    }
}
