"""Vision router: dashcam perception as the source of VCU/ADAS metrics.

La vidéo active est configurable (fichier de `media/`), analysée une fois puis
mise en cache à côté du fichier (`<stem>.analysis.json`). Le frontend envoie le
temps de lecture courant ; le backend applique l'image correspondante au VCU et
à l'ADAS, qui publient leurs trames CAN habituelles.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ..api.dependencies import get_simulation_engine
from ..simulation.simulation import SimulationEngine
from ..vision import analyzer
from .media import ALLOWED_EXTENSIONS, video_files

router = APIRouter()

PROJECT_ROOT = Path(__file__).resolve().parents[3]
MEDIA_DIR = PROJECT_ROOT / "media"
DEFAULT_VIDEO_NAME = "test.mp4"
SOURCE_CONFIG_NAME = "vision_source.json"

# Protège tous les globaux qui suivent. Le verrou n'est acquis qu'une fois
# par point d'entrée (routes, `_ensure`, `_job`) : les helpers qui
# documentent « appelant : `_lock` tenu » ne l'acquièrent jamais eux-mêmes.
_lock = threading.Lock()
_timeline: dict[str, Any] | None = None
_video_path: Path | None = None
_cache_path: Path | None = None
_missing_source: str | None = None
_generation = 0
_state: dict[str, Any] = {"status": "idle", "progress": 0, "error": None}


class VisionSyncRequest(BaseModel):
    """Temps de lecture courant de la vidéo, en secondes."""

    t: float = Field(..., ge=0, le=24 * 3600)


class VisionModeRequest(BaseModel):
    enabled: bool


class VisionSourceRequest(BaseModel):
    video_filename: str = Field(..., min_length=1, max_length=255)


def _source_config_path() -> Path:
    return MEDIA_DIR / SOURCE_CONFIG_NAME


def _saved_video_name() -> str | None:
    """Nom persisté de la dernière source, ou None si absent/illisible."""
    try:
        saved = json.loads(_source_config_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(saved, dict):
        return None
    raw_name = saved.get("video_filename")
    name = str(raw_name).strip() if raw_name is not None else ""
    return name or None


def _valid_video(name: str) -> Path | None:
    """Chemin sûr d'une vidéo existante de `media/`, sinon None."""
    if not name or Path(name).name != name:
        return None
    candidate = MEDIA_DIR / name
    if candidate.suffix.lower() not in ALLOWED_EXTENSIONS or not candidate.is_file():
        return None
    return candidate


def _clear_source(missing: str | None) -> None:
    """Vide une source devenue indisponible et invalide l'analyse en cours.

    L'appelant doit tenir `_lock` (`_ensure_source` est le seul appelant).
    """
    global _video_path, _cache_path, _timeline, _generation, _missing_source
    _video_path = None
    _cache_path = None
    _timeline = None
    _missing_source = missing
    _generation += 1
    _state.update(
        status="unavailable" if missing else "idle",
        progress=0,
        error=f"La vidéo source « {missing} » n'existe plus." if missing else None,
    )


def _ensure_source() -> None:
    """Résout et revalide la source active à chaque lecture.

    Un fichier supprimé ne doit jamais laisser en mémoire une timeline pointant
    vers une URL 404 : la source est vidée et signalée comme indisponible.
    """
    global _video_path, _cache_path, _missing_source

    with _lock:
        if _video_path is not None:
            if _video_path.is_file():
                return
            _clear_source(_video_path.name)
            return

        if _missing_source is not None:
            # Le fichier peut avoir été restauré entre deux requêtes.
            restored = _valid_video(_missing_source)
            if restored is None:
                return
            _video_path = restored
            _cache_path = restored.with_suffix(".analysis.json")
            _missing_source = None
            _state.update(status="idle", progress=0, error=None)
            return

        saved = _saved_video_name()
        if saved is not None:
            selected = _valid_video(saved)
            if selected is None:
                # La source référencée a été supprimée : ne pas basculer en silence
                # sur une autre vidéo, le frontend doit afficher l'état explicite.
                _clear_source(saved)
                return
        else:
            default = MEDIA_DIR / DEFAULT_VIDEO_NAME
            videos = video_files(MEDIA_DIR)
            selected = default if default.is_file() else (videos[0] if videos else None)
            if selected is None:
                return

        _video_path = selected
        _cache_path = selected.with_suffix(".analysis.json")


