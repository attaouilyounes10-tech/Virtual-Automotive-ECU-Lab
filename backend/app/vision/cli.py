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
import sys
from pathlib import Path
from typing import Any, Callable, Sequence, TextIO

from . import analyzer

PROJECT_ROOT = Path(__file__).resolve().parents[3]
MEDIA_DIR = PROJECT_ROOT / "media"
CACHE_SUFFIX = ".analysis.json"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m backend.app.vision.cli",
        description="Analyse une vidéo dashcam et écrit son cache d'analyse.",
    )
    parser.add_argument(
        "video",
        help="Chemin de la vidéo, ou nom de fichier cherché dans le dossier media/.",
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


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    video = resolve_video(args.video, args.media_dir)
    if not video.is_file():
        print(f"Vidéo introuvable : {video}", file=sys.stderr)
        return 1

    cache = cache_path_for(video)
    report = None if args.quiet else progress_printer(sys.stderr)
    if report is not None:
        print(f"Analyse de {video.name}…", file=sys.stderr)

    try:
        timeline = analyzer.analyze(video, cache, progress_cb=report)
    except Exception as error:  # modèle manquant, vidéo illisible, etc.
        if report is not None:
            print(file=sys.stderr)  # termine la ligne de progression
        print(f"Échec de l'analyse : {error}", file=sys.stderr)
        return 1
    if report is not None:
        print(file=sys.stderr)

    print(summarize(timeline, video, cache))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
