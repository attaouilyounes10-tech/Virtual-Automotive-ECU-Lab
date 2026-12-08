"""Analyse d'une vidéo dashcam hors du processus serveur.

L'API analyse elle-même une vidéo dépourvue de cache : cinq minutes de YOLO
dans le processus FastAPI monopolisent le CPU et les autres routes répondent
avec peine. Ce point d'entrée fait exactement le même travail dans un
processus séparé et écrit le cache que le serveur chargera ensuite.

Le cache est toujours recalculé, même s'il existe déjà : c'est le sens d'un
lancement explicite (par exemple après avoir changé un seuil de perception).

    python -m backend.app.vision.cli media/nuit-f36634a83a.mp4
    python -m backend.app.vision.cli nuit-f36634a83a.mp4 --media-dir media
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Callable, Sequence, TextIO

from . import analyzer

PROJECT_ROOT = Path(__file__).resolve().parents[3]
MEDIA_DIR = PROJECT_ROOT / "media"
CACHE_SUFFIX = ".analysis.json"
# Mêmes extensions que le routeur média, pour ne pas tenter d'analyser autre chose.
VIDEO_SUFFIXES = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v"}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m backend.app.vision.cli",
        description="Analyse une vidéo dashcam et écrit son cache d'analyse.",
    )
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument(
        "video",
        nargs="?",
        help="Chemin de la vidéo, ou nom de fichier cherché dans le dossier media/.",
    )
    target.add_argument(
        "--all",
        dest="all_videos",
        action="store_true",
        help=(
            "Réanalyse toutes les vidéos du dossier dont le cache manque, "
            "ne décrit plus la vidéo ou vient d'un ancien format."
        ),
    )
    parser.add_argument(
        "--media-dir",
        type=Path,
        default=MEDIA_DIR,
        help=f"Dossier où chercher un nom de fichier seul (défaut : {MEDIA_DIR}).",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="N'affiche pas la progression de l'analyse.",
    )
    return parser


def resolve_video(raw: str, media_dir: Path) -> Path:
    """Chemin de la vidéo : tel quel s'il existe, sinon relatif à `media_dir`."""
    path = Path(raw)
    if path.is_file():
        return path
    candidate = media_dir / raw
    return candidate if candidate.is_file() else path


def cache_path_for(video: Path) -> Path:
    """Cache écrit à côté de la vidéo, celui que le routeur vision recharge."""
    return video.with_suffix(CACHE_SUFFIX)


def progress_printer(stream: TextIO) -> Callable[[float], None]:
    """Affiche la progression en pourcentage, sans inonder le terminal."""
    last = -1

    def report(value: float) -> None:
        nonlocal last
        percent = min(100, int(value * 100))
        if percent != last:
            last = percent
            stream.write(f"\r  {percent:3d}%")
            stream.flush()

    return report


def summarize(timeline: dict[str, Any], video: Path, cache: Path) -> str:
    """Résumé lisible : trames, durée et répartition des niveaux de risque."""
    frames = timeline.get("frames", [])
    counts = collections.Counter(frame.get("risk", 0) for frame in frames)
    risks = ", ".join(f"{level}×{counts[level]}" for level in sorted(counts))
    duration = timeline.get("video", {}).get("duration_s", 0.0)
    return (
        f"{video.name} : {len(frames)} trames analysées sur {duration:.1f} s\n"
        f"risques : {risks or 'aucun'}\n"
        f"cache écrit : {cache}"
    )


def cache_is_current(video: Path) -> bool:
    """Le cache voisin décrit-il encore cette vidéo et les réglages actuels ?"""
    try:
        data = json.loads(cache_path_for(video).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if analyzer.cache_mismatch(data, video) is not None:
        return False
    return data.get("config_fingerprint") == analyzer.analysis_fingerprint()


def progress_tracker(path: Path) -> Callable[[float], None]:
    """Publie l'avancement de l'analyse pour le panneau dashcam.

    Fichier d'état lu par `/api/vision/cache` : il est écrit à chaque
    pourcentage et supprimé à la fin de l'analyse. Un fichier trop ancien est
    ignoré par le routeur (analyse interrompue).
    """
    started = time.time()
    last = -1

    def report(value: float) -> None:
        nonlocal last
        percent = min(100, int(value * 100))
        if percent == last:
            return
        last = percent
        payload = {
            "progress": round(min(1.0, max(0.0, value)), 4),
            "started": started,
            "updated": time.time(),
            "pid": os.getpid(),
        }
        try:
            analyzer.write_cache_atomic(path, json.dumps(payload))
        except OSError:
            pass  # le suivi ne doit jamais faire échouer l'analyse

    return report


def analyze_video(video: Path, report: Callable[[float], None] | None) -> bool:
    """Analyse une vidéo et écrit son cache ; False si l'analyse a échoué."""
    cache = cache_path_for(video)
    progress_path = analyzer.progress_path_for(cache)
    trackers = [progress_tracker(progress_path)]
    if report is not None:
        trackers.append(report)

    def publish(value: float) -> None:
        for tracker in trackers:
            tracker(value)

    if report is not None:
        print(f"Analyse de {video.name}…", file=sys.stderr)

    try:
        timeline = analyzer.analyze(video, cache, progress_cb=publish)
    except Exception as error:  # modèle manquant, vidéo illisible, etc.
        if report is not None:
            print(file=sys.stderr)  # termine la ligne de progression
        print(f"Échec de l'analyse : {error}", file=sys.stderr)
        return False
    finally:
        progress_path.unlink(missing_ok=True)
    if report is not None:
        print(file=sys.stderr)

    print(summarize(timeline, video, cache))
    return True


def analyze_all(media_dir: Path, report: Callable[[float], None] | None) -> int:
    """Régénère les caches manquants ou périmés du dossier, et eux seuls."""
    try:
        videos = sorted(
            path
            for path in media_dir.iterdir()
            if path.is_file() and path.suffix.lower() in VIDEO_SUFFIXES
        )
    except OSError as error:
        print(f"Dossier illisible : {error}", file=sys.stderr)
        return 1
    if not videos:
        print(f"Aucune vidéo dans {media_dir}.", file=sys.stderr)
        return 1

    analyzed = 0
    failed = 0
    for video in videos:
        if cache_is_current(video):
            print(f"{video.name} : cache à jour")
            continue
        analyzed += 1
        if not analyze_video(video, report):
            failed += 1

    print(f"{analyzed} vidéo(s) réanalysée(s), {failed} échec(s)")
    return 1 if failed else 0


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    report = None if args.quiet else progress_printer(sys.stderr)

    if args.all_videos:
        return analyze_all(args.media_dir, report)

    video = resolve_video(args.video, args.media_dir)
    if not video.is_file():
        print(f"Vidéo introuvable : {video}", file=sys.stderr)
        return 1
    return 0 if analyze_video(video, report) else 1


if __name__ == "__main__":
    raise SystemExit(main())
