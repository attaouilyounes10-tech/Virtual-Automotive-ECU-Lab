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
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Sequence, TextIO

from . import analyzer

PROJECT_ROOT = Path(__file__).resolve().parents[3]
MEDIA_DIR = PROJECT_ROOT / "media"
CACHE_SUFFIX = ".analysis.json"
# Mêmes extensions que le routeur média, pour ne pas tenter d'analyser autre chose.
VIDEO_SUFFIXES = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v"}
# Le routeur ignore un état plus vieux que 30 s : sans battement, la barre
# disparaîtrait pendant le chargement du modèle ou l'estimation de vitesse.
HEARTBEAT_S = 5.0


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


class ProgressPublisher:
    """État d'analyse publié pour le panneau dashcam.

    Le fichier est réécrit à chaque nouveau pourcentage, mais aussi par un
    battement à intervalle fixe : charger le modèle ou estimer la vitesse
    dure longtemps sans faire bouger le pourcentage, et le routeur ignore un
    état de plus de trente secondes. Une analyse réussie efface le fichier ;
    un échec le laisse en place avec son motif, pour que le panneau puisse
    l'afficher au lieu de revenir à « analyse requise » sans explication.
    """

    def __init__(
        self,
        path: Path,
        *,
        interval: float = HEARTBEAT_S,
        now: Callable[[], float] = time.time,
    ) -> None:
        self.path = path
        self.interval = interval
        self._now = now
        self._lock = threading.Lock()
        self._progress = 0.0
        self._stage = analyzer.ANALYSIS_STAGES[0]
        self._error: str | None = None
        self._last_percent = -1
        self._closed = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        """Publie l'état initial puis démarre le battement indépendant."""
        self.heartbeat()
        self._thread = threading.Thread(
            target=self._beat, name="vision-progress", daemon=True
        )
        self._thread.start()

    def _beat(self) -> None:
        while not self._stop.wait(self.interval):
            self.heartbeat()

    def stage(self, name: str) -> None:
        """Publie l'étape courante, même sans nouveau pourcentage."""
        with self._lock:
            if self._closed or name == self._stage:
                return
            self._stage = name
            self._publish_locked()

    def report(self, value: float) -> None:
        """Publie la progression ; le battement s'occupe des paliers lents."""
        percent = min(100, int(value * 100))
        with self._lock:
            if self._closed:
                return
            self._progress = round(min(1.0, max(0.0, value)), 4)
            if percent == self._last_percent:
                return
            self._last_percent = percent
            self._publish_locked()

    def fail(self, message: str) -> None:
        """Publie l'échec : le fichier reste lisible après la fin du processus."""
        with self._lock:
            if self._closed:
                return
            self._stage = analyzer.FAILED_STAGE
            self._error = message
            self._publish_locked()

    def heartbeat(self) -> None:
        """Rafraîchit `updated` sans rien changer d'autre."""
        with self._lock:
            if not self._closed:
                self._publish_locked()

    def close(self) -> None:
        """Arrête le battement et efface l'état d'une analyse réussie."""
        self._stop.set()
        if self._thread is not None:
            # `_stop.wait` se réveille immédiatement : pas besoin d'attendre
            # tout un intervalle de battement.
            self._thread.join(timeout=1.0)
        with self._lock:
            if self._closed:
                return
            self._closed = True
            if self._error is not None:
                return
            try:
                self.path.unlink(missing_ok=True)
            except OSError:
                pass

    def _publish_locked(self) -> None:
        payload: dict[str, Any] = {
            "progress": self._progress,
            "stage": self._stage,
            "updated": self._now(),
        }
        if self._error is not None:
            payload["error"] = self._error
        try:
            analyzer.write_cache_atomic(self.path, json.dumps(payload))
        except OSError:
            pass  # le suivi ne doit jamais faire échouer l'analyse


def analyze_video(video: Path, report: Callable[[float], None] | None) -> bool:
    """Analyse une vidéo et écrit son cache ; False si l'analyse a échoué."""
    cache = cache_path_for(video)
    publisher = ProgressPublisher(analyzer.progress_path_for(cache))
    publisher.start()

    if report is not None:
        print(f"Analyse de {video.name}…", file=sys.stderr)

    try:
        timeline = analyzer.analyze(
            video,
            cache,
            progress_cb=publisher.report,
            stage_cb=publisher.stage,
        )
    except Exception as error:  # modèle manquant, vidéo illisible, etc.
        publisher.fail(str(error))
        if report is not None:
            print(file=sys.stderr)  # termine la ligne de progression
        print(f"Échec de l'analyse : {error}", file=sys.stderr)
        return False
    finally:
        publisher.close()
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