def _set_video(path: Path | None) -> None:
    """Change la source active et invalide la timeline en mémoire."""
    global _video_path, _cache_path, _timeline, _generation, _missing_source
    with _lock:
        _video_path = path
        _cache_path = path.with_suffix(".analysis.json") if path is not None else None
        _timeline = None
        _missing_source = None
        _generation += 1
        _state.update(status="idle", progress=0, error=None)


def _cache_is_fresh() -> bool:
    """Cache plus récent que la source (appelant : `_lock` tenu)."""
    try:
        return (
            _cache_path is not None
            and _video_path is not None
            and _cache_path.exists()
            and _cache_path.stat().st_mtime >= _video_path.stat().st_mtime
        )
    except OSError:
        # Fichier supprimé entre la vérification et le stat.
        return False


def _timeline_matches_source(data: Any) -> bool:
    """Vérifie que la timeline décrit la source active.

    Appelant : `_lock` tenu (`_load_cache` et `_ensure`).
    """
    if _video_path is None or not isinstance(data, dict):
        return False
    video = data.get("video")
    frames = data.get("frames")
    if not (
        isinstance(video, dict)
        and isinstance(frames, list)
        and video.get("filename") == _video_path.name
        and isinstance(video.get("url"), str)
    ):
        return False
    # La recherche binaire de trame suppose une timeline triée : un cache
    # incohérent doit être réanalysé plutôt que servir une mauvaise image.
    try:
        times = [float(frame["t"]) for frame in frames]
    except (KeyError, TypeError, ValueError):
        return False
    return all(before <= after for before, after in zip(times, times[1:]))


def _timeline_is_current() -> bool:
    """La timeline décrit-elle la source active ? (appelant : `_lock` tenu)

    Contrôle O(1) pour le chemin chaud (`/vision/sync` plusieurs fois par
    seconde) : la validité complète — noms, types et tri des trames — n'est
    vérifiée qu'une fois, au chargement (`_timeline_matches_source`), puis la
    timeline reste immuable. Reparcourir toutes les trames à chaque appel
    coûtait O(n) sur les longues vidéos, verrou tenu.
    """
    if _timeline is None or _video_path is None:
        return False
    video = _timeline.get("video")
    return isinstance(video, dict) and video.get("filename") == _video_path.name


def _load_cache() -> bool:
    global _timeline
    with _lock:
        if _timeline is not None:
            return True
        if not _cache_is_fresh():
            return False
        cache_path = _cache_path
        video_name = _video_path.name if _video_path is not None else None

    assert cache_path is not None
    try:
        # Lecture et parse hors verrou : un cache de longue vidéo est
        # volumineux et bloquerait les autres routes pendant plusieurs
        # dizaines de millisecondes.
        data = json.loads(cache_path.read_text(encoding="utf-8"))
    except Exception as error:  # cache corrompu : on relancera l'analyse
        with _lock:
            _state.update(status="error", error=str(error))
        return False

    with _lock:
        if _timeline is not None:
            return True
        # La source a pu changer pendant la lecture : ce cache n'est alors
        # plus celui de la vidéo active.
        if _video_path is None or _video_path.name != video_name:
            return False
        if not _timeline_matches_source(data):
            # Cache d'une autre source (même racine, autre extension) : on réanalyse.
            _state.update(status="idle", progress=0, error=None)
            return False
        if data.get("config_fingerprint") != analyzer.analysis_fingerprint():
            # Réglages de perception modifiés depuis l'analyse (seuils de
            # risque, modèle, géométrie) : la timeline ne reflète plus la
            # configuration courante, on réanalyse.
            _state.update(status="idle", progress=0, error=None)
            return False
        _timeline = data
        _state.update(status="ready", progress=100, error=None)
        return True


