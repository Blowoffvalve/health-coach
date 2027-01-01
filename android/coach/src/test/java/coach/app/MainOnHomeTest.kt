package coach.app

import java.time.OffsetDateTime
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** One filled button on Home (#275): the first thing that asks for something, or "Log a meal" without one. */
class MainOnHomeTest {
    private val at = OffsetDateTime.parse("2027-01-14T14:00:00Z")
    private fun dose(id: String, taken: Boolean = false) = Dose(id, "Metformin 500 mg", "1 tablet", at, taken, canAnswer = true)
    private fun alert(checking: CareAlert.Checking? = null, phone: String? = null) = CareAlert(1, 2, "Ruth", "No answer", emptyList(), 1, checking, phone = phone)
    private fun main(alerts: List<CareAlert> = emptyList(), doses: List<Dose> = emptyList(), refused: List<Any> = emptyList(), reminders: List<Reminder> = emptyList(),
                     after: List<HomeAsk> = listOf(HomeAsk.MEAL)) = mainOnHome(alerts, doses, emptyList(), refused, reminders, after)

    @Test
    fun `with nothing due it is logging a meal, or nothing at all`() {
        assertEquals(HomeAsk.MEAL, main())
        assertNull(main(after = emptyList()))
    }

    @Test
    fun `of two medicines it is the first that isn't taken`() =
        assertEquals(dose("b"), main(doses = listOf(dose("a", taken = true), dose("b"), dose("c")), refused = listOf(HomeAsk.WEIGHT)))

    @Test
    fun `someone else who needs the owner comes first, unless there is nothing left to do about it`() {
        val you = CareAlert.Checking(you = true, name = "", since = at.toInstant())
        assertEquals(alert(), main(alerts = listOf(alert()), doses = listOf(dose("a"))))
        assertEquals(alert(you), main(alerts = listOf(alert(you)), doses = listOf(dose("a"))))
        assertEquals(dose("a"), main(alerts = listOf(alert(you.copy(you = false, name = "Dan")), alert(phone = CareAlert.BACK)), doses = listOf(dose("a"))))
    }

    @Test
    fun `a reminder without a page has no main button`() {
        val chore = Reminder("chore", "A chore", "", at)
        val features = Reminder("choose-features", "Choose", "", at)
        assertEquals(features, main(reminders = listOf(chore, features)))
        assertEquals(HomeAsk.MEAL, main(reminders = listOf(chore)))
    }
}
