package coach.app

import java.time.Instant

/**
 * The `POST /samples` body. Hand-written rather than org.json so the JVM tests can check it against
 * `server/tests/fixtures/upload.json`, which the server's tests ingest too.
 * [zone] is the phone's current IANA zone: the server's "today".
 */
fun SampleBatch.toJson(zone: String): String = buildString {
    append("{\"zone\":").json(zone)
    append(",\"samples\":[")
    samples.forEachIndexed { i, s ->
        if (i > 0) append(',')
        append("{\"id\":").json(s.id)
        append(",\"type\":").json(s.type.wire)
        append(",\"source\":").json(s.source)
        append(",\"device_type\":").json(s.device)
        append(",\"start\":").json(s.start)
        append(",\"end\":").json(s.end)
        append(",\"start_offset\":").json(s.startOffsetSeconds)
        append(",\"end_offset\":").json(s.endOffsetSeconds)
        s.fields.forEach { (name, value) -> append(',').json(name).append(':').json(value) }
        append('}')
    }
    append("],\"deleted\":").json(deleted)
    append(",\"follows\":").json(follows.map { it.wire }).append('}')
}

private fun StringBuilder.json(value: Any?): StringBuilder = apply {
    when (value) {
        null -> append("null")
        is String -> quote(value)
        is Instant -> quote(value.toString())
        is Double -> append(if (value.isFinite()) value.toString() else "null")
        is Number -> append(value.toString())
        is Map<*, *> -> {
            append('{')
            value.entries.forEachIndexed { i, (k, v) ->
                if (i > 0) append(',')
                json(k.toString()).append(':').json(v)
            }
            append('}')
        }
        is List<*> -> {
            append('[')
            value.forEachIndexed { i, v -> if (i > 0) append(','); json(v) }
            append(']')
        }
        else -> error("can't encode ${value::class.simpleName}")
    }
}

private fun StringBuilder.quote(text: String) {
    append('"')
    for (c in text) when {
        c == '"' -> append("\\\"")
        c == '\\' -> append("\\\\")
        c == '\n' -> append("\\n")
        c < ' ' -> append("\\u%04x".format(c.code))
        else -> append(c)
    }
    append('"')
}
