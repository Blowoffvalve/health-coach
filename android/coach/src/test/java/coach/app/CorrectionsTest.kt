package coach.app

import java.io.File
import java.io.IOException
import java.nio.file.Files
import java.time.Instant
import java.time.OffsetDateTime
import java.time.ZoneId
import kotlinx.coroutines.test.runTest
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** What the owner changes about a meal is kept on the phone until the server has it; the change made last wins (#181). */
class CorrectionsTest {
    private val dir = Files.createTempDirectory("corrections").toFile()
    private val chicago = ZoneId.of("America/Chicago")
    private val lunch = OffsetDateTime.parse("2026-12-08T13:15:00-06:00")
    private val now = Instant.parse("2026-12-08T20:00:00Z")
    private val egusi = MealItem("egusi", 520)
    private val semo = MealItem("semo", 260)
    private val meal = Meal("m", lunch, null, listOf(egusi, semo), 780)

    /** A new queue each time, as after closing the app. */
    private val queue get() = MealQueue(dir)

    /** Stands in for the server: [did] is what it was asked, and [answer] fails as told. */
    private inner class Server(var answer: (String) -> Unit = {}) : CorrectionSender {
        val did = mutableListOf<String>()
        var estimate = 400

        private fun take(what: String) {
            did += what
            answer(what)
        }

        suspend fun log(meal: PendingMeal, jpeg: ByteArray?): LoggedMeal {
            take("log ${meal.id} ${meal.kcal}")
            return logged(meal.asMeal())
        }

        override suspend fun edit(correction: Correction, edit: MealEdit): LoggedMeal {
            take("edit ${correction.id} ${edit.totalKcal ?: edit.items?.sumOf { it.kcal }}")
            return logged(edit.applyTo(correction.meal))
        }

        override suspend fun estimate(correction: Correction, asked: NewEstimate): LoggedMeal {
            take("estimate ${correction.id} ${asked.notes}")
            return logged(correction.meal.copy(items = listOf(MealItem("efo riro", estimate)), totalKcal = estimate, notes = asked.notes))
        }

        override suspend fun delete(correction: Correction, at: Instant) = take("delete ${correction.id}")

        private fun logged(meal: Meal) = LoggedMeal(meal, Budget(meal.totalKcal, null, null))
    }

    /** To compare what two JSON texts say. */
    private fun plain(o: Any?): Any? = when (o) {
        is JSONObject -> o.keys().asSequence().associateWith { plain(o.get(it)) }
        is JSONArray -> (0 until o.length()).map { plain(o.get(it)) }
        else -> o
    }

    private suspend fun MealQueue.send(server: Server) = send(server::log, server)

    private fun refusing(status: Int, isCoachs: Boolean = true) = Server { throw ServerError(status, "no", isCoachs) }

    private fun shown(): Meal? = listOf(meal).corrected(queue.corrections()).singleOrNull()

    @Test
    fun `a change shows at once, survives closing the app, and is sent once there is a connection`() = runTest {
        queue.edit(meal, MealEdit(totalKcal = 600), now, chicago)
        assertEquals(600, shown()?.totalKcal)
        val offline = Server { throw OutOfReachException() }
        assertEquals("there's no connection", queue.send(offline).problem)
        assertEquals(600, shown()?.totalKcal)
        assertEquals(emptyList<RefusedChange>(), queue.refused())
        val server = Server()
        assertNull(queue.send(server).problem)
        queue.send(server)
        assertEquals(listOf("edit m 600"), server.did)
        assertEquals(emptyList<File>(), dir.listFiles().orEmpty().toList())
    }

    @Test
    fun `changes to one meal go as one, and each keeps what the other left`() {
        queue.edit(meal, MealEdit(items = listOf(egusi), notEaten = listOf(semo)), now, chicago)
        queue.edit(shown()!!, MealEdit(time = lunch.minusHours(1)), now.plusSeconds(60), chicago)
        queue.edit(shown()!!, MealEdit(totalKcal = 500), now.plusSeconds(120), chicago)
        assertEquals(Meal("m", lunch.minusHours(1), null, listOf(egusi), 500, notEaten = listOf(semo)), shown())
        val waiting = queue.corrections().single()
        assertEquals(listOf(now.plusSeconds(120), now.plusSeconds(60)), listOf(waiting.edited, waiting.timeSet))
        assertEquals("what it goes back to", meal, waiting.meal)
        // New items recount the total, also one typed before. A dish typed in again was eaten after all.
        queue.edit(shown()!!, MealEdit(items = listOf(egusi, MealItem("Semo, half", 130))), now.plusSeconds(180), chicago)
        assertEquals(650 to emptyList<MealItem>(), shown()!!.let { it.totalKcal to it.notEaten })
    }

    @Test
    fun `a change made with the phone's clock put back still counts as the last`() {
        queue.edit(meal, MealEdit(totalKcal = 600), now, chicago)
        queue.edit(meal, MealEdit(totalKcal = 700), now.minusSeconds(3600), chicago)
        assertEquals(now, queue.corrections().single().edited)
    }

    @Test
    fun `a new estimate keeps the old calories until it comes, and calories changed by hand drop it`() = runTest {
        queue.estimateAgain(meal, "it's efo riro", now)
        assertEquals(meal, shown())
        queue.edit(meal, MealEdit(time = lunch.minusHours(1)), now.plusSeconds(1), chicago)
        assertEquals("another time doesn't", listOf("it's efo riro"), queue.correction("m")?.newEstimate?.notes)
        assertEquals("and the server mustn't take it for an older change", now.plusSeconds(1), queue.correction("m")?.newEstimate?.made)
        queue.edit(shown()!!, MealEdit(totalKcal = 600), now.plusSeconds(2), chicago)
        val server = Server()
        queue.send(server)
        assertEquals(listOf("edit m 600"), server.did)
    }

    @Test
    fun `a note after changes by hand is estimated after they are sent`() = runTest {
        queue.edit(meal, MealEdit(items = listOf(egusi)), now, chicago)
        queue.estimateAgain(shown()!!, " it's efo riro ", now.plusSeconds(1))
        queue.estimateAgain(shown()!!, "with beef", now.plusSeconds(2))
        val server = Server()
        assertEquals(400, queue.send(server).logged.last().meal.totalKcal)
        assertEquals(listOf("edit m 520", "estimate m [it's efo riro, with beef]"), server.did)
    }

    @Test
    fun `the same request goes again after a lost answer, and the same note is one request`() = runTest {
        val first = queue.estimateAgain(meal, "it's efo riro", now)
        queue.send(Server { throw IOException("connection lost") })
        assertEquals(first, queue.correction("m")?.newEstimate?.id)
        assertEquals(first, queue.estimateAgain(meal, "it's efo riro", now.plusSeconds(60)))
    }

    @Test
    fun `calories changed while the new estimate is on its way still win`() = runTest {
        queue.estimateAgain(meal, "it's efo riro", now)
        val server = Server { if (it.startsWith("estimate")) queue.edit(meal, MealEdit(totalKcal = 600), now.plusSeconds(1), chicago) }
        assertEquals(600, queue.send(server).logged.last().meal.totalKcal)
        assertEquals(listOf("estimate m [it's efo riro]", "edit m 600"), server.did)
        assertEquals(emptyList<Correction>(), queue.corrections())
    }

    @Test
    fun `a meal logged and corrected before anyone tried to send it arrives once, as corrected`() = runTest {
        val logged = queue.add(null, "Egusi and semo", lunch, chicago, sameAs = "earlier", kcal = 780, items = listOf(egusi, semo))
        queue.edit(logged.asMeal(), MealEdit(items = listOf(egusi), time = lunch.minusHours(1)), now, chicago)
        assertEquals(emptyList<Correction>(), queue.corrections())
        val waiting = queue.pending().single()
        assertEquals(logged.copy(sameAs = null, kcal = 520, items = listOf(egusi), time = lunch.minusHours(1)), waiting.copy(notEaten = null))
        val server = Server()
        queue.send(server)
        assertEquals(listOf("log ${logged.id} 520"), server.did)
        // Only another time: it is still the same as the earlier one.
        val again = queue.add(null, "Oats", lunch, chicago, sameAs = "earlier", kcal = 320)
        queue.edit(again.asMeal(), MealEdit(time = lunch.minusHours(1)), now, chicago)
        assertEquals("earlier", queue.find(again.id)?.sameAs)
    }

    @Test
    fun `once sending a meal was tried, a change or deletion is sent too, after the meal`() = runTest {
        val changed = queue.add(null, "rice", lunch, chicago, kcal = 400)
        val gone = queue.add(null, "stew", lunch.plusHours(1), chicago, kcal = 300)
        // Both get there, but the answers are lost.
        for (i in 1..2) queue.send(Server { throw ServerError(502, "no answer", isCoachs = false) })
        queue.edit(changed.asMeal(), MealEdit(totalKcal = 500), now, chicago)
        queue.delete(gone.asMeal(), now.plusSeconds(1))
        assertEquals(listOf(changed.id), queue.pending().map { it.id })
        val server = Server()
        queue.send(server)
        assertEquals(listOf("log ${changed.id} 500", "edit ${changed.id} 500", "delete ${gone.id}"), server.did)
    }

    @Test
    fun `a meal deleted before anyone tried to send it is simply gone, with the note about it`() = runTest {
        val logged = queue.add(byteArrayOf(1), "rice", lunch, chicago, kcal = 400)
        queue.estimateAgain(logged.asMeal(), "it's ofada", now)
        queue.delete(logged.asMeal(), now)
        assertEquals(emptyList<File>(), dir.listFiles().orEmpty().toList())
    }

    @Test
    fun `a note about a meal that waits goes after it, unless its calories are changed by hand`() = runTest {
        val logged = queue.add(null, "rice", lunch, chicago, kcal = 400)
        queue.estimateAgain(logged.asMeal(), "it's ofada", now)
        val stuck = Server { if (it.startsWith("log")) throw ServerError(503, "busy") }
        queue.send(stuck)
        assertEquals("not before the meal", listOf("log ${logged.id} 400"), stuck.did)
        queue.edit(logged.asMeal(), MealEdit(totalKcal = 500), now.plusSeconds(1), chicago)
        val server = Server()
        queue.send(server)
        assertEquals(listOf("log ${logged.id} 500", "edit ${logged.id} 500"), server.did)
    }

    @Test
    fun `a change the server refuses is told once, and the meal is as it was`() = runTest {
        queue.edit(meal, MealEdit(totalKcal = 600), now, chicago)
        assertNull(queue.send(refusing(409)).problem)
        assertEquals(meal, shown())
        val refused = queue.refused().single()
        assertEquals("Your change to the meal at 1:15 pm wasn't saved", refused.title(chicago))
        assertEquals("The meal is as it was before.", refused.body)
        // What opens from the notification is how the server has it now.
        queue.isNow(meal.copy(totalKcal = 700))
        queue.notified("m")
        assertEquals(emptyList<RefusedChange>(), queue.refused())
        assertEquals(700, queue.refusedChange("m")?.meal?.totalKcal)
        queue.edit(meal, MealEdit(totalKcal = 650), now, chicago)
        assertNull(queue.refusedChange("m"))
    }

    @Test
    fun `a change to a meal deleted meanwhile is told, a deletion isn't`() = runTest {
        queue.edit(meal, MealEdit(totalKcal = 600), now, chicago)
        queue.estimateAgain(meal, "it's efo riro", now)
        val server = refusing(404)
        queue.send(server)
        assertEquals("nothing left to estimate", listOf("edit m 600"), server.did)
        assertEquals("That meal was already deleted.", queue.refused().single().body)
        queue.told("m")
        queue.delete(meal, now)
        assertNull(shown())
        queue.send(refusing(404))
        assertEquals(emptyList<File>(), dir.listFiles().orEmpty().toList())
        // Changed on another phone after that: then it is still there.
        queue.delete(meal, now)
        queue.send(refusing(409))
        assertEquals("The meal is as it was before.", queue.refused().single().body)
    }

    @Test
    fun `a refused change doesn't take what the owner changed since with it`() = runTest {
        queue.edit(meal, MealEdit(totalKcal = 600), now, chicago)
        val server = Server { if (it == "edit m 600") { queue.edit(meal, MealEdit(totalKcal = 650), now.plusSeconds(1), chicago); throw ServerError(400, "no") } }
        queue.send(server)
        assertEquals(listOf("edit m 600", "edit m 650"), server.did)
        assertEquals(emptyList<RefusedChange>(), queue.refused())
    }

    @Test
    fun `one that has to wait doesn't hold up another meal's`() = runTest {
        queue.edit(meal, MealEdit(totalKcal = 600), now, chicago)
        queue.edit(meal.copy(id = "n"), MealEdit(totalKcal = 300), now.plusSeconds(1), chicago)
        val server = Server { if ("m" in it) throw ServerError(429, "busy") }
        assertEquals("busy", queue.send(server).problem)
        assertEquals(listOf("m"), queue.corrections().map { it.id })
    }

    @Test
    fun `an estimate the model keeps failing at is given up, but never for want of a connection`() = runTest {
        queue.estimateAgain(meal, "it's efo riro", now)
        // Whatever stands in front of the server answers 502 while it is down.
        repeat(20) { queue.send(refusing(502, isCoachs = false)) }
        repeat(9) { queue.send(refusing(502)) }
        assertEquals(1, queue.corrections().size)
        queue.send(refusing(502))
        assertEquals(emptyList<Correction>(), queue.corrections())
        assertEquals(listOf("m"), queue.refused().map { it.id })
    }

    @Test
    fun `another owner's corrections are neither shown nor sent, and go once it is known whose phone it is`() = runTest {
        MealQueue(dir, "1").edit(meal, MealEdit(totalKcal = 600), now, chicago)
        assertEquals(emptyList<Correction>(), MealQueue(dir, "2").corrections())
        queue.dropUnnamed()
        assertEquals(1, MealQueue(dir, "1").corrections().size)
        MealQueue(dir, "2").dropOthers()
        assertEquals(0, MealQueue(dir, "1").corrections().size)
        queue.edit(meal, MealEdit(totalKcal = 600), now, chicago)
        queue.dropUnnamed()
        assertEquals(0, queue.corrections().size)
    }

    @Test
    fun `turning off coach drops them all`() = runTest {
        queue.edit(meal, MealEdit(totalKcal = 600), now, chicago)
        queue.edit(meal.copy(id = "n"), MealEdit(totalKcal = 600), now, chicago)
        queue.send(Server { if ("n" in it) throw ServerError(409, "no") else throw ServerError(503, "busy") })
        queue.clear()
        assertEquals(0, dir.listFiles().orEmpty().size)
    }

    @Test
    fun `corrections reach the server as its own test takes them`() = runTest {
        val cases = JSONArray(File("../../server/tests/fixtures/corrections.json").readText())
        val evening = OffsetDateTime.parse("2026-12-07T20:00-06:00")
        val noon = Instant.parse("2026-12-08T19:00:00Z")
        val made = listOf(
            Correction(meal).edited(MealEdit(items = listOf(MealItem("egusi", 500)), notEaten = listOf(MealItem("yam", 300))), noon, chicago),
            Correction(meal).edited(MealEdit(time = evening), noon, chicago).edited(MealEdit(totalKcal = 640), Instant.parse("2026-12-10T19:00:00Z"), chicago),
            Correction(meal).estimateAgain("it's efo riro", noon).estimateAgain("with beef", noon),
        )
        assertEquals(made.size, cases.length())
        StubServer { """{"meal": {"id": "m", "time": "$lunch", "caption": null, "items": [], "total_kcal": 1}, "budget": {"eaten": 0, "target": null, "remaining": null}}""" }.use { server ->
            val api = CoachApi(server.url, "t")
            made.forEachIndexed { i, c ->
                val case = cases.getJSONObject(i)
                if (c.edit != null) api.editMeal("m", c.edit!!, c.edited!!, c.timeSet, ZoneId.of(c.zone ?: chicago.id))
                else api.reEstimate("m", c.newEstimate!!.copy(id = "ask"), null, chicago)
                val (request, body) = server.asked.last()
                assertEquals(case.getString("request"), request)
                assertEquals(case.getString("what"), plain(case.getJSONObject("sent")), plain(JSONObject(body)))
            }
            api.deleteMeal("m", noon, chicago)
            assertEquals("DELETE /meals/m?zone=America%2FChicago&changed_at=2026-12-08T19:00:00Z", server.asked.last().first)
        }
    }
}
