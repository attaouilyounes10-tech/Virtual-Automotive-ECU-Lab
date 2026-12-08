"""Tests ciblés des routes vision (source configurable, mode, synchronisation)."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.api.dependencies import get_simulation_engine
from backend.app.main import app
from backend.app.routers import vision
from backend.app.vision import analyzer


def _frame(t: float, speed: float, distance: float | None, risk: int) -> dict:
    return {
        "t": t,
        "detections": [],
        "speed_kmh": speed,
        "speed_valid": True,
        "lead": None,
        "lead_distance_m": distance,
        "relative_speed_mps": -2.0,
        "ttc_s": 5.0 if risk >= 2 else None,
        "risk": risk,
        "fcw": risk >= 2,
        "aeb": risk >= 3,
    }


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture(autouse=True)
def reset_vision_state(monkeypatch):
    """Isole l'état module (source, timeline, analyse) entre les tests."""
    monkeypatch.setattr(vision, "_video_path", None)
    monkeypatch.setattr(vision, "_cache_path", None)
    monkeypatch.setattr(vision, "_timeline", None)
    monkeypatch.setattr(vision, "_timeline_mtime", None)
    monkeypatch.setattr(vision, "_missing_source", None)
    monkeypatch.setattr(vision, "_state", {"status": "idle", "error": None})


@pytest.fixture
def timeline() -> dict:
    return {
        "video": {
            "filename": "clip.mp4",
            "url": "/api/media/videos/clip.mp4",
            "width": 960,
            "height": 540,
            "duration_s": 20.0,
            "source_fps": 30.0,
            "analysis_fps": 6.0,
        },
        "frames": [
            _frame(10.0, 100.0, 40.0, 2),
            _frame(10.5, 102.0, 38.0, 1),
        ],
    }


def _cache_for(video: Path, timeline: dict, *, fingerprint: str | None = None) -> dict:
    """Timeline telle que la CLI l'écrit : empreinte et identité de la vidéo."""
    return {
        **timeline,
        "config_fingerprint": fingerprint or analyzer.analysis_fingerprint(),
        "video": {**timeline["video"], **(analyzer.video_identity(video) or {})},
    }


def test_sync_applies_metrics_to_vcu_and_adas(
    client: TestClient, monkeypatch, timeline: dict, tmp_path: Path
) -> None:
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    monkeypatch.setattr(vision, "_video_path", video)
    monkeypatch.setattr(vision, "_cache_path", video.with_suffix(".analysis.json"))
    monkeypatch.setattr(vision, "_timeline", _cache_for(video, timeline))
    response = client.post("/api/vision/sync", json={"t": 10.1})
    assert response.status_code == 200, response.text
    assert response.json()["applied_t"] == 10.0
    assert response.json()["speed_valid"] is True
    assert response.json()["speed_held"] is False

    engine = get_simulation_engine()
    assert engine.vision_mode is True
    assert engine.vcu.vehicle_speed_kmh == 100.0
    assert engine.adas.obstacle_detected is True
    assert engine.adas.obstacle_distance_m == 40.0
    assert engine.adas.fcw_active is True
    assert engine.adas.aeb_active is False

    ids = {frame.id for frame in engine.bus.get_message_history()}
    assert 0x200 in ids  # VEHICLE_STATUS
    assert 0x100 in ids  # ADAS_STATUS
    assert 0x101 in ids  # COLLISION_WARNING

    assert engine.vehicle_state["speed_kmh"] == 100.0
    assert engine.vehicle_state["fcw_active"] is True


