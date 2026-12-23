package coach.app

import android.content.Context
import android.graphics.Bitmap
import android.graphics.ImageDecoder
import android.net.Uri
import androidx.core.content.FileProvider
import java.io.ByteArrayOutputStream
import java.io.File
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/** Plate photos: where the camera writes them, and shrinking them before upload. */
object Photos {
    /** Long edge sent to the server: enough for the model to tell egusi from efo riro, small enough to send fast. */
    private const val MAX_EDGE = 1280

    /** A fresh file for the camera app to write into, shared through the FileProvider declared in the manifest. */
    fun newCaptureUri(context: Context): Uri {
        val dir = File(context.cacheDir, "meals").apply { mkdirs() }
        // Only one capture at a time; older ones are never needed again.
        dir.listFiles()?.forEach { it.delete() }
        val file = File(dir, "plate-${System.currentTimeMillis()}.jpg")
        return FileProvider.getUriForFile(context, "${context.packageName}.photos", file)
    }

    /** The photo at most [maxEdge] px on its long edge, upright (the decoder applies EXIF rotation). */
    suspend fun decode(context: Context, uri: Uri, maxEdge: Int): Bitmap = withContext(Dispatchers.IO) {
        ImageDecoder.decodeBitmap(ImageDecoder.createSource(context.contentResolver, uri)) { decoder, info, _ ->
            val w = info.size.width
            val h = info.size.height
            val scale = minOf(1.0, maxEdge.toDouble() / maxOf(w, h))
            decoder.setTargetSize(maxOf(1, (w * scale).toInt()), maxOf(1, (h * scale).toInt()))
            decoder.allocator = ImageDecoder.ALLOCATOR_SOFTWARE
        }
    }

    /** The photo as a JPEG at most [MAX_EDGE] px on its long edge, for the server's model. */
    suspend fun jpegForUpload(context: Context, uri: Uri): ByteArray {
        val bitmap = decode(context, uri, MAX_EDGE)
        return withContext(Dispatchers.IO) { ByteArrayOutputStream().use { out ->
            bitmap.compress(Bitmap.CompressFormat.JPEG, 82, out)
            bitmap.recycle()
            out.toByteArray()
        } }
    }
}

/**
 * Small copies of meal photos, kept on the phone by meal id, so "same again" can show the plates. The server keeps
 * no photos, only estimates. A thumbnail older than [KEPT_DAYS] (the server offers meals from the last 30) is deleted.
 */
object MealThumbs {
    private const val EDGE = 240
    private const val KEPT_DAYS = 35L

    private fun dir(context: Context) = File(context.filesDir, "meal-thumbs").apply { mkdirs() }

    private fun file(context: Context, id: String) = File(dir(context), "$id.jpg")

    /** Keeps a thumbnail of the photo at [uri] for meal [id]. */
    suspend fun save(context: Context, id: String, uri: Uri) {
        val bitmap = Photos.decode(context, uri, EDGE)
        withContext(Dispatchers.IO) {
            file(context, id).outputStream().use { bitmap.compress(Bitmap.CompressFormat.JPEG, 80, it) }
            bitmap.recycle()
            val cutoff = System.currentTimeMillis() - KEPT_DAYS * 24 * 3600 * 1000
            dir(context).listFiles()?.filter { it.lastModified() < cutoff }?.forEach { it.delete() }
        }
    }

    /** Meal [to] is [from] again: it shows the same plate. */
    fun copy(context: Context, from: String, to: String) {
        file(context, from).takeIf { it.exists() }?.copyTo(file(context, to), overwrite = true)
    }

    /** Meal [id]'s thumbnail, null if it has none (logged in words, or before thumbnails were kept). */
    suspend fun load(context: Context, id: String): Bitmap? = withContext(Dispatchers.IO) {
        file(context, id).takeIf { it.exists() }?.let { android.graphics.BitmapFactory.decodeFile(it.path) }
    }
}

/**
 * The plate photos as sent, kept on the phone by meal id for [KEPT_DAYS]: as long as a meal can be corrected (today's
 * and yesterday's), so the coach can look at the plate again with the user's correction. Not backed up off the phone.
 */
object MealPhotos {
    private const val KEPT_DAYS = 3L

    private fun dir(context: Context) = File(context.noBackupFilesDir, "meal-photos").apply { mkdirs() }

    private fun file(context: Context, id: String) = File(dir(context), "$id.jpg")

    /** Keeps [jpeg] as meal [id]'s photo, and deletes the ones too old to be needed. */
    suspend fun save(context: Context, id: String, jpeg: ByteArray) = withContext(Dispatchers.IO) {
        file(context, id).writeBytes(jpeg)
        val cutoff = System.currentTimeMillis() - KEPT_DAYS * 24 * 3600 * 1000
        dir(context).listFiles()?.filter { it.lastModified() < cutoff }?.forEach { it.delete() }
    }

    /** Meal [to] is [from] again: it is the same plate. */
    fun copy(context: Context, from: String, to: String) {
        file(context, from).takeIf { it.exists() }?.copyTo(file(context, to), overwrite = true)
    }

    /** Meal [id]'s photo, null if it has none (logged in words, or too long ago). */
    suspend fun load(context: Context, id: String): ByteArray? = withContext(Dispatchers.IO) {
        file(context, id).takeIf { it.exists() }?.readBytes()
    }

    fun delete(context: Context, id: String) {
        file(context, id).delete()
    }
}
