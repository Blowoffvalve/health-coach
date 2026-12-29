"""Which kind of picture some bytes are. What a browser or phone calls it isn't trusted."""

# How each kind starts.
KINDS = ((b"\xff\xd8\xff", "image/jpeg"), (b"\x89PNG\r\n\x1a\n", "image/png"), (b"RIFF", "image/webp"))


def kind(data: bytes) -> str | None:
    """Its MIME type, or None if it isn't a picture the coach takes."""
    return next((mime for start, mime in KINDS if data.startswith(start)), None)


def ending(mime: str) -> str:
    """What a file of this type ends in."""
    return mime.removeprefix("image/").replace("jpeg", "jpg")
