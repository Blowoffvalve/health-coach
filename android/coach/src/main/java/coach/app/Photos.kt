package coach.app

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.ImageDecoder
import android.graphics.Paint
import android.net.Uri
import androidx.core.content.FileProvider
import java.io.ByteArrayOutputStream
import java.io.File
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/** A plate photo as the server's model gets it: [marked] if the user's marks are drawn on it. */
class ModelPhoto(val jpeg: ByteArray, val marked: Boolean)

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
        return withContext(Dispatchers.IO) { toJpeg(bitmap) }
    }

    /** The copy of [jpeg] to send: with [marks] drawn on it, or as it is without any. */
    suspend fun forModel(jpeg: ByteArray, marks: PhotoMarks): ModelPhoto = withContext(Dispatchers.IO) {
        if (marks.isEmpty) return@withContext ModelPhoto(jpeg, marked = false)
        val bitmap = BitmapFactory.decodeByteArray(jpeg, 0, jpeg.size, BitmapFactory.Options().apply { inMutable = true })
        val line = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.STROKE
            color = PhotoMarks.COLOR
            strokeWidth = PhotoMarks.WIDTH * maxOf(bitmap.width, bitmap.height)
            strokeCap = Paint.Cap.ROUND
            strokeJoin = Paint.Join.ROUND
        }
        val canvas = Canvas(bitmap)
        marks.strokes.forEach { canvas.drawPath(PhotoMarks.path(it, bitmap.width.toFloat(), bitmap.height.toFloat()), line) }
        ModelPhoto(toJpeg(bitmap), marked = true)
    }

    private fun toJpeg(bitmap: Bitmap): ByteArray = ByteArrayOutputStream().use { out ->
        bitmap.compress(Bitmap.CompressFormat.JPEG, 82, out)
        bitmap.recycle()
        out.toByteArray()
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
        file(context, id).takeIf { it.exists() }?.let { BitmapFactory.decodeFile(it.path) }
    }
}

/**
 * The plate photos, unmarked, and beside each the user's marks on it, kept on the phone by meal id for [KEPT_DAYS]: as long as a meal can be corrected (today's
 * and yesterday's), so the coach can look at the plate again with the user's correction. One that a new estimate waiting to be sent needs is kept until
 * then. Not backed up off the phone.
 */
object MealPhotos {
    private const val KEPT_DAYS = 3L

    private fun dir(context: Context) = File(context.noBackupFilesDir, "meal-photos").apply { mkdirs() }

    private fun file(context: Context, id: String) = File(dir(context), "$id.jpg")

    private fun marksFile(context: Context, id: String) = File(dir(context), "$id.marks")

    /** Keeps [jpeg] and its [marks] as meal [id]'s photo, and deletes the ones too old to be needed. */
    suspend fun save(context: Context, id: String, jpeg: ByteArray, marks: PhotoMarks) = withContext(Dispatchers.IO) {
        // Marks first: a photo kept without them would have the whole table counted by a correction.
        if (!marks.isEmpty) marksFile(context, id).writeText(marks.encode())
        file(context, id).writeBytes(jpeg)
        val cutoff = System.currentTimeMillis() - KEPT_DAYS * 24 * 3600 * 1000
        val needed = MealUploads.queue(context).corrections().filter { it.newEstimate != null }.map { it.id }.toSet()
        dir(context).listFiles()?.filter { it.lastModified() < cutoff && it.nameWithoutExtension !in needed }?.forEach { it.delete() }
    }

    /** Meal [to] is [from] again: it is the same plate, with the same part of it eaten. */
    fun copy(context: Context, from: String, to: String) {
        marksFile(context, from).takeIf { it.exists() }?.copyTo(marksFile(context, to), overwrite = true)
        file(context, from).takeIf { it.exists() }?.copyTo(file(context, to), overwrite = true)
    }

    /** Meal [id]'s photo with its marks drawn on, null if it has none (logged in words, or too long ago). */
    suspend fun forModel(context: Context, id: String): ModelPhoto? = withContext(Dispatchers.IO) {
        val jpeg = file(context, id).takeIf { it.exists() }?.readBytes() ?: return@withContext null
        val marks = marksFile(context, id).takeIf { it.exists() }?.readText().orEmpty()
        Photos.forModel(jpeg, PhotoMarks.decode(marks))
    }

    fun delete(context: Context, id: String) {
        file(context, id).delete()
        marksFile(context, id).delete()
    }
}