@pytest.mark.parametrize("breakage", ["missing", "stale"])
def test_unusable_analysis_releases_vision_to_normal_physics(
    client: TestClient, monkeypatch, timeline: dict, tmp_path: Path, breakage: str
) -> None:
    """Cache disparu ou périmé : plus de FCW ni de distance issus de la vidéo.

    Régression : l'ADAS et le VCU gardaient la dernière trame appliquée, donc
    un freinage d'urgence restait « actif » et la vitesse restait celle de la
    vidéo alors que l'analyse qui la justifiait n'existait plus.
    """
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    cache = video.with_suffix(".analysis.json")
    monkeypatch.setattr(vision, "_video_path", video)
    monkeypatch.setattr(vision, "_cache_path", cache)
    cache.write_text(json.dumps(_cache_for(video, timeline)), encoding="utf-8")

    engine = get_simulation_engine()
    engine.enable_vision_mode(False)
    engine.configure(target_speed_kmh=60.0, throttle_position_pct=20.0)

    applied = client.post("/api/vision/sync", json={"t": 10.1})
    assert applied.status_code == 200, applied.text
    assert engine.vision_mode is True
    assert engine.vcu.vehicle_speed_kmh == 100.0
    assert engine.adas.fcw_active is True
    assert engine.adas.obstacle_distance_m == 40.0

    if breakage == "missing":
        cache.unlink()
    else:
        cache.write_text(
            json.dumps(_cache_for(video, timeline, fingerprint="0" * 40)),
            encoding="utf-8",
        )

    released = client.post("/api/vision/sync", json={"t": 10.1})
    assert released.status_code == 202, released.text

    assert engine.vision_mode is False
    assert engine._vision_frame is None
    assert engine.adas.fcw_active is False
    assert engine.adas.obstacle_detected is False
    assert engine.adas.aeb_active is False
    assert engine.vcu.target_speed_kmh == 60.0
    assert engine.vehicle_state["vision_mode"] is False
    # Ce que la télémétrie expose doit être effacé aussi, sans attendre un tick
    # de simulation (le serveur n'en produit pas quand elle est à l'arrêt).
    assert engine.vehicle_state["fcw_active"] is False
    assert engine.vehicle_state["aeb_active"] is False
    assert engine.vehicle_state["obstacle_detected"] is False


def test_missing_cache_returns_the_cli_command_instead_of_analyzing(
    client: TestClient, monkeypatch, tmp_path: Path
) -> None:
    """Sans cache, le serveur ne lance aucune analyse : il donne la commande."""
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    monkeypatch.setattr(vision, "_video_path", video)
    monkeypatch.setattr(vision, "_cache_path", video.with_suffix(".analysis.json"))
    monkeypatch.setattr(vision, "_timeline", None)

    def fail(*args, **kwargs):
        raise AssertionError("le serveur ne doit jamais analyser la vidéo")

    monkeypatch.setattr(analyzer, "analyze", fail)

    for response in (
        client.get("/api/vision/timeline"),
        client.post("/api/vision/sync", json={"t": 1.0}),
    ):
        assert response.status_code == 202, response.text
        body = response.json()
        assert body["status"] == "analysis_required"
        assert "backend.app.vision.cli" in body["command"]
        assert str(video) in body["command"]
        assert body["filename"] == "clip.mp4"


def test_reanalyze_endpoint_only_invalidates_the_cache(
    client: TestClient, monkeypatch, timeline: dict, tmp_path: Path
) -> None:
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    cache = video.with_suffix(".analysis.json")
    cache.write_text(json.dumps(_cache_for(video, timeline, fingerprint="0" * 40)), "utf-8")
    monkeypatch.setattr(vision, "_video_path", video)
    monkeypatch.setattr(vision, "_cache_path", cache)
    monkeypatch.setattr(vision, "_timeline", _cache_for(video, timeline))
    monkeypatch.setattr(
        analyzer, "analyze", lambda *a, **k: pytest.fail("analyse serveur interdite")
    )

    response = client.post("/api/vision/analyze")

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "analysis_required"
    assert "backend.app.vision.cli" in response.json()["command"]
    assert not cache.exists()
    assert vision._timeline is None


def test_mode_toggle_restores_physics(
    client: TestClient, monkeypatch, timeline: dict, tmp_path: Path
) -> None:
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    monkeypatch.setattr(vision, "_video_path", video)
    monkeypatch.setattr(vision, "_cache_path", video.with_suffix(".analysis.json"))
    monkeypatch.setattr(vision, "_timeline", _cache_for(video, timeline))
    engine = get_simulation_engine()
    engine.configure(target_speed_kmh=60.0, throttle_position_pct=20.0)

    assert client.post("/api/vision/mode", json={"enabled": True}).json()["vision_mode"] is True
    client.post("/api/vision/sync", json={"t": 10.0})
    assert engine.vcu.vehicle_speed_kmh == 100.0

    assert client.post("/api/vision/mode", json={"enabled": False}).json()["vision_mode"] is False
    assert engine.vcu.target_speed_kmh == 60.0
    assert engine.vehicle_state["vision_mode"] is False


