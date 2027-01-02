package coach.app

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.graphics.Typeface
import android.os.UserManager
import android.text.SpannableStringBuilder
import android.text.Spanned
import android.text.style.RelativeSizeSpan
import android.text.style.StyleSpan
import android.util.SizeF
import android.util.TypedValue
import android.view.View
import android.widget.RemoteViews
import java.time.LocalDate
import kotlin.math.roundToInt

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
            val buttons = WidgetButtons.of(shown)
            // Android picks the largest of these that fits where the owner put it.
            val sizes = mapOf(SizeF(0f, 0f) to views(context, shown, buttons, isLow = true),
                SizeF(0f, buttons.roomyFrom(context.resources.configuration.fontScale)) to views(context, shown, buttons, isLow = false))
            AppWidgetManager.getInstance(context).updateAppWidget(here(context), RemoteViews(sizes))
        }

        /**
         * [isLow]: less room around everything, for the words. Android changes the views that are on the home screen already, so each of these
         * sets everything that another could have set differently.
         */
        private fun views(context: Context, shown: ReminderWords.OnHomeScreen, buttons: WidgetButtons, isLow: Boolean) = RemoteViews(context.packageName, R.layout.medicine_widget).apply {
            fun px(dp: Int) = (dp * context.resources.displayMetrics.density).roundToInt()
            fun visible(text: String?) = if (text == null) View.GONE else View.VISIBLE
            val measure = shown.measure
            fun answer(taken: Boolean) = shown.dose?.let { DoseReminders.answerIntent(context, it.id, taken) }
            setTextViewText(R.id.medicine_widget_words, words(shown))
            setOnClickPendingIntent(R.id.medicine_widget_root, DoseReminders.openApp(context))

            setViewVisibility(R.id.medicine_widget_main_box, visible(buttons.main))
            setTextViewText(R.id.medicine_widget_main, buttons.main)
            setTextViewCompoundDrawablesRelative(R.id.medicine_widget_main, if (measure == null) R.drawable.ic_check else 0, 0, 0, 0)
            if (buttons.main != null) {
                val tapped = if (measure == null) answer(taken = true) else MeasureNotifications.open(context, measure)
                setOnClickPendingIntent(R.id.medicine_widget_main_box, tapped)
                setOnClickPendingIntent(R.id.medicine_widget_main, tapped)
            }
            setViewVisibility(R.id.medicine_widget_second, visible(buttons.second))
            setTextViewText(R.id.medicine_widget_second, buttons.second)
            if (buttons.second != null) setOnClickPendingIntent(R.id.medicine_widget_second, if (measure == null) answer(taken = false)
                else MeasureNotifications.skipIntent(context, measure.id, measure.state != MeasureReminder.State.SKIPPED))

            val edge = px(if (isLow) 12 else 18)
            setViewPadding(R.id.medicine_widget_root, px(18), edge, px(18), edge)
            for (button in listOf(R.id.medicine_widget_main_box, R.id.medicine_widget_second)) {
                setInt(button, "setMinimumHeight", px(if (isLow) 48 else 56))
                setViewLayoutMargin(button, RemoteViews.MARGIN_TOP, if (isLow) 6f else 11f, TypedValue.COMPLEX_UNIT_DIP)
            }
            // With large text, two buttons in a low widget would leave no room for what they are about.
            val isTight = isLow && buttons.main != null && buttons.second != null && context.resources.configuration.fontScale > 1.1f
            for (button in listOf(R.id.medicine_widget_main, R.id.medicine_widget_second))
                setTextViewTextSize(button, if (isTight) TypedValue.COMPLEX_UNIT_DIP else TypedValue.COMPLEX_UNIT_SP, if (isTight) 20f else 18f)
        }

        /** In one text, so that both lines get smaller together where there is little room. */
        private fun words(shown: ReminderWords.OnHomeScreen) = SpannableStringBuilder().apply {
            append(shown.title, StyleSpan(Typeface.BOLD), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
            if (shown.detail.isEmpty()) return@apply
            // The second line break is a low, empty line: the room between the two.
            append("\n").append("\n", RelativeSizeSpan(0.35f), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
            append(shown.detail, RelativeSizeSpan(18f / 25), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
        }
    }
}

/** What the widget's buttons say: [main] is the filled one, [second] the outline under it. */
data class WidgetButtons(val main: String?, val second: String?) {
    /** From which height, in dp, the widget has the room around things that the look asks for, with a line for the title and one under it. */
    fun roomyFrom(fontScale: Float): Float = 36 + 62 * fontScale + 67 * listOfNotNull(main, second).size

    companion object {
        fun of(shown: ReminderWords.OnHomeScreen) = WidgetButtons(
            main = if (shown.measure != null) shown.measure.button else "Taken".takeIf { shown.dose?.taken == false },
            second = if (shown.measure != null) shown.measure.skipButton else "Undo".takeIf { shown.dose?.taken == true },
        )
    }
}
