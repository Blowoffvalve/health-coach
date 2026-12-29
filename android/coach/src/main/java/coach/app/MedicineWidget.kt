package coach.app

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.os.UserManager
import android.view.View
import android.widget.RemoteViews
import java.time.LocalDate

/**
 * The first step of a reminder: the next dose on the phone's home screen, with a big "Taken", then Undo; or, with none to take, blood
 * pressure to measure.
 */
class MedicineWidget : AppWidgetProvider() {
    /** Also every half hour by Android itself, which starts the reminders again should they ever have stopped. */
    override fun onUpdate(context: Context, manager: AppWidgetManager, ids: IntArray) = DoseReminders.refresh(context)

    companion object {
        private fun here(context: Context) = ComponentName(context, MedicineWidget::class.java)

        fun isPlaced(context: Context): Boolean = AppWidgetManager.getInstance(context)?.getAppWidgetIds(here(context))?.isNotEmpty() == true

        fun canPlace(context: Context): Boolean = AppWidgetManager.getInstance(context)?.isRequestPinAppWidgetSupported == true

        /** Android asks the owner where to put it. */
        fun place(context: Context) {
            AppWidgetManager.getInstance(context)?.requestPinAppWidget(here(context), null, null)
        }

        fun update(context: Context) {
            // Before the first unlock after a restart Android has no home screen, and refuses to be asked about it.
            if (!context.getSystemService(UserManager::class.java).isUserUnlocked || !isPlaced(context)) return
            val shown = DoseReminders.onHomeScreen(context, LocalDate.now())
            val views = RemoteViews(context.packageName, R.layout.medicine_widget).apply {
                setTextViewText(R.id.medicine_widget_title, shown.title)
                setTextViewText(R.id.medicine_widget_detail, shown.detail)
                setViewVisibility(R.id.medicine_widget_detail, if (shown.detail.isEmpty()) View.GONE else View.VISIBLE)
                for ((button, taken) in listOf(R.id.medicine_widget_taken to true, R.id.medicine_widget_undo to false)) {
                    val dose = shown.dose?.takeIf { it.taken != taken }
                    setViewVisibility(button, if (dose == null) View.GONE else View.VISIBLE)
                    dose?.let { setOnClickPendingIntent(button, DoseReminders.answerIntent(context, it.id, taken)) }
                }
                shown.measure?.let { m ->
                    val skipped = m.state == MeasureReminder.State.SKIPPED
                    m.button?.let {
                        setViewVisibility(R.id.medicine_widget_taken, View.VISIBLE)
                        setOnClickPendingIntent(R.id.medicine_widget_taken, MeasureNotifications.open(context, m))
                    }
                    if (m.canSkip) {
                        setViewVisibility(R.id.medicine_widget_undo, View.VISIBLE)
                        setOnClickPendingIntent(R.id.medicine_widget_undo, MeasureNotifications.skipIntent(context, m.id, !skipped))
                    }
                }
                setTextViewText(R.id.medicine_widget_taken, shown.measure?.button ?: context.getString(R.string.taken))
                setTextViewText(R.id.medicine_widget_undo, if (shown.measure?.state == MeasureReminder.State.OPEN) "Not today" else context.getString(R.string.undo))
                setOnClickPendingIntent(R.id.medicine_widget_root, DoseReminders.openApp(context))
            }
            AppWidgetManager.getInstance(context).updateAppWidget(here(context), views)
        }
    }
}
