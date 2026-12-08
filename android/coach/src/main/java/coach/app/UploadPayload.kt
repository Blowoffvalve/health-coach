package coach.app

/**
 * The `POST /samples` body. Hand-written rather than org.json so the JVM tests can check it against
 * `server/tests/fixtures/steps_upload.json`, which the server's tests ingest too.
 * [zone] is the phone's current IANA zone: the server's "today".
 */
fun SampleBatch.toJson(zone: String): String = buildString {
    append("{\"zone\":").append(quote(zone))
    append(",\"samples\":[")
    samples.forEachIndexed { i, s ->
        if (i > 0) append(',')
        append("{\"id\":").append(quote(s.id))
        append(",\"type\":\"steps\",\"source\":").append(quote(s.source))
        append(",\"start\":").append(quote(s.start.toString()))
        append(",\"end\":").append(quote(s.end.toString()))
        append(",\"start_offset\":").append(s.startOffsetSeconds?.toString() ?: "null")
        append(",\"end_offset\":").append(s.endOffsetSeconds?.toString() ?: "null")
        append(",\"count\":").append(s.count)
        append('}')
    }
    append("],\"deleted\":[").append(deleted.joinToString(",") { quote(it) }).append("]}")
}

private fun quote(text: String): String = buildString {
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
