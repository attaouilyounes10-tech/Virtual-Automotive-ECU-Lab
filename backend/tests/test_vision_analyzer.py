"""Tests du téléchargement automatique du modèle ONNX."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path

import numpy as np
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


def test_speed_series_without_peaks_exposes_no_valid_window() -> None:
    """Un signal plat ne donne aucune mesure : la valeur de repli n'est pas valide."""
    _, speeds, valid = analyzer._speed_series(
        np.ones(24 * 12, dtype=np.float32), 24.0
    )

    assert list(speeds) == [90.0]
    assert len(valid) == 0


def test_speed_validity_follows_measured_windows() -> None:
    valid = np.array([10.0, 11.0, 20.0])

    assert analyzer._speed_is_valid(10.0, valid) is True
    assert analyzer._speed_is_valid(10.5, valid) is True
    # À 15,5 s, la fenêtre mesurée la plus proche est à 4,5 s.
    assert analyzer._speed_is_valid(15.5, valid) is False
    # `np.interp` extrapolerait avant la première et après la dernière mesure.
    assert analyzer._speed_is_valid(9.0, valid) is False
    assert analyzer._speed_is_valid(20.5, valid) is False
    assert analyzer._speed_is_valid(10.0, np.array([])) is False
