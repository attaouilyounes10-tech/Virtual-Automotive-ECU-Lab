"""Vision router: dashcam perception as the source of VCU/ADAS metrics.

La vidéo active est configurable (fichier de `media/`), analysée une fois puis
mise en cache à côté du fichier (`<stem>.analysis.json`). Le frontend envoie le
temps de lecture courant ; le backend applique l'image correspondante au VCU et
à l'ADAS, qui publient leurs trames CAN habituelles.
"""

from __future__ import annotations

import json
import sys
import threading
import time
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
# Au-delà, le fichier de progression est celui d'une CLI interrompue.
PROGRESS_TTL_S = 30.0
# Un échec reste affichable plus longtemps : le temps de lire la cause et de
# corriger, au lieu de revenir à un « analyse requise » sans explication.
PROGRESS_ERROR_TTL_S = 300.0

# Protège tous les globaux qui suivent. Le verrou n'est acquis qu'une fois
# par point d'entrée (routes, `_ensure`, `_job`) : les helpers qui
# documentent « appelant : `_lock` tenu » ne l'acquièrent jamais eux-mêmes.
_lock = threading.Lock()
_timeline: dict[str, Any] | None = None
# mtime du cache dont `_timeline` est issue : la CLI peut réécrire le fichier
# pendant que le serveur tourne.
_timeline_mtime: float | None = None
_video_path: Path | None = None
_cache_path: Path | None = None
_missing_source: str | None = None
_state: dict[str, Any] = {"status": "idle", "reason": None, "error": None}
# Le serveur n'analyse jamais : sans cache à jour, il répond qu'il faut lancer
# la CLI d'analyse hors serveur.
_ANALYSIS_REQUIRED = "analysis_required"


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
    global _video_path, _cache_path, _timeline, _timeline_mtime, _missing_source
    _video_path = None
    _cache_path = None
    _timeline = None
    _timeline_mtime = None
    _missing_source = missing
    _state.update(
        status="unavailable" if missing else "idle",
        reason=None,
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
            _state.update(status="idle", reason=None, error=None)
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
    global _video_path, _cache_path, _timeline, _timeline_mtime, _missing_source
    with _lock:
        _video_path = path
        _cache_path = path.with_suffix(".analysis.json") if path is not None else None
        _timeline = None
        _timeline_mtime = None
        _missing_source = None
        _state.update(status="idle", reason=None, error=None)


def _timeline_matches_source(data: Any) -> bool:
    """Vérifie que la timeline décrit la source active.

    Appelant : `_lock` tenu (`_load_cache` et `_ensure`).
    """
    if _video_path is None:
        return False
    return analyzer.cache_mismatch(data, _video_path) is None


def _cache_mtime() -> float | None:
    """mtime du cache actif, ou None s'il est absent/illisible."""
    try:
        return _cache_path.stat().st_mtime if _cache_path is not None else None
    except OSError:
        return None


def _timeline_is_current() -> bool:
    """La timeline décrit-elle encore la source et son cache ? (`_lock` tenu)

    Contrôle O(1) pour le chemin chaud (`/vision/sync` plusieurs fois par
    seconde) : la validité complète — noms, types et tri des trames — n'est
    vérifiée qu'une fois, au chargement (`_timeline_matches_source`), puis la
    timeline reste immuable. Reparcourir toutes les trames à chaque appel
    coûtait O(n) sur les longues vidéos, verrou tenu.

    La mtime est comparée à celle du fichier chargé : la CLI peut réécrire le
    cache d'une vidéo déjà en mémoire, et le serveur doit alors le recharger
    plutôt que de servir l'ancienne analyse.
    """
    if _timeline is None or _video_path is None:
        return False
    video = _timeline.get("video")
    if not isinstance(video, dict) or video.get("filename") != _video_path.name:
        return False
    # La vidéo peut aussi être remplacée sans que le cache bouge : un `stat`
    # de plus sur le chemin chaud reste O(1) et évite de servir une analyse
    # d'une autre vidéo.
    identity = analyzer.video_identity(_video_path)
    if identity is None or (
        video.get("size_bytes"), video.get("mtime_ns")
    ) != (identity["size_bytes"], identity["mtime_ns"]):
        return False
    return _cache_mtime() == _timeline_mtime


def _load_cache() -> bool:
    """Charge le cache de la source active, sinon signale l'analyse requise.

    Chaque échec laisse `_state` sur `analysis_required` : aucun chemin ne
    démarre d'analyse, c'est la CLI qui produit le cache.
    """
    global _timeline, _timeline_mtime
    with _lock:
        if _timeline is not None:
            return True
        if _cache_path is None or not _cache_path.exists():
            # Aucun fichier du tout : la CLI doit produire l'analyse.
            _state.update(status=_ANALYSIS_REQUIRED, reason="missing", error=None)
            return False
        cache_path = _cache_path
        # mtime avant lecture : si le fichier est réécrit entre-temps, la
        # timeline chargée sera vue comme périmée et rechargée.
        cache_mtime = _cache_mtime()
        video_name = _video_path.name if _video_path is not None else None

    assert cache_path is not None
    try:
        # Lecture et parse hors verrou : un cache de longue vidéo est
        # volumineux et bloquerait les autres routes pendant plusieurs
        # dizaines de millisecondes.
        data = json.loads(cache_path.read_text(encoding="utf-8"))
    except Exception as error:  # cache corrompu : la CLI doit le réécrire
        with _lock:
            _state.update(
                status=_ANALYSIS_REQUIRED, reason="unreadable", error=str(error)
            )
        return False

    with _lock:
        if _timeline is not None:
            return True
        # La source a pu changer pendant la lecture : ce cache n'est alors
        # plus celui de la vidéo active.
        if _video_path is None or _video_path.name != video_name:
            _state.update(
                status=_ANALYSIS_REQUIRED, reason="source_changed", error=None
            )
            return False
        # Cache inutilisable : autre source, vidéo remplacée depuis l'analyse,
        # ancien format, trames incohérentes ou réglages de perception changés.
        # Le motif part au frontend, qui adapte son message.
        reason = analyzer.cache_mismatch(data, _video_path)
        if reason is None and data.get("config_fingerprint") != (
            analyzer.analysis_fingerprint()
        ):
            reason = "config_changed"
        if reason is not None:
            _state.update(status=_ANALYSIS_REQUIRED, reason=reason, error=None)
            return False
        _timeline = data
        _timeline_mtime = cache_mtime
        _state.update(status="ready", reason=None, error=None)
        return True


def _release_vision() -> None:
    """Sans analyse utilisable, le véhicule repasse sur la physique normale.

    `enable_vision_mode(False)` restaure la consigne du scénario et efface
    l'état ADAS issu de la vidéo (FCW, distance, TTC) ; sans cela la dernière
    trame appliquée continuait à piloter le véhicule alors que le cache qui la
    justifiait n'existe plus. Idempotent, donc appelable à chaque requête.
    """
    get_simulation_engine().enable_vision_mode(False)


def _ensure() -> None:
    """Résout la source et charge son cache ; n'analyse jamais.

    Le verrou est acquis séparément par chaque étape, et non tenu sur
    l'ensemble de l'appel : la résolution de la source et la lecture du cache
    ne verrouillent pas les deux d'un seul tenant. Sans cache utilisable,
    `_load_cache` laisse l'état sur `analysis_required` et la vision est
    relâchée.
    """
    global _timeline
    _ensure_source()
    with _lock:
        if (
            _missing_source is None
            and _timeline is not None
            and _timeline_is_current()
        ):
            return
        _timeline = None
    if _missing_source is None:
        _load_cache()
    with _lock:
        ready = _timeline is not None
    if not ready:
        _release_vision()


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


def analysis_command(video: Path | None) -> str | None:
    """Commande CLI qui produit le cache de `video`, ou None sans source."""
    if video is None:
        return None
    return f'"{sys.executable}" -m backend.app.vision.cli "{video}"'


def _analysis_payload() -> dict[str, Any]:
    """Réponse quand aucun cache utilisable n'existe pour la source active."""
    with _lock:
        video = _video_path
        error = _state["error"]
        return {
            "status": _ANALYSIS_REQUIRED,
            "reason": _state.get("reason"),
            "error": error,
            "filename": video.name if video is not None else None,
            "command": analysis_command(video),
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
        with _lock:
            command = analysis_command(_video_path)
        raise HTTPException(
            status_code=409,
            detail=(
                "Aucune analyse vidéo prête : lancez la commande "
                f"{command} puis réessayez."
            ),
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
        return JSONResponse(status_code=202, content=_analysis_payload())

    frames = timeline.get("frames") or []
    if not frames:
        return JSONResponse(
            status_code=202,
            content={**_analysis_payload(), "error": "Timeline vide."},
        )

    frame = _nearest_frame(frames, request.t)
    if frame is None:
        return JSONResponse(
            status_code=202,
            content={**_analysis_payload(), "error": "Timeline vide."},
        )
    engine.enable_vision_mode(True)
    applied = engine.apply_vision_frame(frame)
    return {
        "vision_mode": engine.vision_mode,
        "applied_t": applied["t"],
        "speed_kmh": applied["speed_kmh"],
        "speed_valid": applied["speed_valid"],
        "speed_held": applied["speed_held"],
        "lead_distance_m": applied["lead_distance_m"],
        "risk": applied["risk"],
        "fcw": applied["fcw"],
        "aeb": applied["aeb"],
    }


@router.get("/vision/timeline")
def vision_timeline():
    """Timeline de la source active, ou 202 + commande CLI sans cache.

    La réponse porte la mtime du cache qui l'a produite : le frontend la
    compare à `/vision/cache` pour repérer une réanalyse hors serveur.
    """
    _ensure()
    missing, timeline = _state_snapshot()
    if missing is not None:
        return JSONResponse(status_code=404, content=_unavailable_payload())
    if timeline is None:
        return JSONResponse(status_code=202, content=_analysis_payload())
    with _lock:
        mtime = _timeline_mtime
    return {**timeline, "cache_mtime": mtime}


def _analysis_progress() -> dict[str, Any] | None:
    """Progression publiée par une CLI en cours, si son fichier est récent.

    Le fichier d'état survit à une interruption : au-delà de `PROGRESS_TTL_S`
    il est ignoré, sinon le panneau garderait une barre figée sur une analyse
    qui n'a jamais abouti.
    """
    if _cache_path is None:
        return None
    path = analyzer.progress_path_for(_cache_path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    try:
        progress = float(data["progress"])
        updated = float(data["updated"])
    except (KeyError, TypeError, ValueError):
        return None
    error = data.get("error")
    if not isinstance(error, str) or not error.strip():
        error = None
    stage = data.get("stage")
    # Une étape non textuelle ou inconnue est ignorée ; « failed » n'est pas
    # une étape : l'échec est porté par `error`, et l'analyse n'a plus cours.
    # (Tester une valeur non hachable lèverait TypeError à chaque sonde.)
    if error is not None or not isinstance(stage, str) or stage not in analyzer.ANALYSIS_STAGES:
        stage = None
    ttl = PROGRESS_ERROR_TTL_S if error is not None else PROGRESS_TTL_S
    if not 0.0 <= progress <= 1.0 or time.time() - updated > ttl:
        return None
    payload: dict[str, Any] = {"progress": progress}
    if stage is not None:
        payload["stage"] = stage
    if error is not None:
        payload["error"] = error
    return payload


@router.get("/vision/cache")
def vision_cache_state() -> dict[str, Any]:
    """Version du cache actif et progression d'une analyse CLI en cours.

    Réponse minuscule (pas la timeline) que le panneau dashcam sonde pendant
    la lecture : si la mtime diffère de celle de la timeline affichée, il
    redemande la timeline complète. `analysis` n'apparaît que lorsqu'une CLI
    travaille sur la source active.
    """
    _ensure()
    payload: dict[str, Any] = {"mtime": _cache_mtime()}
    progress = _analysis_progress()
    if progress is not None:
        payload["analysis"] = progress
    return payload


@router.post("/vision/analyze", response_model=None)
def vision_reanalyze() -> dict[str, Any] | JSONResponse:
    """Invalide le cache de la source active et renvoie la commande CLI.

    Le serveur n'analyse plus lui-même : supprimer le cache force la CLI à le
    réécrire, et le frontend recharge dès qu'il existe.
    """
    global _timeline
    _ensure_source()
    missing, _ = _state_snapshot()
    if missing is not None:
        return JSONResponse(status_code=404, content=_unavailable_payload())
    with _lock:
        _timeline = None
        if _cache_path is not None:
            _cache_path.unlink(missing_ok=True)
        _state.update(status=_ANALYSIS_REQUIRED, reason="missing", error=None)
    return _analysis_payload()
