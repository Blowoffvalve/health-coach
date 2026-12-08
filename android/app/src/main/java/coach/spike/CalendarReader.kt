package coach.spike

import android.content.Context
import android.provider.CalendarContract.Calendars

data class CalendarInfo(val name: String, val account: String, val accountType: String, val visible: Boolean)

/** Lists the calendars this app can see through Android's calendar provider. Work-profile calendars won't appear. */
fun readCalendars(context: Context): List<CalendarInfo> {
    val projection = arrayOf(Calendars.CALENDAR_DISPLAY_NAME, Calendars.ACCOUNT_NAME, Calendars.ACCOUNT_TYPE, Calendars.VISIBLE)
    val out = mutableListOf<CalendarInfo>()
    context.contentResolver.query(Calendars.CONTENT_URI, projection, null, null, null)?.use { c ->
        while (c.moveToNext()) {
            out += CalendarInfo(c.getString(0) ?: "", c.getString(1) ?: "", c.getString(2) ?: "", c.getInt(3) == 1)
        }
    }
    return out.sortedWith(compareBy({ it.account }, { it.name }))
}
