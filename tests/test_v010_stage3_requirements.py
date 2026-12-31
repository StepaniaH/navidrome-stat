"""Requirement-driven acceptance tests for v0.10.0 Stage 3 (Docs, Metadata, Screenshots)."""

from __future__ import annotations

import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

import scripts.check_md_links as check_md_links
import scripts.release_notes as release_notes
import scripts.validate_release as validate_release
from src.version import APP_VERSION

ROOT = Path(__file__).resolve().parents[1]

BILINGUAL_USER_GUIDES = [
    "README",
    "deployment",
    "unraid",
    "configuration",
    "operations",
    "usage",
    "collection",
    "artist-attribution",
    "data-relations",
    "privacy",
]

REQUIRED_CONFIG_VARS = [
    "NAVIDROME_URL",
    "DATABASE_URL",
    "STATS_API_TOKEN",
    "STATS_READ_ONLY_TOKEN",
    "LISTENBRAINZ_INGEST_TOKEN",
    "LISTENBRAINZ_INGEST_USERNAME",
    "SONG_HISTORY_ENABLED",
    "SONG_HISTORY_PAGE_SIZE",
    "SONG_HISTORY_MAX_EVENTS_PER_RUN",
    "BACKFILL_INTERVAL_SEC",
    "BACKFILL_CUTOFF_MARGIN_SEC",
    "STATS_SUPPORTER_KEY",
    "STATS_SUPPORTER_SHOW_HEADER",
    "PUID",
    "PGID",
]

REQUIRED_SCREENSHOTS = [
    "dashboard-frappe-top.png",
    "dashboard-frappe-charts.png",
    "dashboard-frappe-rankings.png",
    "data-relations.png",
    "client-detail.png",
    "theme-settings.png",
    "listening-review.png",
    "review-share-card.png",
]


def _png_dimensions(path: Path) -> tuple[int, int]:
    raw = path.read_bytes()
    assert raw[:8] == b"\x89PNG\r\n\x1a\n", f"{path} is not a valid PNG"
    assert raw[12:16] == b"IHDR", f"{path} missing PNG IHDR chunk"
    width, height = struct.unpack(">II", raw[16:24])
    return width, height


def test_bilingual_user_guides_complete_without_english_only_fallbacks():
    docs_dir = ROOT / "docs"
    for guide in BILINGUAL_USER_GUIDES:
        en_path = docs_dir / f"{guide}.md"
        zh_path = docs_dir / f"{guide}.zh-CN.md"
        assert en_path.is_file() and en_path.stat().st_size > 200, f"Missing {en_path}"
        assert zh_path.is_file() and zh_path.stat().st_size > 200, f"Missing {zh_path}"

    readme_zh = (ROOT / "README.zh-CN.md").read_text(encoding="utf-8")
    docs_index_zh = (docs_dir / "README.zh-CN.md").read_text(encoding="utf-8")
    for guide in ("artist-attribution", "data-relations", "privacy"):
        assert f"{guide}.zh-CN.md" in readme_zh
        assert f"{guide}.zh-CN.md" in docs_index_zh
        assert f"({guide}.md)" not in readme_zh
        assert f"(docs/{guide}.md)" not in readme_zh
        assert f"({guide}.md)" not in docs_index_zh


def test_markdown_and_embedded_media_links_resolve(monkeypatch):
    monkeypatch.chdir(ROOT)
    assert check_md_links.main() == 0

    html_asset_pattern = re.compile(r"""(?:src|srcset)=["']([^"']+)["']""")
    for md_file in [ROOT / "README.md", ROOT / "README.zh-CN.md", *sorted((ROOT / "docs").glob("*.md"))]:
        text = md_file.read_text(encoding="utf-8")
        for target in html_asset_pattern.findall(text):
            clean = target.strip().split()[0].split("#", 1)[0]
            if not clean or "://" in clean or clean.startswith("data:"):
                continue
            resolved = (md_file.parent / clean).resolve()
            assert resolved.is_file() and resolved.stat().st_size > 0, (
                f"{md_file.relative_to(ROOT)} references missing asset {clean}"
            )


