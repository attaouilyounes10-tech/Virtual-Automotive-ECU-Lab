"""Écriture du cache d'analyse (atomique) et identité de la vidéo."""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.app.vision import analyzer


def test_cache_write_leaves_no_temporary_file(tmp_path: Path) -> None:
    cache = tmp_path / "clip.analysis.json"

    analyzer.write_cache_atomic(cache, '{"version":1}')

    assert cache.read_text(encoding="utf-8") == '{"version":1}'
    assert not (tmp_path / "clip.analysis.json.tmp").exists()


def test_interrupted_write_keeps_the_previous_cache(
    tmp_path: Path, monkeypatch
) -> None:
    """Régression : une CLI interrompue laissait un JSON tronqué.

    Le cache est écrit dans un temporaire puis renommé : un échec au milieu
    (Ctrl-C, disque plein, arrêt du processus) doit laisser le cache
    précédent intact, et aucun `.tmp` derrière lui.
    """
    cache = tmp_path / "clip.analysis.json"
    cache.write_text('{"ancienne":1}', encoding="utf-8")

    def refuse(src, dst):
        raise OSError("disque plein")

    monkeypatch.setattr(analyzer.os, "replace", refuse)

    with pytest.raises(OSError):
        analyzer.write_cache_atomic(cache, '{"nouvelle":1}')

    assert cache.read_text(encoding="utf-8") == '{"ancienne":1}'
    assert not (tmp_path / "clip.analysis.json.tmp").exists()


def test_video_identity_reports_size_and_mtime(tmp_path: Path) -> None:
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"quatre")

    identity = analyzer.video_identity(video)

    assert identity is not None
    assert identity["size_bytes"] == 6
    assert isinstance(identity["mtime_ns"], int)
    assert analyzer.video_identity(tmp_path / "absent.mp4") is None
