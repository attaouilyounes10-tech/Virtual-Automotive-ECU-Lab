"""Tests du point d'entrée CLI d'analyse hors serveur.

Le faux analyseur remplace `analyzer.analyze` : aucune inférence YOLO n'est
lancée, mais le contrat testé est bien celui du CLI — écrire le cache à
l'endroit et au format que le routeur vision recharge.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from backend.app.routers import vision
from backend.app.vision import analyzer, cli


@pytest.fixture(autouse=True)
def reset_vision_state(monkeypatch):
    """Isole l'état module du routeur, comme les autres tests vision."""
    monkeypatch.setattr(vision, "_video_path", None)
    monkeypatch.setattr(vision, "_cache_path", None)
    monkeypatch.setattr(vision, "_timeline", None)
    monkeypatch.setattr(vision, "_timeline_mtime", None)
    monkeypatch.setattr(vision, "_missing_source", None)
    monkeypatch.setattr(vision, "_state", {"status": "idle", "error": None})


def _fake_timeline(video: Path) -> dict:
    """Timeline minimale conforme au format que le routeur valide."""
    return {
        "config_fingerprint": analyzer.analysis_fingerprint(),
        "video": {
            "filename": video.name,
            "url": f"/api/media/videos/{video.name}",
            "width": 960,
            "height": 540,
            "duration_s": 2.0,
            "source_fps": 30.0,
            "analysis_fps": 6.0,
            **(analyzer.video_identity(video) or {}),
        },
        "frames": [
            {"t": 0.0, "risk": 0, "speed_kmh": 90.0, "speed_valid": True},
            {"t": 0.5, "risk": 3, "speed_kmh": 92.0, "speed_valid": True},
        ],
    }