def test_config_lists_and_selects_source(
    client: TestClient, tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(vision, "MEDIA_DIR", tmp_path)
    monkeypatch.setattr(vision, "_video_path", None)
    monkeypatch.setattr(vision, "_cache_path", None)
    monkeypatch.setattr(vision, "_timeline", None)
    (tmp_path / "clip.mp4").write_bytes(b"video")
    (tmp_path / "second.mp4").write_bytes(b"video2")

    config = client.get("/api/vision/config")
    assert config.status_code == 200
    assert config.json()["video"]["filename"] in {"clip.mp4", "second.mp4"}
    assert len(config.json()["videos"]) == 2
    assert "ready" in config.json()["model"]

    current = config.json()["video"]["filename"]
    target = "clip.mp4" if current == "second.mp4" else "second.mp4"
    selected = client.post("/api/vision/config", json={"video_filename": target})
    assert selected.status_code == 200
    assert selected.json()["video"]["filename"] == target
    assert (tmp_path / "vision_source.json").is_file()
    assert target in (tmp_path / "vision_source.json").read_text(encoding="utf-8")


def test_nearest_frame_matches_min_and_prefers_earlier_on_tie() -> None:
    frames = [{"t": 0.0}, {"t": 1.0}, {"t": 2.0}]

    assert vision._nearest_frame(frames, 0.0) == frames[0]
    assert vision._nearest_frame(frames, 1.4) == frames[1]
    # Égalité 1,5 s : la trame antérieure, comme le faisait min().
    assert vision._nearest_frame(frames, 1.5) == frames[1]
    assert vision._nearest_frame(frames, 1.6) == frames[2]
    assert vision._nearest_frame(frames, 99.0) == frames[2]
    assert vision._nearest_frame([], 1.0) is None


def test_timeline_must_be_sorted_and_numeric(
    monkeypatch, tmp_path: Path, timeline: dict
) -> None:
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    monkeypatch.setattr(vision, "_video_path", video)

    base = _cache_for(video, timeline)
    assert vision._timeline_matches_source(base) is True

    unsorted = {
        **base,
        "frames": [base["frames"][1], base["frames"][0]],
    }
    assert vision._timeline_matches_source(unsorted) is False

    malformed = {**base, "frames": [{"t": "pas un nombre"}]}
    assert vision._timeline_matches_source(malformed) is False


def test_cache_with_stale_config_fingerprint_is_rejected(
    monkeypatch, tmp_path: Path, timeline: dict
) -> None:
    """Régression a587b1d9 : changer un seuil doit invalider le cache existant.

    Avant le correctif, une timeline analysée avec d'autres réglages de
    perception était servie telle quelle : modifier la distance d'urgence AEB
    ne pouvait donc jamais déclencher l'AEB sur une vidéo déjà analysée.
    """
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    cache = video.with_suffix(".analysis.json")
    monkeypatch.setattr(vision, "_video_path", video)
    monkeypatch.setattr(vision, "_cache_path", cache)
    monkeypatch.setattr(vision, "_timeline", None)

    stale = _cache_for(video, timeline, fingerprint="0" * 40)
    cache.write_text(json.dumps(stale), encoding="utf-8")

    assert vision._load_cache() is False
    assert vision._timeline is None
    # Le serveur n'analyse plus : le cache périmé mène à la commande CLI.
    assert vision._state["status"] == "analysis_required"

    current = _cache_for(video, timeline)
    cache.write_text(json.dumps(current), encoding="utf-8")

    assert vision._load_cache() is True
    assert vision._timeline is not None
    assert vision._state["status"] == "ready"


def test_rewritten_cache_is_reloaded_without_restart(
    client: TestClient, monkeypatch, timeline: dict, tmp_path: Path
) -> None:
    """La CLI peut réécrire le cache d'une vidéo déjà chargée.

    Sans comparaison de mtime, le serveur servait indéfiniment la timeline
    chargée au démarrage, même après une nouvelle analyse hors serveur.
    """
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    cache = video.with_suffix(".analysis.json")
    monkeypatch.setattr(vision, "_video_path", video)
    monkeypatch.setattr(vision, "_cache_path", cache)
    monkeypatch.setattr(vision, "_timeline", None)

    cache.write_text(json.dumps(_cache_for(video, timeline)), encoding="utf-8")
    first = client.get("/api/vision/timeline")
    assert first.status_code == 200, first.text
    assert [frame["risk"] for frame in first.json()["frames"]] == [2, 1]
    first_mtime = client.get("/api/vision/cache").json()["mtime"]
    assert first_mtime == first.json()["cache_mtime"]

    updated = {
        **_cache_for(video, timeline),
        "frames": [_frame(0.0, 60.0, 12.0, 3), _frame(0.5, 61.0, 10.0, 3)],
    }
    time.sleep(0.05)  # mtime distincte : la CLI vient de réécrire le cache
    cache.write_text(json.dumps(updated), encoding="utf-8")

    second = client.get("/api/vision/timeline")
    assert second.status_code == 200, second.text
    assert [frame["risk"] for frame in second.json()["frames"]] == [3, 3]
    # La sonde légère voit la nouvelle version sans renvoyer la timeline.
    assert client.get("/api/vision/cache").json() == {
        "mtime": second.json()["cache_mtime"]
    }
    assert second.json()["cache_mtime"] != first_mtime


def test_cache_is_rejected_when_the_video_changes_under_the_same_name(
    client: TestClient, monkeypatch, timeline: dict, tmp_path: Path
) -> None:
    """Remplacer un fichier sous le même nom doit invalider son cache.

    La timeline ne dépendait que du nom : réécrire `clip.mp4` avec une autre
    vidéo servait les détections de l'ancienne, et le véhicule roulait sur des
    mesures qui ne décrivaient plus l'image.
    """
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    cache = video.with_suffix(".analysis.json")
    monkeypatch.setattr(vision, "_video_path", video)
    monkeypatch.setattr(vision, "_cache_path", cache)
    cache.write_text(json.dumps(_cache_for(video, timeline)), encoding="utf-8")

    assert client.get("/api/vision/timeline").status_code == 200

    video.write_bytes(b"une autre video, plus longue")
    replaced = client.get("/api/vision/timeline")
    assert replaced.status_code == 202, replaced.text
    assert replaced.json()["status"] == "analysis_required"
    assert vision._timeline is None

    # Même contenu, même taille : seule la mtime a changé, et cela suffit.
    cache.write_text(json.dumps(_cache_for(video, timeline)), encoding="utf-8")
    assert client.get("/api/vision/timeline").status_code == 200
    time.sleep(0.05)
    video.write_bytes(b"une autre video, plus longue")
    rewritten = client.get("/api/vision/timeline")
    assert rewritten.status_code == 202, rewritten.text
    assert rewritten.json()["status"] == "analysis_required"


def test_analysis_required_reason_says_why_the_cache_is_unusable(
    client: TestClient, monkeypatch, timeline: dict, tmp_path: Path
) -> None:
    """Le panneau doit distinguer « pas de cache » d'un cache périmé."""
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    cache = video.with_suffix(".analysis.json")
    monkeypatch.setattr(vision, "_video_path", video)
    monkeypatch.setattr(vision, "_cache_path", cache)

    def reason() -> str | None:
        response = client.get("/api/vision/timeline")
        assert response.status_code == 202, response.text
        return response.json()["reason"]

    assert reason() == "missing"

    usable = _cache_for(video, timeline)
    without_identity = {
        **usable,
        "video": {
            key: value
            for key, value in usable["video"].items()
            if key not in {"size_bytes", "mtime_ns"}
        },
    }
    cache.write_text(json.dumps(without_identity), encoding="utf-8")
    assert reason() == "outdated"

    # Cache d'avant la validité de vitesse : il ne décrit plus le format courant.
    without_speed_valid = {
        **usable,
        "frames": [
            {key: value for key, value in frame.items() if key != "speed_valid"}
            for frame in usable["frames"]
        ],
    }
    cache.write_text(json.dumps(without_speed_valid), encoding="utf-8")
    assert reason() == "outdated"

    cache.write_text(
        json.dumps(_cache_for(video, timeline, fingerprint="0" * 40)),
        encoding="utf-8",
    )
    assert reason() == "config_changed"

    cache.write_text("{ tronqué", encoding="utf-8")
    assert reason() == "unreadable"

    cache.write_text(json.dumps(usable), encoding="utf-8")
    video.write_bytes(b"video remplacee")
    assert reason() == "video_changed"


def test_cache_probe_reports_the_cli_progress(
    client: TestClient, monkeypatch, timeline: dict, tmp_path: Path
) -> None:
    """Pendant l'analyse, la sonde porte l'avancement publié par la CLI."""
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    cache = video.with_suffix(".analysis.json")
    monkeypatch.setattr(vision, "_video_path", video)
    monkeypatch.setattr(vision, "_cache_path", cache)
    cache.write_text(json.dumps(_cache_for(video, timeline)), encoding="utf-8")

    # Sans analyse en cours, la réponse reste minimale.
    assert "analysis" not in client.get("/api/vision/cache").json()

    progress_file = analyzer.progress_path_for(cache)
    progress_file.write_text(
        json.dumps({"progress": 0.42, "updated": time.time(), "stage": "detect"}),
        encoding="utf-8",
    )
    analysis = client.get("/api/vision/cache").json()["analysis"]
    assert analysis == {"progress": 0.42, "stage": "detect"}

    # Fichier laissé par une CLI interrompue : ignoré.
    progress_file.write_text(
        json.dumps({"progress": 0.9, "updated": time.time() - 120}),
        encoding="utf-8",
    )
    assert "analysis" not in client.get("/api/vision/cache").json()

    # Fichier tronqué ou valeur absurde : ignorés aussi.
    progress_file.write_text("{ tronqué", encoding="utf-8")
    assert "analysis" not in client.get("/api/vision/cache").json()
    progress_file.write_text(
        json.dumps({"progress": 1.5, "updated": time.time()}), encoding="utf-8"
    )
    assert "analysis" not in client.get("/api/vision/cache").json()
    # Une étape inconnue ne part pas au panneau.
    progress_file.write_text(
        json.dumps({"progress": 0.1, "updated": time.time(), "stage": "bogus"}),
        encoding="utf-8",
    )
    assert client.get("/api/vision/cache").json()["analysis"] == {"progress": 0.1}
    # Étape non textuelle (liste, objet) : la sonde l'ignore sans planter.
    for malformed in (["detect"], {"name": "detect"}, 42):
        progress_file.write_text(
            json.dumps(
                {"progress": 0.2, "updated": time.time(), "stage": malformed}
            ),
            encoding="utf-8",
        )
        assert client.get("/api/vision/cache").json()["analysis"] == {
            "progress": 0.2
        }


def test_cache_probe_keeps_a_recent_failure_visible(
    client: TestClient, monkeypatch, timeline: dict, tmp_path: Path
) -> None:
    """Le motif d'échec reste affichable plus longtemps qu'une progression."""
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    cache = video.with_suffix(".analysis.json")
    monkeypatch.setattr(vision, "_video_path", video)
    monkeypatch.setattr(vision, "_cache_path", cache)
    cache.write_text(json.dumps(_cache_for(video, timeline)), encoding="utf-8")
    progress_file = analyzer.progress_path_for(cache)

    progress_file.write_text(
        json.dumps(
            {
                "progress": 0.42,
                "updated": time.time(),
                "stage": "failed",
                "error": "Modèle ONNX introuvable",
            }
        ),
        encoding="utf-8",
    )
    analysis = client.get("/api/vision/cache").json()["analysis"]
    # L'échec est porté par `error` : l'analyse n'a plus d'étape en cours.
    assert "stage" not in analysis
    assert analysis["error"] == "Modèle ONNX introuvable"

    # Deux minutes plus tard, une progression serait périmée mais l'échec
    # doit encore expliquer pourquoi le cache manque.
    progress_file.write_text(
        json.dumps(
            {
                "progress": 0.42,
                "updated": time.time() - 120,
                "stage": "failed",
                "error": "Modèle ONNX introuvable",
            }
        ),
        encoding="utf-8",
    )
    assert client.get("/api/vision/cache").json()["analysis"]["error"] == (
        "Modèle ONNX introuvable"
    )

    # Au-delà de cinq minutes, l'échec n'est plus d'actualité.
    progress_file.write_text(
        json.dumps(
            {
                "progress": 0.42,
                "updated": time.time() - 400,
                "stage": "failed",
                "error": "Modèle ONNX introuvable",
            }
        ),
        encoding="utf-8",
    )
    assert "analysis" not in client.get("/api/vision/cache").json()


def test_enabling_vision_mode_requires_a_ready_timeline(
    client: TestClient, monkeypatch
) -> None:
    monkeypatch.setattr(vision, "_timeline", None)
    monkeypatch.setattr(vision, "_missing_source", None)
    engine = get_simulation_engine()

    response = client.post("/api/vision/mode", json={"enabled": True})

    assert response.status_code == 409
    assert engine.vision_mode is False
    # La désactivation reste toujours autorisée (nettoyage).
    assert client.post("/api/vision/mode", json={"enabled": False}).status_code == 200


def test_deleted_active_source_clears_timeline_and_reports_unavailable(
    client: TestClient, tmp_path: Path, monkeypatch, timeline: dict
) -> None:
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    monkeypatch.setattr(vision, "MEDIA_DIR", tmp_path)
    monkeypatch.setattr(vision, "_video_path", video)
    monkeypatch.setattr(vision, "_cache_path", video.with_suffix(".analysis.json"))
    monkeypatch.setattr(vision, "_timeline", _cache_for(video, timeline))

    assert client.get("/api/vision/timeline").status_code == 200

    video.unlink()

    response = client.get("/api/vision/timeline")
    assert response.status_code == 404
    body = response.json()
    assert body["status"] == "unavailable"
    assert body["source_unavailable"] == {"filename": "clip.mp4"}
    assert vision._timeline is None

    config = client.get("/api/vision/config").json()
    assert config["video"] is None
    assert config["videos"] == []
    assert config["source_unavailable"] == {"filename": "clip.mp4"}

    sync = client.post("/api/vision/sync", json={"t": 1.0})
    assert sync.status_code == 404
    assert sync.json()["source_unavailable"] == {"filename": "clip.mp4"}


def test_corrupted_source_config_is_ignored(
    client: TestClient, tmp_path: Path, monkeypatch
) -> None:
    (tmp_path / "clip.mp4").write_bytes(b"video")
    (tmp_path / "vision_source.json").write_text("[]", encoding="utf-8")
    monkeypatch.setattr(vision, "MEDIA_DIR", tmp_path)

    response = client.get("/api/vision/config")

    assert response.status_code == 200, response.text
    assert response.json()["video"] == {"filename": "clip.mp4"}
    assert response.json()["source_unavailable"] is None


def test_persisted_missing_source_is_reported_without_silent_fallback(
    client: TestClient, tmp_path: Path, monkeypatch
) -> None:
    (tmp_path / "other.mp4").write_bytes(b"video")
    (tmp_path / "vision_source.json").write_text(
        '{"video_filename": "gone.mp4"}', encoding="utf-8"
    )
    monkeypatch.setattr(vision, "MEDIA_DIR", tmp_path)

    config = client.get("/api/vision/config").json()
    assert config["video"] is None
    assert config["source_unavailable"] == {"filename": "gone.mp4"}
    assert [video["filename"] for video in config["videos"]] == ["other.mp4"]

    timeline = client.get("/api/vision/timeline")
    assert timeline.status_code == 404
    assert timeline.json()["source_unavailable"] == {"filename": "gone.mp4"}

    selected = client.post("/api/vision/config", json={"video_filename": "other.mp4"})
    assert selected.status_code == 200
    assert selected.json()["video"] == {"filename": "other.mp4"}
    assert selected.json()["source_unavailable"] is None


def test_config_rejects_unknown_or_traversal_source(client: TestClient, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(vision, "MEDIA_DIR", tmp_path)
    (tmp_path / "clip.mp4").write_bytes(b"video")

    assert client.post(
        "/api/vision/config", json={"video_filename": "missing.mp4"}
    ).status_code == 404
    assert client.post(
        "/api/vision/config", json={"video_filename": "../secret.mp4"}
    ).status_code == 404
    assert client.post(
        "/api/vision/config", json={"video_filename": "note.txt"}
    ).status_code == 404
