package coach.app

import java.net.ServerSocket
import java.net.SocketException
import java.util.Collections
import kotlin.concurrent.thread

/** A server on this computer that [answer]s each request, "GET /today", with JSON; null is a 500. [asked]: the requests, each with its body. */
class StubServer(private val answer: (String) -> String?) : AutoCloseable {
    private val socket = ServerSocket(0)
    val url = "http://localhost:${socket.localPort}"
    val asked: MutableList<Pair<String, String>> = Collections.synchronizedList(mutableListOf())

    init {
        thread(isDaemon = true) {
            try {
                while (true) socket.accept().use { client ->
                    val input = client.getInputStream()
                    fun line() = generateSequence { input.read().toChar() }.takeWhile { it != '\n' }.joinToString("").trimEnd()
                    val request = line().substringBeforeLast(" ")
                    val length = generateSequence { line() }.takeWhile { it.isNotEmpty() }.toList()
                        .firstOrNull { it.startsWith("content-length:", ignoreCase = true) }?.substringAfter(":")?.trim()?.toInt() ?: 0
                    asked += request to input.readNBytes(length).decodeToString()
                    val body = answer(request)
                    val sent = (body ?: """{"error": "down"}""").toByteArray()
                    client.getOutputStream().write("HTTP/1.1 ${if (body == null) "500 Error" else "200 OK"}\r\nContent-Length: ${sent.size}\r\nConnection: close\r\n\r\n".toByteArray() + sent)
                }
            } catch (e: SocketException) {
                // Closed.
            }
        }
    }

    override fun close() = socket.close()
}
