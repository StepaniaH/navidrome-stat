"""Requirement-driven HTTP & asset hygiene acceptance tests for v0.10.0 Stage 2A."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from src.main import app

ROOT = Path(__file__).resolve().parent.parent
CJK_RE = re.compile(r"[\u4e00-\u9fff]")


@pytest.mark.asyncio
async def test_static_assets_are_gzip_compressed_and_internal_package_json_is_not_exposed():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        leaked_pkg = await client.get("/static/js/package.json")
        assert leaked_pkg.status_code == 404

        echarts = await client.get(
            "/static/vendor/echarts.min.js",
            headers={"Accept-Encoding": "gzip"},
        )
        assert echarts.status_code == 200
        assert echarts.headers.get("content-encoding") == "gzip"


@pytest.mark.asyncio
async def test_html_templates_serve_clean_english_defaults_without_chinese_fout():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for route in ("/", "/review", "/history", "/settings"):
            resp = await client.get(route)
            assert resp.status_code == 200
            assert not CJK_RE.search(resp.text), (
                f"Route {route} contains hardcoded CJK text in <html lang='en'> template, causing FOUT"
            )
            assert '<script type="module" src="/static/localization.js"></script>' not in resp.text


def test_native_tailwind_v4_retires_legacy_config_and_dashboard_important_hacks():
    assert not (ROOT / "tailwind.config.js").exists(), (
        "tailwind.config.js should be migrated into native Tailwind v4 @theme in assets/tailwind.input.css"
    )
    dashboard_css = (ROOT / "src" / "static" / "dashboard.css").read_text(encoding="utf-8")
    assert ".text-white" not in dashboard_css, (
        "dashboard.css must not hijack .text-white via [data-theme] !important overrides"
    )