def test_cli_writes_a_cache_the_router_reloads(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    written: list[Path] = []

    def fake_analyze(
        video_path: Path, output_path: Path | None = None, **kwargs
    ) -> dict:
        # Même contrat que `analyzer.analyze` : écrit la timeline sur disque
        # et renvoie le dictionnaire.
        assert output_path is not None
        timeline = _fake_timeline(video_path)
        output_path.write_text(json.dumps(timeline), encoding="utf-8")
        written.append(output_path)
        return timeline

    monkeypatch.setattr(analyzer, "analyze", fake_analyze)

    assert cli.main([str(video)]) == 0

    cache = cli.cache_path_for(video)
    assert written == [cache]
    assert cache.is_file()
    assert "cache écrit" in capsys.readouterr().out

    # Le cache est écrit là où le routeur le cherche…
    vision._set_video(video)
    assert vision._cache_path == cache

    # … et il le recharge sans relancer d'analyse.
    assert vision._load_cache() is True
    assert vision._state["status"] == "ready"
    assert [frame["risk"] for frame in vision._timeline["frames"]] == [0, 3]


def test_cli_publishes_its_progress_while_analyzing(
    tmp_path: Path, monkeypatch
) -> None:
    """Le panneau lit l'avancement via `/api/vision/cache`."""
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    seen: list[float] = []

    def fake_analyze(
        video_path: Path,
        output_path: Path | None = None,
        progress_cb=None,
        **kwargs,
    ) -> dict:
        assert output_path is not None and progress_cb is not None
        progress_path = analyzer.progress_path_for(output_path)
        progress_cb(0.4)
        seen.append(json.loads(progress_path.read_text(encoding="utf-8"))["progress"])
        progress_cb(0.404)  # même pour cent : pas de réécriture supplémentaire
        seen.append(json.loads(progress_path.read_text(encoding="utf-8"))["progress"])
        timeline = _fake_timeline(video_path)
        output_path.write_text(json.dumps(timeline), encoding="utf-8")
        return timeline

    monkeypatch.setattr(analyzer, "analyze", fake_analyze)

    assert cli.main([str(video), "--quiet"]) == 0
    assert seen == [0.4, 0.4]
    # À la fin, plus de fichier d'état : le panneau ne garde pas une barre figée.
    assert not analyzer.progress_path_for(cli.cache_path_for(video)).exists()


def test_cli_publishes_the_current_stage(tmp_path: Path, monkeypatch) -> None:
    """L'étape change sans attendre un nouveau pourcentage."""
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    seen: list[tuple[str, float]] = []

    def fake_analyze(
        video_path: Path,
        output_path: Path | None = None,
        progress_cb=None,
        stage_cb=None,
        **kwargs,
    ) -> dict:
        assert output_path is not None
        assert progress_cb is not None and stage_cb is not None
        progress_path = analyzer.progress_path_for(output_path)
        for stage, value in (
            ("model", 0.0),
            ("detect", 0.3),
            ("speed", 0.95),
            ("write", 1.0),
        ):
            stage_cb(stage)
            progress_cb(value)
            payload = json.loads(progress_path.read_text(encoding="utf-8"))
            seen.append((payload["stage"], payload["progress"]))
        timeline = _fake_timeline(video_path)
        output_path.write_text(json.dumps(timeline), encoding="utf-8")
        return timeline

    monkeypatch.setattr(analyzer, "analyze", fake_analyze)

    assert cli.main([str(video), "--quiet"]) == 0
    assert seen == [
        ("model", 0.0),
        ("detect", 0.3),
        ("speed", 0.95),
        ("write", 1.0),
    ]


def test_progress_heartbeat_rewrites_without_a_new_percentage(
    tmp_path: Path,
) -> None:
    """Le battement rafraîchit `updated` même quand le pourcentage ne bouge pas."""
    path = tmp_path / "clip.analysis.json.progress"
    ticks = iter([100.0, 130.0])
    publisher = cli.ProgressPublisher(path, now=lambda: next(ticks))

    publisher.report(0.5)
    first = json.loads(path.read_text(encoding="utf-8"))
    publisher.heartbeat()
    second = json.loads(path.read_text(encoding="utf-8"))

    assert (first["progress"], first["updated"]) == (0.5, 100.0)
    # Même pourcentage, fichier tout neuf : la sonde ne le voit pas périmer.
    assert (second["progress"], second["updated"]) == (0.5, 130.0)


def test_progress_publisher_beats_by_itself(tmp_path: Path, monkeypatch) -> None:
    """Le battement tourne dans son propre thread, sans appel de `report`."""
    publisher = cli.ProgressPublisher(tmp_path / "clip.progress", interval=0.01)
    beats: list[int] = []
    monkeypatch.setattr(publisher, "heartbeat", lambda: beats.append(1))

    publisher.start()
    time.sleep(0.05)
    publisher.close()

    assert beats


def test_cli_publishes_why_the_analysis_failed(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """Un échec laisse un motif lisible au lieu d'un état qui disparaît."""
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")

    def fake_analyze(*args, **kwargs) -> dict:
        raise RuntimeError("Modèle ONNX introuvable: models/yolov8n.onnx")

    monkeypatch.setattr(analyzer, "analyze", fake_analyze)
    progress_path = analyzer.progress_path_for(cli.cache_path_for(video))

    assert cli.main([str(video), "--quiet"]) == 1

    payload = json.loads(progress_path.read_text(encoding="utf-8"))
    assert payload["stage"] == "failed"
    assert payload["error"] == "Modèle ONNX introuvable: models/yolov8n.onnx"
    assert "Échec de l'analyse" in capsys.readouterr().err


def test_all_reanalyzes_only_the_caches_that_do_not_match(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """`--all` ne réanalyse que les vidéos sans cache utilisable."""
    media = tmp_path / "media"
    media.mkdir()
    fresh = media / "fraiche.mp4"
    fresh.write_bytes(b"video")
    stale = media / "perimee.mp4"
    stale.write_bytes(b"video perimee")

    current = {
        "config_fingerprint": analyzer.analysis_fingerprint(),
        "video": {
            "filename": fresh.name,
            "url": f"/api/media/videos/{fresh.name}",
            **(analyzer.video_identity(fresh) or {}),
        },
        "frames": [{"t": 0.0, "speed_valid": True}],
    }
    cli.cache_path_for(fresh).write_text(json.dumps(current), encoding="utf-8")

    # Ancien format : le cache ne porte pas l'identité de la vidéo.
    old = {
        "config_fingerprint": analyzer.analysis_fingerprint(),
        "video": {"filename": stale.name, "url": f"/api/media/videos/{stale.name}"},
        "frames": [{"t": 0.0}],
    }
    cli.cache_path_for(stale).write_text(json.dumps(old), encoding="utf-8")

    analyzed: list[str] = []

    def fake_analyze(
        video_path: Path, output_path: Path | None = None, **kwargs
    ) -> dict:
        timeline = _fake_timeline(video_path)
        output_path.write_text(json.dumps(timeline), encoding="utf-8")
        analyzed.append(video_path.name)
        return timeline

    monkeypatch.setattr(analyzer, "analyze", fake_analyze)

    assert cli.main(["--all", "--media-dir", str(media), "--quiet"]) == 0
    assert analyzed == ["perimee.mp4"]
    assert "fraiche.mp4 : cache à jour" in capsys.readouterr().out
    assert cli.cache_is_current(stale) is True