def _job(video_path: Path, cache_path: Path, generation: int) -> None:
    global _timeline
    try:
        def progress(value: float) -> None:
            # Une analyse remplacée ne doit pas écraser la progression de la
            # nouvelle source.
            with _lock:
                if generation != _generation:
                    return
                _state.update(status="running", progress=int(value * 95))

        # Le cache est propre à cette vidéo : l'écrire reste correct même si la
        # source a changé entre-temps. Seule la timeline en mémoire est ignorée.
        data = analyzer.analyze(video_path, cache_path, progress_cb=progress)
        with _lock:
            if generation != _generation:
                return
            _timeline = data
            _state.update(status="ready", progress=100, error=None)
    except Exception as error:
        with _lock:
            if generation == _generation:
                _state.update(status="error", error=str(error))


def _start() -> None:
    global _generation
    with _lock:
        if _timeline is not None or _state["status"] in ("running", "downloading_model"):
            return
        if _video_path is None or _cache_path is None:
            _state.update(status="error", error="Aucune vidéo disponible.")
            return
        _state.update(status="running", progress=0, error=None)
        if not analyzer.DEFAULT_MODEL.exists():
            _state.update(status="downloading_model", progress=0)
        _generation += 1
        threading.Thread(
            target=_job,
            args=(_video_path, _cache_path, _generation),
            daemon=True,
        ).start()


def _ensure() -> None:
    """Résout la source, charge son cache ou lance l'analyse manquante.

    Le verrou est acquis séparément par chaque étape, et non tenu sur
    l'ensemble de l'appel : la résolution de la source, la lecture du cache
    et le démarrage ne verrouillent pas les trois d'un seul tenant.
    """
    global _timeline
    _ensure_source()
    with _lock:
        if _missing_source is not None:
            return
        if _timeline is not None:
            if _timeline_is_current():
                return
            _timeline = None
    if _load_cache():
        return
    _start()


def _config_payload() -> dict[str, Any]:
    with _lock:
        return {
            "video": {"filename": _video_path.name} if _video_path is not None else None,
            "videos": [{"filename": path.name} for path in video_files(MEDIA_DIR)],
            "model": {"ready": analyzer.DEFAULT_MODEL.exists()},
            "source_unavailable": (
                {"filename": _missing_source} if _missing_source is not None else None
            ),
        }


def _pending_payload() -> dict[str, Any]:
    with _lock:
        return {
            "status": _state["status"],
            "progress": _state["progress"],
            "error": _state["error"],
        }


def _nearest_frame(frames: list[dict[str, Any]], target: float) -> dict[str, Any] | None:
    """Trame la plus proche de `target` par recherche binaire.

    La timeline est triée par temps ; un scan complet à chaque synchronisation
    (plusieurs fois par seconde) coûterait O(n) sur les longues vidéos. En cas
    d'égalité, la trame antérieure est retenue, comme `min()` auparavant.
    """
    if not frames:
        return None
    low, high = 0, len(frames) - 1
    while low < high:
        mid = (low + high) // 2
        if float(frames[mid].get("t", 0.0)) < target:
            low = mid + 1
        else:
            high = mid
    after = frames[low]
    if low == 0:
        return after
    before = frames[low - 1]
    after_delta = abs(float(after.get("t", 0.0)) - target)
    before_delta = abs(target - float(before.get("t", 0.0)))
    return after if after_delta < before_delta else before


def _unavailable_payload() -> dict[str, Any]:
    with _lock:
        name = _missing_source or ""
        return {
            "status": "unavailable",
            "progress": 0,
            "error": f"La vidéo source « {name} » n'existe plus.",
            "source_unavailable": {"filename": name},
        }


def _state_snapshot() -> tuple[str | None, dict[str, Any] | None]:
    """Copie sous verrou de la source manquante et de la timeline active."""
    with _lock:
        return _missing_source, _timeline


@router.get("/vision/config")
def vision_config() -> dict[str, Any]:
    """Source active, vidéos disponibles et état du modèle."""
    _ensure_source()
    return _config_payload()