def test_configuration_privacy_and_readme_accuracy():
    config_en = (ROOT / "docs" / "configuration.md").read_text(encoding="utf-8")
    config_zh = (ROOT / "docs" / "configuration.zh-CN.md").read_text(encoding="utf-8")
    for var in REQUIRED_CONFIG_VARS:
        assert f"`{var}`" in config_en, f"{var} missing from docs/configuration.md"
        assert f"`{var}`" in config_zh, f"{var} missing from docs/configuration.zh-CN.md"

    for privacy_doc in (ROOT / "docs" / "privacy.md", ROOT / "docs" / "privacy.zh-CN.md"):
        content = privacy_doc.read_text(encoding="utf-8")
        assert "3650" in content or "3,650" in content, f"10-year max retention missing in {privacy_doc.name}"
        assert "1–360" not in content and "1-360" not in content

    readme_en = (ROOT / "README.md").read_text(encoding="utf-8")
    readme_zh = (ROOT / "README.zh-CN.md").read_text(encoding="utf-8")
    assert "version-v0.9.6-blue" not in readme_en
    assert "version-v0.9.6-blue" not in readme_zh
    assert "ghcr.io/stepaniah/navidrome-stat" in readme_en
    assert "ghcr.io/stepaniah/navidrome-stat" in readme_zh
    assert "Czechia" in readme_en or "Czech" in readme_en
    assert "捷克" in readme_zh


def test_zero_stale_ui_paths_and_zero_spec_lawyer_slop():
    banned_phrases = [
        "设置 > 赞助铭牌",
        "Settings > Supporter Key",
        "Settings &gt; Supporter Key",
        "does not generate behavioral conclusions or scores",
        "cannot read or change operating-system settings",
        "agent session notes",
    ]
    checked_files = [
        ROOT / "README.md",
        ROOT / "README.zh-CN.md",
        ROOT / "CONTRIBUTING.md",
        ROOT / "SECURITY.md",
        ROOT / "ca_profile.xml",
        ROOT / "deploy" / "unraid" / "navidrome-stat.xml",
        *sorted((ROOT / "docs").glob("*.md")),
    ]
    for path in checked_files:
        text = path.read_text(encoding="utf-8")
        for phrase in banned_phrases:
            assert phrase not in text, f"Banned phrase {phrase!r} found in {path.relative_to(ROOT)}"


def test_unraid_metadata_issue_forms_changelog_and_screenshots():
    ca_root = ET.fromstring((ROOT / "ca_profile.xml").read_text(encoding="utf-8"))
    assert ca_root.findtext("DonateLink") == "https://navidrome-stat.stepaniah.me/#support"
    assert ca_root.findtext("DonateText")
    assert ca_root.findtext("WebPage") == "https://navidrome-stat.stepaniah.me"

    unraid_root = ET.fromstring((ROOT / "deploy" / "unraid" / "navidrome-stat.xml").read_text(encoding="utf-8"))
    targets = {cfg.attrib.get("Target") for cfg in unraid_root.findall("Config")}
    assert {"STATS_API_TOKEN", "DATABASE_URL", "PUID", "PGID", "STATS_SUPPORTER_KEY"} <= targets

    issue_dir = ROOT / ".github" / "ISSUE_TEMPLATE"
    assert (issue_dir / "bug_report.yml").is_file()
    assert (issue_dir / "feature_request.yml").is_file()
    assert not (issue_dir / "bug_report.md").exists()
    assert not (issue_dir / "feature_request.md").exists()

    changelog_text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    sections = release_notes.parse_sections(changelog_text)
    assert "Unreleased" in sections, "Keep an [Unreleased] heading above [0.10.0]"
    release_body = release_notes.render_section(sections, "0.10.0")
    for heading in ("### Added", "### Changed", "### Deprecated", "### Fixed", "### Security"):
        assert heading in release_body, f"{heading} missing from CHANGELOG [0.10.0]"
    assert validate_release.main([f"v{APP_VERSION}"]) == 0

    assert (ROOT / "scripts" / "capture_screenshots.mjs").is_file()
    screenshots_dir = ROOT / "assets" / "screenshots"
    for filename in REQUIRED_SCREENSHOTS:
        shot = screenshots_dir / filename
        assert shot.is_file(), f"Missing screenshot {filename}"
        width, height = _png_dimensions(shot)
        assert width >= 1000 and height >= 500, f"Screenshot {filename} too small: {width}x{height}"
