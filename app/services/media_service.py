"""
Trek gallery storage behind a swappable interface (TDR v2 §4.4; Milestone P10).
Decodes uploads with Pillow (JPEG/PNG/WEBP only, strips EXIF), stores under MEDIA_STORAGE_PATH with UUID names.
"""

import io
import mimetypes
import os
import shutil
from typing import Any, Dict, Iterable, List, Optional, Tuple
import uuid
from PIL import Image, ImageOps
import sqlalchemy as sa

from app.extensions import db
from app.models.trek import Trek
from app.models.trek_media import TrekMedia
from app.models.trek_review import TrekReview


class InvalidMediaError(Exception):
    """Raised when an uploaded file is invalid, oversized, or an unsupported image format."""
    pass


ALLOWED_FORMATS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}
MIME_MAP = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp"}


def _get_storage_base() -> str:
    base = os.environ.get("MEDIA_STORAGE_PATH", "instance/uploads")
    return os.path.abspath(base)


def save_upload(trek: Trek, file_obj, uploader, caption: Optional[str] = None) -> TrekMedia:
    """
    Validates, strips EXIF, and securely stores an uploaded image file.
    """
    max_mb = float(os.environ.get("MEDIA_MAX_UPLOAD_MB", "25"))
    max_bytes = int(max_mb * 1024 * 1024)

    # Read data and check size
    data = file_obj.read()
    if len(data) > max_bytes:
        raise InvalidMediaError(f"File size exceeds maximum allowed size of {max_mb} MB.")

    if len(data) == 0:
        raise InvalidMediaError("Uploaded file is empty.")

    # Validate image with Pillow
    try:
        image = Image.open(io.BytesIO(data))
        img_format = image.format
        if not img_format or img_format.upper() not in ALLOWED_FORMATS:
            raise InvalidMediaError(f"Unsupported format '{img_format}'. Only JPEG, PNG, and WEBP are allowed.")

        image = ImageOps.exif_transpose(image)
        ext = ALLOWED_FORMATS[img_format.upper()]
        save_format = "JPEG" if ext == "jpg" else img_format.upper()
        if save_format == "JPEG" and image.mode not in ("RGB", "L"):
            image = image.convert("RGB")

        # Strip EXIF by copying pixel data into a clean Image instance
        clean_image = Image.new(image.mode, image.size)
        pixel_data = image.get_flattened_data() if hasattr(image, "get_flattened_data") else image.getdata()
        clean_image.putdata(list(pixel_data))
    except (InvalidMediaError, Exception) as exc:
        if isinstance(exc, InvalidMediaError):
            raise
        raise InvalidMediaError(f"Corrupt or invalid image file: {exc}")

    file_id = uuid.uuid4()
    filename = f"{file_id}.{ext}"

    storage_base = _get_storage_base()
    trek_dir = os.path.join(storage_base, str(trek.organization_id), str(trek.id))
    os.makedirs(trek_dir, exist_ok=True)
    full_path = os.path.join(trek_dir, filename)

    # Save cleaned image
    clean_image.save(full_path, format=save_format)

    # Determine sort order
    max_order = (
        db.session.query(db.func.max(TrekMedia.sort_order))
        .filter(TrekMedia.trek_id == trek.id)
        .scalar()
    )
    next_order = (max_order + 1) if max_order is not None else 0

    relative_key = os.path.join(str(trek.organization_id), str(trek.id), filename).replace("\\", "/")

    media = TrekMedia(
        organization_id=trek.organization_id,
        trek_id=trek.id,
        asset_url=relative_key,
        caption=caption.strip() if caption else None,
        sort_order=next_order,
        uploaded_by=getattr(uploader, "id", None),
    )
    db.session.add(media)
    db.session.flush()
    if sa.inspect(trek).persistent:
        db.session.expire(trek, ["media"])
    return media


def update_caption(media: TrekMedia, caption: Optional[str]) -> TrekMedia:
    """Updates media caption."""
    media.caption = caption.strip() if caption else None
    return media


def move(media: TrekMedia, direction: str) -> None:
    """Swaps sort order with neighbor."""
    if direction not in ("up", "down", "left", "right"):
        return

    is_backward = direction in ("up", "left")
    curr_order = media.sort_order

    if is_backward:
        neighbor = (
            TrekMedia.query.filter(
                TrekMedia.trek_id == media.trek_id,
                TrekMedia.sort_order < curr_order,
            )
            .order_by(TrekMedia.sort_order.desc())
            .first()
        )
    else:
        neighbor = (
            TrekMedia.query.filter(
                TrekMedia.trek_id == media.trek_id,
                TrekMedia.sort_order > curr_order,
            )
            .order_by(TrekMedia.sort_order.asc())
            .first()
        )

    if neighbor:
        # Swap
        media.sort_order, neighbor.sort_order = neighbor.sort_order, media.sort_order
        db.session.flush()