@router.post("/vision/config")
def vision_select_source(request: VisionSourceRequest) -> dict[str, Any]:
    """Sélectionne une vidéo déjà présente dans `media/` comme source vision."""
    name = request.video_filename.strip()
    if (
        not name
        or Path(name).name != name
        or Path(name).suffix.lower() not in ALLOWED_EXTENSIONS
    ):
        raise HTTPException(status_code=404, detail="Vidéo introuvable.")

    path = (MEDIA_DIR / name).resolve()
    try:
        path.relative_to(MEDIA_DIR.resolve())
    except ValueError:
        raise HTTPException(status_code=404, detail="Vidéo introuvable.")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Vidéo introuvable.")

    with _lock:
        changed = _video_path is None or path != _video_path
    if changed:
        _set_video(path)
        try:
            _source_config_path().write_text(
                json.dumps({"video_filename": path.name}), encoding="utf-8"
            )
        except OSError:
            pass

    _ensure()
    return _config_payload()


@router.post("/vision/mode")
def vision_set_mode(
    request: VisionModeRequest,
    engine: SimulationEngine = Depends(get_simulation_engine),
) -> dict[str, Any]:
    """Active/désactive le pilotage VCU/ADAS par la perception vidéo.

    L'activation exige une timeline prête : sans elle, la physique resterait
    figée sur aucune image. La désactivation reste toujours possible pour
    libérer le moteur.
    """
    _ensure_source()
    missing, timeline = _state_snapshot()
    if request.enabled and (missing is not None or timeline is None):
        raise HTTPException(
            status_code=409,
            detail="Aucune analyse vidéo prête : impossible d'activer le mode vision.",
        )
    engine.enable_vision_mode(request.enabled)
    return {"vision_mode": engine.vision_mode}


@router.post("/vision/sync")
def vision_sync(
    request: VisionSyncRequest,
    engine: SimulationEngine = Depends(get_simulation_engine),
):
    """Applique l'image vidéo la plus proche de `t` au VCU et à l'ADAS."""
    _ensure()
    missing, timeline = _state_snapshot()
    if missing is not None:
        return JSONResponse(status_code=404, content=_unavailable_payload())
    if timeline is None:
        return JSONResponse(status_code=202, content=_pending_payload())

    frames = timeline.get("frames") or []
    if not frames:
        return JSONResponse(
            status_code=202,
            content={**_pending_payload(), "error": "Timeline vide."},
        )

    frame = _nearest_frame(frames, request.t)
    if frame is None:
        return JSONResponse(
            status_code=202,
            content={**_pending_payload(), "error": "Timeline vide."},
        )
    engine.enable_vision_mode(True)
    applied = engine.apply_vision_frame(frame)
    return {
        "vision_mode": engine.vision_mode,
        "applied_t": applied["t"],
        "speed_kmh": applied["speed_kmh"],
        "lead_distance_m": applied["lead_distance_m"],
        "risk": applied["risk"],
        "fcw": applied["fcw"],
        "aeb": applied["aeb"],
    }


@router.get("/vision/timeline")
def vision_timeline():
    """Timeline complète de la source active, ou 202 pendant l'analyse."""
    _ensure()
    missing, timeline = _state_snapshot()
    if missing is not None:
        return JSONResponse(status_code=404, content=_unavailable_payload())
    if timeline is None:
        return JSONResponse(status_code=202, content=_pending_payload())
    return timeline


@router.post("/vision/analyze", response_model=None)
def vision_reanalyze() -> dict[str, bool] | JSONResponse:
    """Force une nouvelle analyse de la source active."""
    global _timeline
    _ensure_source()
    missing, _ = _state_snapshot()
    if missing is not None:
        return JSONResponse(status_code=404, content=_unavailable_payload())
    with _lock:
        _timeline = None
        if _cache_path is not None:
            _cache_path.unlink(missing_ok=True)
        _state.update(status="idle", progress=0, error=None)
    _start()
    return {"started": True}
