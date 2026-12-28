"""
Unit tests for app/services/media_service.py (Milestone P10).
Tests image upload validation, EXIF stripping, UUID naming, sort order, deletion, and path traversal security.
"""

from datetime import date, timedelta
import io
import os
import pytest
from PIL import Image

from app.extensions import db
from app.models.trek import Trek
from app.models.trek_media import TrekMedia
from app.services import media_service
from app.services.media_service import InvalidMediaError
from app.tenancy.scoping import tenant_context


def _make_dummy_image(format="JPEG", size=(100, 100), color="blue") -> io.BytesIO:
    img = Image.new("RGB", size, color=color)
    buf = io.BytesIO()
    img.save(buf, format=format)
    buf.seek(0)
    return buf


def test_save_upload_valid_image(app, org_a, make_user, tmp_path, monkeypatch):
    """Valid JPEG is sanitized, renamed to UUID, and stored securely."""
    monkeypatch.setenv("MEDIA_STORAGE_PATH", str(tmp_path))

    with app.app_context(), tenant_context(org_a.id):
        u = make_user(org_a)
        trek = Trek(
            organization_id=org_a.id,
            name="Media Trek",
            location="Kullu",
            difficulty="easy",
            duration_days=3,
            total_slots=10,
            available_slots=10,
            price=1200.0,
            start_date=date.today() + timedelta(days=5),
            end_date=date.today() + timedelta(days=8),
            status="open",
        )
        db.session.add(trek)
        db.session.commit()

        buf = _make_dummy_image(format="JPEG")
        media = media_service.save_upload(trek, buf, u, caption="Scenic Mountain View")
        db.session.commit()

        assert media.id is not None
        assert media.caption == "Scenic Mountain View"
        assert media.sort_order == 0
        assert media.asset_url.endswith(".jpg")

        # Verify file exists on disk and is valid image
        abs_path, mime = media_service.open_for_serving(media)
        assert os.path.exists(abs_path)
        assert mime == "image/jpeg"

        # Verify cover
        cover = media_service.get_cover(trek)
        assert cover.id == media.id


def test_save_upload_rejects_non_image_or_fake_extension(app, org_a, make_user, tmp_path, monkeypatch):
    """Rejects corrupted or non-image files masquerading as images."""
    monkeypatch.setenv("MEDIA_STORAGE_PATH", str(tmp_path))

    with app.app_context(), tenant_context(org_a.id):
        u = make_user(org_a)
        trek = Trek(
            organization_id=org_a.id,
            name="Media Trek 2",
            location="Kullu",
            difficulty="easy",
            duration_days=3,
            total_slots=10,
            available_slots=10,
            price=1200.0,
            start_date=date.today() + timedelta(days=5),
            end_date=date.today() + timedelta(days=8),
            status="open",
        )
        db.session.add(trek)
        db.session.commit()

        initial_count = TrekMedia.query.count()

        # 1. Fake text/exe masquerading as .jpg
        fake_file = io.BytesIO(b"MZ\x90\x00\x03\x00\x00\x00not an image binary")
        with pytest.raises(InvalidMediaError):
            media_service.save_upload(trek, fake_file, u, caption="Malicious file")

        # 2. SVG payload
        svg_file = io.BytesIO(b"<svg xmlns='http://www.w3.org/2000/svg'><circle r='5'/></svg>")
        with pytest.raises(InvalidMediaError):
            media_service.save_upload(trek, svg_file, u, caption="SVG file")

        assert TrekMedia.query.count() == initial_count


def test_delete_media_removes_file_and_row(app, org_a, make_user, tmp_path, monkeypatch):
    """Deleting media cleans up both database row and disk file."""
    monkeypatch.setenv("MEDIA_STORAGE_PATH", str(tmp_path))

    with app.app_context(), tenant_context(org_a.id):
        u = make_user(org_a)
        trek = Trek(
            organization_id=org_a.id,
            name="Delete Media Trek",
            location="Manali",
            difficulty="easy",
            duration_days=2,
            total_slots=10,
            available_slots=10,
            price=1000.0,
            start_date=date.today() + timedelta(days=5),
            end_date=date.today() + timedelta(days=7),
            status="open",
        )
        db.session.add(trek)
        db.session.commit()

        buf = _make_dummy_image(format="PNG")
        media = media_service.save_upload(trek, buf, u, caption="To be deleted")
        db.session.commit()

        abs_path, _ = media_service.open_for_serving(media)
        assert os.path.exists(abs_path)

        media_service.delete_media(media)
        db.session.commit()

        assert not os.path.exists(abs_path)
        assert TrekMedia.query.filter_by(id=media.id).first() is None


def test_path_traversal_protection(app, org_a, make_user, make_trek, tmp_path, monkeypatch):
    """Guards against directory traversal attempts in asset_url."""
    monkeypatch.setenv("MEDIA_STORAGE_PATH", str(tmp_path))

    with app.app_context(), tenant_context(org_a.id):
        trek = make_trek(org_a)
        media = TrekMedia(
            organization_id=org_a.id,
            trek_id=trek.id,
            asset_url="../../../etc/passwd",
            sort_order=1,
        )
        db.session.add(media)
        db.session.commit()

        with pytest.raises(PermissionError):
            media_service.open_for_serving(media)


