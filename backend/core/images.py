"""Uploaded photos for cruises and room types (schema migration 0010).

Files are stored under MEDIA_ROOT (backend/media/); the database keeps only the path
relative to it, e.g. ``trips/101-a3f9c2e1.jpg``, never a full disk path. Each upload gets
a new random name, so a replaced photo is never served from a stale browser cache and a
file left behind by ``make reset-db`` can never show up on a new row with the same id.

Checks: PNG or JPEG (by extension and by the file's first bytes, which can't be faked by
renaming), at most 2 MB.

Templates build the address from the stored path: ``{{ MEDIA_URL }}{{ trip.IMAGE_PATH }}``
(the ``media`` context processor), e.g. /media/trips/101-a3f9c2e1.jpg.

Saving a photo is: save the new file, then change the row in a transaction
(``replace``). If the transaction fails the new file is deleted; if it commits the old
file is deleted. So the database never points to a missing file.
"""

from pathlib import Path
from uuid import uuid4

from django.core.files.storage import default_storage

from core.errors import ValidationFailed
from core.transactions import run_transaction

MAX_BYTES = 2 * 1024 * 1024
# Extension -> the bytes every such file starts with.
SIGNATURES = {".png": b"\x89PNG\r\n\x1a\n", ".jpg": b"\xff\xd8\xff", ".jpeg": b"\xff\xd8\xff"}


def save_image(upload, folder: str, key: int) -> str:
    """Check and store an uploaded photo; return its path relative to MEDIA_ROOT."""
    ext = Path(upload.name).suffix.lower()
    if ext not in SIGNATURES:
        raise ValidationFailed("Choose a PNG or JPEG image.", code="image_type")
    if upload.size > MAX_BYTES:
        raise ValidationFailed("The image must be 2 MB or smaller.", code="image_size")
    upload.seek(0)
    if not upload.read(8).startswith(SIGNATURES[ext]):
        raise ValidationFailed("That file is not a real PNG or JPEG image.", code="image_type")
    upload.seek(0)
    name = f"{folder}/{key}-{uuid4().hex[:8]}{'.jpg' if ext == '.jpeg' else ext}"
    return default_storage.save(name, upload)


def delete_image(path: str | None) -> None:
    if path:
        default_storage.delete(path)


def replace(new_path: str | None, work) -> str | None:
    """Run ``work`` (returns the row's old path) in a transaction, then tidy up the files.

    ``new_path`` is the already-saved new file, or None when the photo is being removed.
    """
    try:
        old_path = run_transaction(work)
    except BaseException:
        delete_image(new_path)
        raise
    if old_path != new_path:
        delete_image(old_path)
    return old_path