def delete_media(media: TrekMedia) -> None:
    """Deletes media database row, clears linked review references, and removes file from storage."""
    storage_base = _get_storage_base()
    file_path = os.path.abspath(os.path.join(storage_base, media.asset_url))

    # Only delete the disk file if no other TrekMedia row shares the same asset_url
    other_refs = (
        TrekMedia.query.filter(
            TrekMedia.asset_url == media.asset_url,
            TrekMedia.id != media.id,
        ).count()
    )
    if other_refs == 0 and file_path.startswith(storage_base) and os.path.exists(file_path):
        try:
            os.remove(file_path)
        except OSError:
            pass

    media_ref_url = f"/media/{media.id}"
    TrekReview.query.filter_by(trek_id=media.trek_id, image_url=media_ref_url).update(
        {"image_url": None}, synchronize_session=False
    )

    trek_ref = media.trek
    db.session.delete(media)
    db.session.flush()
    if trek_ref is not None and sa.inspect(trek_ref).persistent:
        db.session.expire(trek_ref, ["media"])


def delete_media_bulk(trek: Trek, media_ids: List[uuid.UUID]) -> int:
    """Deletes multiple TrekMedia rows belonging to the given trek."""
    if not media_ids:
        return 0
    rows = TrekMedia.query.filter(
        TrekMedia.trek_id == trek.id,
        TrekMedia.id.in_(media_ids),
    ).all()
    for row in rows:
        delete_media(row)
    return len(rows)


def list_past_org_media(trek: Trek, limit: int = 24) -> List[TrekMedia]:
    """Lists past uploaded photos across other treks in the same organization."""
    return (
        TrekMedia.query.filter(
            TrekMedia.organization_id == trek.organization_id,
            TrekMedia.trek_id != trek.id,
        )
        .order_by(TrekMedia.created_at.desc())
        .limit(limit)
        .all()
    )


def attach_existing_media(
    trek: Trek,
    source_media: TrekMedia,
    uploader,
    caption: Optional[str] = None,
) -> TrekMedia:
    """Copies an existing organization TrekMedia item into target trek's gallery."""
    if source_media.organization_id != trek.organization_id:
        raise InvalidMediaError("Cannot reuse media from another organization.")

    storage_base = _get_storage_base()
    src_path = os.path.abspath(os.path.join(storage_base, source_media.asset_url))
    relative_key = source_media.asset_url

    if src_path.startswith(storage_base) and os.path.exists(src_path):
        ext = src_path.rsplit(".", 1)[-1].lower() if "." in src_path else "jpg"
        new_filename = f"{uuid.uuid4()}.{ext}"
        trek_dir = os.path.join(storage_base, str(trek.organization_id), str(trek.id))
        os.makedirs(trek_dir, exist_ok=True)
        dest_path = os.path.join(trek_dir, new_filename)
        shutil.copyfile(src_path, dest_path)
        relative_key = os.path.join(str(trek.organization_id), str(trek.id), new_filename).replace("\\", "/")

    max_order = (
        db.session.query(db.func.max(TrekMedia.sort_order))
        .filter(TrekMedia.trek_id == trek.id)
        .scalar()
    )
    next_order = (max_order + 1) if max_order is not None else 0

    final_caption = caption.strip() if caption and caption.strip() else source_media.caption
    new_media = TrekMedia(
        organization_id=trek.organization_id,
        trek_id=trek.id,
        asset_url=relative_key,
        caption=final_caption,
        sort_order=next_order,
        uploaded_by=getattr(uploader, "id", None),
    )
    db.session.add(new_media)
    db.session.flush()
    if sa.inspect(trek).persistent:
        db.session.expire(trek, ["media"])
    return new_media


def list_review_photos(trek: Trek) -> List[TrekReview]:
    """Lists past trekker review rows for this trek that carry an attached photo."""
    return (
        TrekReview.query.filter(
            TrekReview.trek_id == trek.id,
            TrekReview.image_url.isnot(None),
            TrekReview.image_url != "",
        )
        .order_by(TrekReview.created_at.desc())
        .all()
    )


def remove_review_photo(review: TrekReview) -> None:
    """Removes the photo attached to a trekker review (and cleans up linked TrekMedia if any)."""
    img_url = (review.image_url or "").strip()
    review.image_url = None
    if img_url.startswith("/media/"):
        raw_id = img_url.split("/media/", 1)[-1].strip()
        try:
            media_uuid = uuid.UUID(raw_id)
            linked = TrekMedia.query.filter_by(id=media_uuid, trek_id=review.trek_id).first()
            if linked is not None:
                delete_media(linked)
        except (ValueError, TypeError):
            pass
    db.session.flush()


