"""Tests ciblés des routes média (upload, liste, streaming)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.routers import media


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(media, "MEDIA_DIR", tmp_path)
    return TestClient(app)


def test_upload_lists_and_streams(client: TestClient, tmp_path: Path) -> None:
    response = client.post(
        "/api/media/upload",
        files={"file": ("clip.mp4", b"fake-video-bytes", "video/mp4")},
    )
    assert response.status_code == 201, response.text
    asset = response.json()
    assert asset["original_name"] == "clip.mp4"
    assert asset["filename"].endswith(".mp4")
    assert asset["url"] == f"/api/media/videos/{asset['filename']}"
    assert (tmp_path / asset["filename"]).read_bytes() == b"fake-video-bytes"

    listing = client.get("/api/media/videos")
    assert listing.status_code == 200
    assert [item["filename"] for item in listing.json()["videos"]] == [asset["filename"]]

    full = client.get(asset["url"])
    assert full.status_code == 200
    assert full.content == b"fake-video-bytes"
    assert full.headers["accept-ranges"] == "bytes"

    partial = client.get(asset["url"], headers={"Range": "bytes=0-3"})
    assert partial.status_code == 206
    assert partial.content == b"fake"
    assert partial.headers["content-range"] == "bytes 0-3/16"

    unsatisfiable = client.get(asset["url"], headers={"Range": "bytes=99-120"})
    assert unsatisfiable.status_code == 416


def test_upload_rejects_empty_and_wrong_extension(client: TestClient) -> None:
    empty = client.post(
        "/api/media/upload", files={"file": ("clip.mp4", b"", "video/mp4")}
    )
    assert empty.status_code == 400

    wrong = client.post(
        "/api/media/upload", files={"file": ("note.txt", b"hello", "text/plain")}
    )
    assert wrong.status_code == 415


def test_stream_rejects_traversal(client: TestClient, tmp_path: Path) -> None:
    (tmp_path.parent / "secret.mp4").write_bytes(b"secret")
    response = client.get("/api/media/videos/..%5Csecret.mp4")
    assert response.status_code == 404
