def image_url(value: str, media_base_url: str = "") -> str:
    """DB value -> URL a browser can load from either frontend.
    Cloudinary (https) URLs pass through; legacy relative values like 'food/roti.webp' become
    <MEDIA_BASE_URL>/media/food/roti.webp so both frontends load them from the same host."""
    if not value or value.startswith(("http://", "https://")):
        return value
    path = value if value.startswith("/") else "/media/" + value
    return media_base_url.rstrip("/") + path


def detect_image_ext(data: bytes) -> str | None:
    """Trust the file's bytes, not the filename or the client's content-type."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None