def remove_cover_thumbnail(trek: Trek, app_root_path: str) -> bool:
    """Removes the trek's cover thumbnail filename and unlinks its static upload file safely."""
    filename = (trek.thumbnail_filename or "").strip()
    if not filename:
        return False
    upload_folder = os.path.abspath(os.path.join(app_root_path, "static", "uploads", "treks"))
    target_path = os.path.abspath(os.path.join(upload_folder, os.path.basename(filename)))
    if target_path.startswith(upload_folder) and os.path.exists(target_path):
        try:
            os.remove(target_path)
        except OSError:
            pass
    trek.thumbnail_filename = None
    db.session.flush()
    return True


def _parse_uuids(raw_values: Iterable[str]) -> List[uuid.UUID]:
    parsed: List[uuid.UUID] = []
    for raw in raw_values:
        val = (raw or "").strip()
        if not val:
            continue
        try:
            parsed.append(uuid.UUID(val))
        except (ValueError, TypeError):
            continue
    return parsed


def get_gallery_context(trek: Trek) -> Dict[str, Any]:
    """Returns shared template context for past organization photos and review trip photos."""
    return {
        "past_org_media": list_past_org_media(trek),
        "review_photos": list_review_photos(trek),
    }


def handle_gallery_upload(trek: Trek, form_data: Any, files: List[Any], uploader) -> Tuple[int, List[str]]:
    """Processes multi-file gallery upload with group prefix and caption."""
    group_select = (form_data.get("group_select") or "").strip()
    custom_group = (form_data.get("custom_group") or "").strip()
    group = custom_group if group_select == "__custom__" else (group_select or (form_data.get("group") or "")).strip()
    base_caption = (form_data.get("caption") or "").strip()

    uploaded_count = 0
    errors: List[str] = []
    for file in files:
        if not file or not getattr(file, "filename", ""):
            continue
        if group and base_caption:
            full_caption = f"[{group}] {base_caption}"
        elif group:
            full_caption = f"[{group}]"
        else:
            full_caption = base_caption or None

        try:
            save_upload(trek, file, uploader, full_caption)
            uploaded_count += 1
        except InvalidMediaError as exc:
            errors.append(f"{file.filename}: {exc}")
    return uploaded_count, errors


def handle_add_past_media(trek: Trek, raw_ids: Iterable[str], uploader) -> int:
    """Attaches one or more past organization TrekMedia photos to the trek's gallery."""
    media_uuids = _parse_uuids(raw_ids)
    if not media_uuids:
        return 0
    sources = TrekMedia.query.filter(
        TrekMedia.organization_id == trek.organization_id,
        TrekMedia.id.in_(media_uuids),
    ).all()
    added = 0
    for src in sources:
        attach_existing_media(trek, src, uploader)
        added += 1
    return added


def handle_bulk_delete_media(trek: Trek, raw_ids: Iterable[str]) -> int:
    """Deletes selected TrekMedia rows belonging to the given trek."""
    return delete_media_bulk(trek, _parse_uuids(raw_ids))


def delete_all_for_trek(trek: Trek) -> None:
    """Removes all disk media files and rows for a trek."""
    storage_base = _get_storage_base()
    trek_dir = os.path.abspath(os.path.join(storage_base, str(trek.organization_id), str(trek.id)))

    if trek_dir.startswith(storage_base) and os.path.exists(trek_dir):
        try:
            shutil.rmtree(trek_dir)
        except OSError:
            pass

    TrekMedia.query.filter_by(trek_id=trek.id).delete()
    db.session.flush()


def get_cover(trek: Trek) -> Optional[TrekMedia]:
    """Returns the primary (lowest sort_order) image for the trek."""
    return (
        TrekMedia.query.filter_by(trek_id=trek.id)
        .order_by(TrekMedia.sort_order.asc())
        .first()
    )


def open_for_serving(media: TrekMedia) -> Tuple[str, str]:
    """
    Returns (absolute_file_path, mimetype) ensuring path traversal safety.
    """
    storage_base = _get_storage_base()
    target_path = os.path.abspath(os.path.join(storage_base, media.asset_url))

    # Path traversal guard
    if not target_path.startswith(storage_base):
        raise PermissionError("Path traversal attempt detected.")

    if not os.path.exists(target_path):
        raise FileNotFoundError(f"Media file not found at {target_path}")

    ext = target_path.rsplit(".", 1)[-1].lower() if "." in target_path else "jpeg"
    mimetype = MIME_MAP.get(ext, "image/jpeg")
    return target_path, mimetype
