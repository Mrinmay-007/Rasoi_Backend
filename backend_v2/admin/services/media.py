"""Dish photos: Cloudinary in production. Local disk is a development fallback only, because a path saved
on one host is not visible to the other service. Cloudinary failure in production is a clear error, not a
silent local save."""
import io
import logging
import re
import uuid

from fastapi import HTTPException

from share.config import get_settings

log = logging.getLogger("rasoi.media")
_CLD_URL = re.compile(r"^https://res\.cloudinary\.com/([^/]+)/image/upload/(?:[^/]+/)*?(?:v\d+/)?(.+)\.[A-Za-z0-9]+$")


def _cloudinary():
    import cloudinary
    import cloudinary.uploader
    s = get_settings()
    cloudinary.config(cloud_name=s.cloudinary_cloud_name, api_key=s.cloudinary_api_key,
                      api_secret=s.cloudinary_api_secret, secure=True)
    return cloudinary.uploader


def save_dish_image(data: bytes, ext: str) -> str:
    s = get_settings()
    if s.cloudinary_enabled:
        try:
            res = _cloudinary().upload(io.BytesIO(data), folder=s.cloudinary_folder, resource_type="image",
                                       public_id=uuid.uuid4().hex, overwrite=False)
        except Exception:
            log.exception("Cloudinary upload failed")
            raise HTTPException(502, "Image storage is unavailable, please try again")
        return res["secure_url"]
    if s.environment == "production":
        raise HTTPException(503, "Image storage is not configured")
    folder = s.upload_path / "dishes"
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex}.{ext}"
    (folder / name).write_bytes(data)
    return f"/media/dishes/{name}"


def delete_uploaded(value: str) -> None:
    """Only photos this service uploaded are deleted; the bundled starter photos never are."""
    if not value:
        return
    s = get_settings()
    m = _CLD_URL.match(value)
    if m:
        pid = m.group(2)
        if m.group(1) == s.cloudinary_cloud_name and pid.startswith(s.cloudinary_folder.strip("/") + "/") and s.cloudinary_enabled:
            try:
                _cloudinary().destroy(pid, resource_type="image", invalidate=True)
            except Exception:
                log.exception("Could not delete %s from Cloudinary", pid)
        return
    if value.startswith("/media/dishes/"):
        root = s.upload_path.resolve()
        target = (root / value.removeprefix("/media/")).resolve()
        if root in target.parents and target.is_file():
            target.unlink()
