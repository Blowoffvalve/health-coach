package coach.app

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.relocation.BringIntoViewRequester
import androidx.compose.foundation.relocation.bringIntoViewRequester
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Modifier

/** Leaving one of the app's own settings pages: with something changed on it, the owner is asked first whether to save that (#279). */
class Leaving {
    /** Whether the question shows, in place of the page. */
    var isAsking by mutableStateOf(false)
        private set

    /** "Save" was tapped there. From then on the page says what is wrong also where it otherwise only greys out its own "Save". */
    var hasTried by mutableStateOf(false)
        private set

    /** What is wrong still has to be brought on screen: it may be further down the page. */
    var isToShow by mutableStateOf(false)
        private set

    fun back(isChanged: Boolean, leave: () -> Unit) {
        if (isChanged) isAsking = true else leave()
    }

    fun stay() {
        isAsking = false
    }

    /** "Save" on the question: back to the page, which leaves once it is saved, or says why it can't be. */
    fun save(canSave: Boolean, save: () -> Unit) {
        isAsking = false
        hasTried = true
        isToShow = true
        if (canSave) save()
    }

    fun shown() {
        isToShow = false
    }
}

/**
 * The approved wireframe `st-leave`, and Android's back on a page with changes. True while it asks: then the page shows nothing itself.
 * [isBusy]: the page is saving already.
 */
@Composable
fun asksToSave(leaving: Leaving, isChanged: Boolean, canSave: Boolean, isBusy: Boolean, onSave: () -> Unit, onLeave: () -> Unit): Boolean {
    BackHandler(enabled = leaving.isAsking || isChanged) { if (leaving.isAsking) leaving.stay() else leaving.back(isChanged, onLeave) }
    if (!leaving.isAsking) return false
    PageTitle("Save your changes?")
    Text("You changed something on this page.")
    Button(enabled = !isBusy, onClick = { leaving.save(canSave, onSave) }) { Text("Save") }
    OutlinedButton(onClick = onLeave) { Text("Don't save") }
    return true
}

/** What is wrong on the page, or why saving failed; null for nothing. */
@Composable
fun WhatIsWrong(leaving: Leaving, text: String?) {
    if (text == null) return
    val spot = remember { BringIntoViewRequester() }
    Box(Modifier.bringIntoViewRequester(spot)) { Problem(text) }
    if (leaving.isToShow) LaunchedEffect(Unit) {
        // The page is only just back: it has its places from the next frame on.
        withFrameNanos {}
        spot.bringIntoView()
        leaving.shown()
    }
}
