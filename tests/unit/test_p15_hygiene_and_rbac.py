"""Unit tests for P15 readable capability metadata, forced reset flags, and repo hygiene."""

import pathlib
import re

from app.models.capability import Capability
from app.models.platform_admin import PlatformAdmin
from app.services import rbac_service
from app.tenancy.scoping import tenant_bypass


def test_capability_catalog_has_readable_metadata(app):
    """Every capability in CAPABILITY_CATALOG has label, group, and description persisted by seed_catalog()."""
    with app.app_context(), tenant_bypass():
        rbac_service.seed_catalog()
        for key, _desc, is_prot in rbac_service.CAPABILITY_CATALOG:
            cap = Capability.query.filter_by(key=key).first()
            assert cap is not None
            assert cap.label and cap.label.strip()
            assert cap.group and cap.group.strip()
            assert cap.description and cap.description.strip()
            assert cap.is_protected is is_prot


def test_get_grouped_capabilities_excludes_protected_by_default(app):
    """Grouped catalog groups non-protected capabilities under readable functional sections."""
    grouped = rbac_service.get_grouped_capabilities(include_protected=False)
    group_names = [g for g, _ in grouped]
    assert "Treks" in group_names
    assert "Bookings" in group_names
    assert "Money" in group_names
    assert "Support" in group_names
    assert "Messaging" in group_names

    all_keys = {item["key"] for _, items in grouped for item in items}
    assert all_keys.isdisjoint(rbac_service.PROTECTED_CAPABILITY_KEYS)


def test_platform_admin_must_reset_defaults_false_and_cli_sets_true(app, monkeypatch):
    """Direct PlatformAdmin creation defaults must_reset_password=False; CLI seeders force True."""
    with app.app_context(), tenant_bypass():
        direct = PlatformAdmin(name="Direct", email="direct@platform.local", is_active=True)
        direct.set_password("StrongPass123!")
        assert bool(direct.must_reset_password) is False

    monkeypatch.setenv("PLATFORM_ADMIN_NAME", "Seeded Owner")
    monkeypatch.setenv("PLATFORM_ADMIN_EMAIL", "seeded_owner@platform.local")
    monkeypatch.setenv("PLATFORM_ADMIN_PASSWORD", "PlatformOwnerPass123!")

    runner = app.test_cli_runner()
    res = runner.invoke(args=["seed-platform-admin"])
    assert res.exit_code == 0

    with app.app_context(), tenant_bypass():
        seeded = PlatformAdmin.query.filter_by(email="seeded_owner@platform.local").first()
        assert seeded is not None
        assert seeded.must_reset_password is True


def test_no_ai_scaffolding_or_debug_markers_in_codebase():
    """Ensures app/, tests/, and migrations/ contain zero AI prompt scaffolding or debug comments."""
    marker_prompt = "PROMPT FOR " + "LLM IMPLEMENTATION"
    marker_seed = "_seed_" + "prompt"
    marker_debug_py = r"^\s*#(?:\s*#)*\s*print\(f?['\"]\[DEBUG" + r"\]"
    marker_debug_html = r"<!--\s*DEB" + r"UG:"
    pat = re.compile(
        f"{marker_prompt}|{marker_seed}|{marker_debug_py}|{marker_debug_html}",
        re.MULTILINE,
    )
    hits = []
    for root in ("app", "tests", "migrations"):
        for p in pathlib.Path(root).rglob("*"):
            if p.is_file() and p.suffix in {".py", ".html", ".js", ".json"} and "__pycache__" not in p.parts:
                txt = p.read_text(encoding="utf-8", errors="ignore")
                if pat.search(txt):
                    hits.append(str(p))
    assert hits == [], f"Forbidden markers found in: {hits}"
