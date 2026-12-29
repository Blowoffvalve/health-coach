package coach.app

import java.io.File
import java.io.IOException
import java.time.Clock
import java.time.Duration
import java.time.Instant
import java.time.ZoneOffset
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class AppUpdaterTest {
    @get:Rule val tmp = TemporaryFolder()

    private val state = InMemoryUpdateState()
    private var now = Instant.parse("2026-12-26T09:00:00Z")
    private var published: AppRelease? = null
    private var served = "eleven"
    private var mayInstall = true
    private var inUse = false
    private var installFails = false
    private var openedMeanwhile = false
    private var downloads = 0
    private val installed = mutableListOf<Pair<Long, String>>()

    @Before
    fun publishEleven() {
        published = release(11, "eleven")
    }

    // SHA-256 worked out by the code under test only for the fakes; `sha256` itself is checked against a known value.
    private fun release(version: Long, content: String) =
        AppRelease(version, tmp.root.resolve("sha").apply { writeText(content) }.let(::sha256))

    private suspend fun sync(running: Long = 10) = AppUpdater(
        running, state, File(tmp.root, "updates"), Clock.fixed(now, ZoneOffset.UTC),
        latest = { published },
        download = { to -> downloads++; to.writeText(served) },
        mayInstall = { mayInstall },
        inUse = { inUse },
        install = { apk, version ->
            if (installFails) throw IOException("no space")
            if (!openedMeanwhile) installed += version to apk.readText()
            !openedMeanwhile
        },
    ).run()

    private fun kept() = File(tmp.root, "updates").list().orEmpty().toList()

    @Test
    fun `sha256 of a file`() {
        val file = tmp.newFile().apply { writeText("abc") }
        assertEquals("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad", sha256(file))
    }

    @Test
    fun `a newer version is downloaded and installed`() = runTest {
        sync()
        assertEquals(listOf(11L to "eleven"), installed)
    }

    @Test
    fun `nothing happens with nothing published, or a version that isn't newer`() = runTest {
        for (release in listOf(null, release(10, "ten"), release(9, "nine"))) {
            published = release
            sync()
        }
        assertEquals(0, downloads)
        assertEquals(emptyList<Any>(), installed)
        assertNull(state.result)
    }

    @Test
    fun `a build whose SHA-256 differs is deleted and not installed, and not fetched again for a day`() = runTest {
        served = "damaged"
        sync()
        now += Duration.ofHours(1)
        sync()
        assertEquals(emptyList<Any>(), installed)
        assertEquals(emptyList<String>(), kept())
        assertEquals(1, downloads)
        assertTrue(state.result!!.text.contains("damaged"))
        assertEquals(11L to UpdateOutcome.DAMAGED, state.result!!.let { it.version to it.outcome })
    }

    @Test
    fun `while the phone is in use the build waits, downloaded once`() = runTest {
        inUse = true
        sync()
        sync()
        assertEquals(emptyList<Any>(), installed)
        inUse = false
        sync()
        assertEquals(listOf(11L to "eleven"), installed)
        assertEquals(1, downloads)
    }

    @Test
    fun `a version that failed is tried again a day later, not sooner`() = runTest {
        installFails = true
        sync()
        assertTrue(state.result!!.text.contains("no space"))
        assertEquals(11L to UpdateOutcome.FAILED, state.result!!.let { it.version to it.outcome })
        installFails = false
        now += Duration.ofHours(23).plusMinutes(59)
        sync()
        assertEquals(emptyList<Any>(), installed)
        now += Duration.ofMinutes(1)
        sync()
        assertEquals(listOf(11L to "eleven"), installed)
    }

    @Test
    fun `an attempt that never reported back, or waits to be confirmed, also counts for the day`() = runTest {
        sync()
        now += Duration.ofMinutes(15)
        sync()
        assertEquals(1, installed.size)
    }

    @Test
    fun `a newer version than the one that failed is tried at once`() = runTest {
        installFails = true
        sync()
        installFails = false
        published = release(12, "twelve")
        served = "twelve"
        sync()
        assertEquals(listOf(12L to "twelve"), installed)
        assertEquals(listOf("12.apk"), kept())
    }

    @Test
    fun `a clock set back doesn't stop updates for longer than a day`() = runTest {
        installFails = true
        sync()
        installFails = false
        now -= Duration.ofDays(30)
        sync()
        assertEquals(1, installed.size)
    }

    @Test
    fun `without the permission nothing is downloaded, and allowing it is enough`() = runTest {
        mayInstall = false
        sync()
        assertEquals(0, downloads)
        assertTrue(state.result!!.text.contains("Allow"))
        assertEquals(11L to UpdateOutcome.NOT_ALLOWED, state.result!!.let { it.version to it.outcome })
        mayInstall = true
        sync()
        assertEquals(1, installed.size)
    }

    @Test
    fun `a download cut short is tried again at the next sync`() = runTest {
        val cut = AppUpdater(10, state, File(tmp.root, "updates"), Clock.fixed(now, ZoneOffset.UTC), { published },
            download = { it.writeText("ele"); throw IOException("gone") }, { true }, { false }, { _, _ -> true })
        assertThrows(IOException::class.java) { kotlinx.coroutines.runBlocking { cut.run() } }
        assertTrue(state.result!!.text.contains("couldn't be downloaded"))
        assertEquals(11L to UpdateOutcome.NOT_DOWNLOADED, state.result!!.let { it.version to it.outcome })
        sync()
        assertEquals(listOf(11L to "eleven"), installed)
    }

    @Test
    fun `picking up the phone just before the install puts it off to the next sync`() = runTest {
        openedMeanwhile = true
        sync()
        assertTrue(state.result!!.text.contains("hasn't been used for a while"))
        assertEquals(11L to UpdateOutcome.WAITS_FOR_EXIT, state.result!!.let { it.version to it.outcome })
        openedMeanwhile = false
        sync()
        assertEquals(listOf(11L to "eleven"), installed)
    }

    @Test
    fun `a kept build that got damaged is fetched again`() = runTest {
        inUse = true
        sync()
        File(tmp.root, "updates/11.apk").writeText("ele")
        inUse = false
        sync()
        assertEquals(listOf(11L to "eleven"), installed)
        assertEquals(2, downloads)
    }

    @Test
    fun `once the new version runs, the result says so and the build is deleted`() = runTest {
        sync()
        now += Duration.ofMinutes(1)
        state.replaced(running = 11, now)
        assertEquals("Version 11 installed.", state.result!!.text)
        assertEquals(11L to UpdateOutcome.INSTALLED, state.result!!.let { it.version to it.outcome })
        assertEquals(now, state.result!!.at)
        sync(running = 11)
        assertEquals(emptyList<String>(), kept())
    }

    @Test
    fun `an update Android hasn't finished after a while is reported as waiting`() = runTest {
        sync()
        now += Duration.ofMinutes(3)
        assertTrue(state.stillWaiting(running = 10, pending = true, now))
        assertTrue(state.result!!.text.contains("waiting for your answer"))
        assertEquals(11L to UpdateOutcome.PLAY_PROTECT, state.result!!.let { it.version to it.outcome })
        assertEquals(now, state.result!!.at)
    }

    @Test
    fun `an update that finished, was refused or was never tried isn't reported as waiting`() = runTest {
        assertEquals(false, state.stillWaiting(running = 10, pending = true, now))
        sync()
        val before = state.result
        assertEquals(false, state.stillWaiting(running = 10, pending = false, now))
        assertEquals(false, state.stillWaiting(running = 11, pending = true, now))
        assertEquals(before, state.result)
    }

    @Test
    fun `a build installed by cable isn't reported as an update`() {
        state.replaced(running = 11, now)
        assertNull(state.result)
    }
}

class PhoneUseTest {
    private val use = PhoneUse()
    private fun min(n: Long) = n * 60_000

    @Test
    fun `in use while the screen is on, and until it has been off for a while`() {
        assertEquals(true, use.inUse(screenOn = true, min(0)))
        use.screenOff(min(1))
        assertEquals(true, use.inUse(screenOn = false, min(10)))
        assertEquals(false, use.inUse(screenOn = false, min(11)))
    }

    @Test
    fun `turning the screen on starts the wait again`() {
        use.screenOff(min(0))
        use.screenOn()
        use.screenOff(min(20))
        assertEquals(true, use.inUse(screenOn = false, min(29)))
        assertEquals(false, use.inUse(screenOn = false, min(30)))
    }

    @Test
    fun `a screen that is on counts, whatever was heard before`() {
        use.screenOff(min(0))
        assertEquals(true, use.inUse(screenOn = true, min(60)))
        assertEquals(true, use.inUse(screenOn = false, min(61)))
    }

    @Test
    fun `not known since when it is off, the wait starts at the first look`() {
        assertEquals(true, use.inUse(screenOn = false, min(100)))
        assertEquals(false, use.inUse(screenOn = false, min(115)))
    }
}
