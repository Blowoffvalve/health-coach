package coach.app

import java.io.File
import java.nio.file.Files
import java.time.LocalDate
import java.time.ZoneId
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.test.runTest
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** What the server said stays on the phone until it says something else, or the phone is no longer this owner's. */
class SavedAnswersTest {
    private val dir = File(Files.createTempDirectory("answers").toFile(), "answers")
    private val saved = SavedAnswers(dir)
    private val all = listOf(Answer.REMINDERS, Answer.TODAY, Answer.RISES)

    private fun toDos(vararg ids: String) = JSONObject("""{"reminders": [${ids.joinToString { """{"id": "$it"}""" }}]}""")
    private fun ids(from: SavedAnswers = saved) = from.read(Answer.REMINDERS) { it.list("reminders") { o -> o.getString("id") } }
    private fun done(id: String) = saved.change(Answer.REMINDERS) { o -> o.each("reminders") { it.takeIf { it.getString("id") != id } } }

    /** Answers as [answer] does, but not before all of [all] are asked for: calls made one after another would wait forever. */
    private fun together(answer: (Answer) -> JSONObject): suspend (Answer) -> JSONObject {
        val asked = mutableSetOf<Answer>()
        val everyone = CompletableDeferred<Unit>()
        return {
            asked += it
            if (asked.size == all.size) everyone.complete(Unit)
            everyone.await()
            answer(it)
        }
    }

    @Test
    fun `it is there after a restart, and a refresh that fails leaves it`() = runTest {
        assertNull(ids())
        saved.refresh(all, SavedAnswers.pairing) { toDos("a") }
        assertEquals(listOf("a"), ids(SavedAnswers(dir)))
        saved.refresh(all, SavedAnswers.pairing) { throw ServerError(500, "down") }
        assertThrows(OutOfReachException::class.java) { kotlinx.coroutines.runBlocking { saved.refresh(all, SavedAnswers.pairing) { throw OutOfReachException() } } }
        assertEquals(listOf("a"), ids())
    }

    @Test
    fun `one that fails doesn't stop the others, and keeps the answer there was`() = runTest {
        for (failure in listOf(ServerError(500, "down"), OutOfReachException())) {
            saved.keep(Answer.REMINDERS, toDos("a"))
            saved.keep(Answer.RISES, toDos("old"))
            val ended = runCatching { saved.refresh(all, SavedAnswers.pairing, together { if (it == Answer.REMINDERS) throw failure else toDos("b") }) }
            assertEquals(failure is OutOfReachException, ended.isFailure)
            assertEquals(listOf("a"), ids())
            assertEquals("b", saved.read(Answer.RISES) { it.list("reminders") { o -> o.getString("id") }.single() })
        }
    }

    @Test
    fun `a refused token unpairs once, whichever calls it refuses`() = runTest {
        for (refused in listOf(all, listOf(Answer.RISES), emptyList())) {
            var unpaired = 0
            attempt({ unpaired++ }) {
                atOnce(listOf(
                    { saved.refresh(all, SavedAnswers.pairing, together { if (it in refused) throw NotPairedException() else throw OutOfReachException() }) },
                    // As the walk times, which Home asks for beside them.
                    { throw NotPairedException() },
                ))
            }
            assertEquals(1, unpaired)
        }
    }

    @Test
    fun `without a connection it ends with that, once, and leaves what there was`() = runTest {
        saved.keep(Answer.REMINDERS, toDos("a"))
        var unpaired = 0
        val ended = attempt({ unpaired++ }) { saved.refresh(all, SavedAnswers.pairing, together { throw OutOfReachException() }) }
        assertTrue(ended.exceptionOrNull() is OutOfReachException)
        assertEquals(0, unpaired)
        assertEquals(listOf("a"), ids())
    }

    @Test
    fun `what was answered here doesn't come back, also not from a refresh that was under way`() = runTest {
        saved.keep(Answer.REMINDERS, toDos("a", "b"))
        done("a")
        assertEquals(listOf("b"), ids())
        val answers = ArrayDeque(listOf(toDos("b", "c"), toDos("c")))
        saved.refresh(listOf(Answer.REMINDERS), SavedAnswers.pairing) { answers.removeFirst().also { if (answers.size == 1) done("b") } }
        assertEquals(listOf("c"), ids())
    }

    @Test
    fun `nothing is left once they are deleted, nor written for the pairing before`() = runTest {
        saved.keep(Answer.TODAY, JSONObject())
        val since = SavedAnswers.pairing
        saved.refresh(listOf(Answer.REMINDERS), since) { saved.clear(); toDos("a") }
        saved.refresh(listOf(Answer.REMINDERS), since) { toDos("a") }
        assertEquals(emptyList<String>(), dir.list().orEmpty().toList())
    }

    @Test
    fun `one this version can't read is ignored`() {
        dir.mkdirs()
        for (text in listOf("", "not JSON", "[]", """{"reminders": 3}""", """{"other": []}""")) {
            File(dir, Answer.REMINDERS.file).writeText(text)
            assertNull(text, ids())
            done("a")
        }
        assertNull(SavedAnswers(dir).read(Answer.MEALS, SavedMeals::parse))
    }

    @Test
    fun `the meals of today and yesterday become one answer, asked for in the phone's zone`() = runTest {
        val zone = ZoneId.of("America/Chicago")
        val today = LocalDate.now(zone)
        StubServer { request ->
            val date = request.substringAfter("&date=")
            """{"date": "$date", "zone": "America/Chicago", "later_target": 1700, "budget": {"eaten": 300, "target": 2000, "remaining": 1700, "basis": "fitbit", "burn": 2500},
                "meals": [{"id": "m$date", "time": "${date}T08:00:00-06:00", "caption": null, "items": [{"name": "oats", "kcal": 300}], "total_kcal": 300}]}"""
        }.use { server ->
            val meals = SavedMeals.parse(CoachApi(server.url, "t").answer(Answer.MEALS, zone))
            assertEquals(listOf("m$today", "m${today.minusDays(1)}"), meals.meals.map { it.id })
            assertEquals(setOf(today, today.minusDays(1)), meals.budgets.keys)
            assertEquals(1700, meals.laterTarget)
        }
    }

    @Test
    fun `alerts are asked for with the kinds this app knows`() = runTest {
        StubServer { """{"alerts": []}""" }.use { server ->
            CoachApi(server.url, "t").alerts()
            assertEquals("GET /alerts?shows=phone_offline,phone_back", server.asked.single().first)
        }
    }

    @Test
    fun `Home asks only for what its features show`() {
        assertEquals(listOf(Answer.ALERTS, Answer.REMINDERS, Answer.TODAY, Answer.ACTIVITY, Answer.CHARTS, Answer.WEIGHTS), SavedAnswers.ofHome(Modules(emptySet())))
        assertEquals(Answer.entries.toSet() - Answer.CONSENT, SavedAnswers.ofHome(Modules.ALL).toSet())
    }
}
