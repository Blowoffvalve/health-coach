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
