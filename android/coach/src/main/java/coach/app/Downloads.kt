package coach.app

import android.content.ContentValues
import android.content.Context
import android.os.Environment
import android.provider.MediaStore
import java.io.IOException
import java.io.OutputStream
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/**
 * Puts a file in the phone's Downloads, where the Files app shows it, and answers the name it got: another one if [name] was taken.
 * Nothing is left there if [write] didn't write it all.
 */
internal suspend fun saveToDownloads(context: Context, name: String, mime: String, write: suspend (OutputStream) -> Unit): String = withContext(Dispatchers.IO) {
    val files = context.contentResolver
    val made = ContentValues().apply {
        put(MediaStore.Downloads.DISPLAY_NAME, name)
        put(MediaStore.Downloads.MIME_TYPE, mime)
        put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS)
        put(MediaStore.Downloads.IS_PENDING, 1)
    }
    val at = files.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, made) ?: throw IOException("the phone has no place for it")
    try {
        (files.openOutputStream(at) ?: throw IOException("the phone has no place for it")).use { write(it) }
        files.update(at, ContentValues().apply { put(MediaStore.Downloads.IS_PENDING, 0) }, null, null)
    } catch (e: Exception) {
        files.delete(at, null, null)
        throw e
    }
    files.query(at, arrayOf(MediaStore.Downloads.DISPLAY_NAME), null, null, null)?.use { if (it.moveToFirst()) it.getString(0) else null } ?: name
}
