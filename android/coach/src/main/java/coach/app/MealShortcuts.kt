package coach.app

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.Context
import android.content.Intent
import android.service.quicksettings.Tile
import android.service.quicksettings.TileService
import android.util.SizeF
import android.widget.RemoteViews

/**
 * Two ways to log a plate in two taps without opening the app first: a home-screen widget and a Quick Settings
 * tile. Both open [MainActivity] with [ACTION_LOG_MEAL], which goes straight to the camera.
 */
object MealShortcuts {
    const val ACTION_LOG_MEAL = "coach.app.action.LOG_MEAL"

    fun intent(context: Context): PendingIntent {
        val open = Intent(context, MainActivity::class.java)
            .setAction(ACTION_LOG_MEAL)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
        return PendingIntent.getActivity(context, 1, open, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
    }
}

/** Home-screen widget: one button that opens the camera for a meal photo. */
class MealWidget : AppWidgetProvider() {
    override fun onUpdate(context: Context, manager: AppWidgetManager, ids: IntArray) {
        fun views(layout: Int) = RemoteViews(context.packageName, layout).apply { setOnClickPendingIntent(R.id.meal_widget_root, MealShortcuts.intent(context)) }
        // Android picks the largest that fits: from 180 wide, the words are beside the icon.
        manager.updateAppWidget(ids, RemoteViews(mapOf(SizeF(0f, 0f) to views(R.layout.meal_widget_small), SizeF(180f, 0f) to views(R.layout.meal_widget))))
    }
}

/** Quick Settings tile: opens the camera for a meal photo, from the notification shade or the lock screen. */
class MealTileService : TileService() {
    override fun onStartListening() {
        qsTile?.apply {
            state = Tile.STATE_INACTIVE
            updateTile()
        }
    }

    override fun onClick() {
        // On the lock screen, unlock first: the camera hands the photo to the app, which needs the phone unlocked.
        if (isLocked) unlockAndRun { openCapture() } else openCapture()
    }

    private fun openCapture() = startActivityAndCollapse(MealShortcuts.intent(this))
}
