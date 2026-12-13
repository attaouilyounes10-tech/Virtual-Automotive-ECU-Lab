"""Tests du téléchargement automatique du modèle ONNX."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path

import pytest

from backend.app.vision import analyzer


def _fake_urlopen(payload: bytes):
    def opener(url: str, timeout: int = 0):
        assert url == analyzer.MODEL_URL
        return io.BytesIO(payload)

    return opener


def test_ensure_model_downloads_and_verifies(tmp_path: Path, monkeypatch) -> None:
    payload = b"fake-onnx-weights"
    monkeypatch.setattr(analyzer, "MODEL_SHA1", hashlib.sha1(payload).hexdigest())
    monkeypatch.setattr(analyzer.urllib.request, "urlopen", _fake_urlopen(payload))

    model = analyzer.ensure_model(tmp_path / "yolov8n.onnx")

    assert model.read_bytes() == payload
    assert not (tmp_path / "yolov8n.onnx.tmp").exists()


def test_ensure_model_rejects_bad_checksum(tmp_path: Path, monkeypatch) -> None:
    payload = b"corrupted"
    monkeypatch.setattr(analyzer, "MODEL_SHA1", "0" * 40)
    monkeypatch.setattr(analyzer.urllib.request, "urlopen", _fake_urlopen(payload))

    with pytest.raises(RuntimeError, match="SHA1"):
        analyzer.ensure_model(tmp_path / "yolov8n.onnx")

    assert not (tmp_path / "yolov8n.onnx").exists()
    assert not (tmp_path / "yolov8n.onnx.tmp").exists()


def test_speed_series_uses_the_fundamental_period() -> None:
    """Une bande toutes les 1,0 s doit donner ~47 km/h, pas le double."""
    import numpy as np

    fps = 30.0
    signal = np.zeros(300, dtype=np.float32)
    signal[::30] = 255.0  # motif de 13 m toutes les 30 images

    _, speeds = analyzer._speed_series(signal, fps)

    assert len(speeds) > 0
    assert all(40.0 < float(speed) < 55.0 for speed in speeds)



