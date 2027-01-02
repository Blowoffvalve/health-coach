package coach.app

import android.appwidget.AppWidgetManager
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.os.Build

/** Asks to put the widget named in "widget" on an emulator's home screen: for the meal widget, the app itself has no button that does. */
class DemoWidget : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val widget = mapOf("meal" to MealWidget::class.java, "medicine" to MedicineWidget::class.java)[intent.getStringExtra("widget")]
        resultData = when {
            Build.HARDWARE !in setOf("ranchu", "goldfish") -> "only on an emulator"
            widget == null -> "no such widget"
            // Android refuses unless the app is in front.
            else -> try {
                if (AppWidgetManager.getInstance(context).requestPinAppWidget(ComponentName(context, widget), null, null)) "asked" else "this home screen can't"
            } catch (e: IllegalStateException) {
                e.toString()
            }
        }
    }
}