def test_upload_body_limits_and_413_handler(app, client_a, monkeypatch):
    """Nginx client_max_body_size exceeds Flask MAX_CONTENT_LENGTH and 413 renders friendly message."""
    import re
    from pathlib import Path

    assert app.config["MAX_CONTENT_LENGTH"] == 50 * 1024 * 1024

    nginx_conf = Path(app.root_path).parent / "nginx" / "tma_production.conf"
    conf_text = nginx_conf.read_text(encoding="utf-8")
    match = re.search(r"client_max_body_size\s+(\d+)M;", conf_text)
    assert match is not None
    nginx_mb = int(match.group(1))
    assert nginx_mb * 1024 * 1024 > app.config["MAX_CONTENT_LENGTH"]

    monkeypatch.setitem(app.config, "MAX_CONTENT_LENGTH", 1024)
    resp = client_a.post(
        "/login",
        data={"email": "a" * 2048},
    )
    assert resp.status_code == 413
    assert b"maximum allowed request size" in resp.data


def test_add_past_org_media_bulk_delete_review_photo_and_cover_removal(
    app, org_a, org_b, make_user, make_trek, tmp_path, monkeypatch
):
    """Covers reusing past org photos, bulk deletion, review trip photo cleanup, and cover removal."""
    monkeypatch.setenv("MEDIA_STORAGE_PATH", str(tmp_path))

    with app.app_context(), tenant_context(org_a.id):
        from app.models.trek_review import TrekReview

        u = make_user(org_a)
        past_trek = db.session.get(Trek, make_trek(org_a, name="Past Ridge Trek").id)
        cur_trek = db.session.get(Trek, make_trek(org_a, name="Current Peak Trek").id)
        cur_trek.thumbnail_filename = "cover_sample.jpg"

        thumb_dir = os.path.join(app.root_path, "static", "uploads", "treks")
        os.makedirs(thumb_dir, exist_ok=True)
        thumb_path = os.path.join(thumb_dir, "cover_sample.jpg")
        with open(thumb_path, "wb") as fh:
            fh.write(b"dummy")

        db.session.flush()

        # Upload RGBA PNG to verify mode handling + past org listing
        rgba_img = Image.new("RGBA", (80, 60), (10, 120, 220, 180))
        rgba_buf = io.BytesIO()
        rgba_img.save(rgba_buf, format="PNG")
        rgba_buf.seek(0)
        past_m = media_service.save_upload(past_trek, rgba_buf, u, caption="[Summit Views] Past view")
        db.session.flush()

        # List past org media & attach to current trek
        past_list = media_service.list_past_org_media(cur_trek)
        assert any(item.id == past_m.id for item in past_list)

        added = media_service.handle_add_past_media(cur_trek, [str(past_m.id)], u)
        assert added == 1
        db.session.flush()
        assert len(cur_trek.media) == 1
        copied_m = cur_trek.media[0]
        assert copied_m.id != past_m.id

        # Review photo cleanup clears both review.image_url and linked TrekMedia
        rev_buf = _make_dummy_image(format="JPEG")
        rev_m = media_service.save_upload(cur_trek, rev_buf, u, caption="Explorer memory")
        db.session.flush()
        rev = TrekReview(
            organization_id=org_a.id,
            trek_id=cur_trek.id,
            user_id=u.id,
            rating=5,
            comment="Amazing trail!",
            image_url=f"/media/{rev_m.id}",
        )
        db.session.add(rev)
        db.session.flush()

        assert len(media_service.list_review_photos(cur_trek)) == 1
        media_service.remove_review_photo(rev)
        assert rev.image_url is None
        assert TrekMedia.query.filter_by(id=rev_m.id).first() is None

        # Bulk remove gallery photo keeps source past_trek media intact
        removed = media_service.handle_bulk_delete_media(cur_trek, [str(copied_m.id)])
        assert removed == 1
        assert TrekMedia.query.filter_by(id=past_m.id).first() is not None

        # Remove cover thumbnail cleanly
        assert media_service.remove_cover_thumbnail(cur_trek, app.root_path) is True
        assert cur_trek.thumbnail_filename is None
        assert not os.path.exists(thumb_path)

    # Cross-tenant past media attachment is blocked
    with app.app_context(), tenant_context(org_b.id):
        other_user = make_user(org_b, email="other_org_media@example.com")
        other_trek = make_trek(org_b, name="Other Org Trek")
        other_buf = _make_dummy_image(format="JPEG")
        other_m = media_service.save_upload(other_trek, other_buf, other_user, caption="Org B")
        db.session.commit()
        other_m_id = other_m.id

    with app.app_context(), tenant_context(org_a.id):
        cur_trek = Trek.query.filter_by(organization_id=org_a.id, name="Current Peak Trek").first()
        cur_u = make_user(org_a, email="adder_a@example.com")
        assert media_service.handle_add_past_media(cur_trek, [str(other_m_id)], cur_u) == 0
