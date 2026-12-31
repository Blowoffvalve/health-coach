package coach.app

import java.io.File
import java.time.Instant
import java.time.LocalDate
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The server's tests check that it answers this same fixture, so the app and server can't drift apart. */
class ConsentTest {
    private val fixture = File("../../server/tests/fixtures/consent.json").readText()
    private val fresh = Consent.parse(JSONObject(fixture))

    /** The same consent with these answers. */
    private fun Consent.with(vararg answers: Pair<String, Boolean?>) = copy(
        agreed = true,
        questions = questions.map { q -> q.copy(answer = answers.toMap()[q.about]) },
    )

    @Test
    fun `a new owner is taken through four screens, the first two required`() {
        assertFalse(fresh.agreed)
        assertEquals("1-2026-12-08T15:00:00.000Z", fresh.circle)
        assertEquals(
            listOf("cloud_and_circle" to true, "cloud_and_circle" to true, "ai_photos" to false, "ai_speech" to false),
            fresh.steps.map { (q, _) -> q.about to q.required },
        )
        assertEquals(listOf(false, true, false, false), fresh.steps.map { it.second.listsPeople })
        assertNull(fresh.steps[0].second.ifNo)
        assertTrue(fresh.steps[2].second.ifNo!!.contains("fixed wording"))
        assertEquals(listOf(Caregiver("Amara", true)), fresh.people)
        assertTrue(fresh.notice.any { it.points.isNotEmpty() })
        assertNull(fresh.newUse)  // everything is asked at setup, not one by one
    }

    @Test
    fun `a use added later is asked about once, and is off until answered yes`() {
        val before = fresh.with("cloud_and_circle" to true, "ai_photos" to true, "ai_speech" to null)
        assertEquals("ai_speech", before.newUse?.about)
        assertFalse(before.allows("ai_speech"))
        val said = fresh.with("cloud_and_circle" to true, "ai_photos" to true, "ai_speech" to false)
        assertNull(said.newUse)
        assertTrue(said.allows(Consent.AI_PHOTOS))
        assertFalse(said.allows("ai_speech"))
    }

    @Test
    fun `coach is on unless the server says when the data goes`() {
        assertNull(fresh.deletedOn)
        assertNull(fresh.daysOff)
        assertFalse(fresh.recount)
        val off = Consent.parse(JSONObject(fixture).put("turned_off", JSONObject().put("deleted_on", "2027-01-07")))
        assertEquals(LocalDate.of(2027, 1, 7), off.deletedOn)
        val on = Consent.parse(JSONObject(fixture).put("recount", true)
            .put("days_off", JSONObject().put("from", "2026-12-08T15:00:00+00:00").put("minutes", 7200)))
        assertEquals(DaysOff(Instant.parse("2026-12-08T15:00:00Z"), 7200), on.daysOff)
        assertTrue(on.recount)
    }

    @Test
    fun `the time off is said in the largest unit that fits`() {
        val said = { minutes: Long -> DaysOff(Instant.EPOCH, minutes).said }
        assertEquals(listOf("less than a minute", "1 minute", "59 minutes", "1 hour", "47 hours", "2 days", "29 days"),
            listOf(0L, 1L, 59L, 60L, 47 * 60L + 59, 48 * 60L, 29 * 24 * 60L + 5).map(said))
    }

    @Test
    fun `answers carry the version of the text that was on screen`() {
        val photos = fresh.questions[1]
        val sent = Consent.answersJson(mapOf(photos to false), "Amara", fresh.people)
        assertEquals("""[{"name":"Amara","can_change":true}]""".let(::JSONArray).toString(), sent.getJSONArray("people").toString())
        assertEquals("Amara", sent.getString("present"))
        val answer = sent.getJSONArray("answers").getJSONObject(0)
        assertEquals(listOf("ai_photos", photos.version, false), listOf(answer.get("about"), answer.get("version"), answer.get("agreed")))
    }

    @Test
    fun `who can see it reads as a sentence`() {
        fun seen(vararg names: String) = fresh.copy(people = names.map { Caregiver(it, false) }).whoSees()
        assertEquals("Nobody else can see it yet", seen())
        assertEquals("Amara can see it", seen("Amara"))
        assertEquals("Amara, Daniel and Tunde can see it", seen("Amara", "Daniel", "Tunde"))
    }
}
