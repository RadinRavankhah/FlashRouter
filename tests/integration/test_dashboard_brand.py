from __future__ import annotations

from pathlib import Path

import httpx

from tests.conftest import build_client


def _handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover - never called
    raise AssertionError(f"brand asset test hit upstream: {request.url}")


def test_dashboard_index_references_brand_icons(settings: Path):
    client, _ = build_client(settings, _handler)
    with client:
        html = client.get("/").text
        assert 'rel="icon"' in html
        assert "/favicon.ico" in html
        assert "/favicon-32x32.png" in html
        assert "/apple-touch-icon.png" in html


def test_dashboard_serves_icon_files(settings: Path):
    client, _ = build_client(settings, _handler)
    with client:
        ico = client.get("/favicon.ico")
        assert ico.status_code == 200
        assert ico.headers["content-type"].startswith("image/")
        assert ico.content[:4] == b"\x00\x00\x01\x00"

        for path in ("/favicon-32x32.png", "/apple-touch-icon.png", "/icon-512.png"):
            response = client.get(path)
            assert response.status_code == 200, path
            assert response.headers["content-type"] == "image/png"
            assert response.content[:8] == b"\x89PNG\r\n\x1a\n"
