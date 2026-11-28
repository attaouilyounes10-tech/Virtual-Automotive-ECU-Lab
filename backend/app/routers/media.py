"""Dashcam media router: upload, list and stream local video files.

Les vidéos sont stockées dans `media/` à la racine du projet. Aucune analyse
d'image n'est faite ici : ce routeur ne fait que persister et servir le fichier.
"""

from __future__ import annotations

import mimetypes
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse

router = APIRouter()

PROJECT_ROOT = Path(__file__).resolve().parents[3]
MEDIA_DIR = PROJECT_ROOT / "media"

ALLOWED_EXTENSIONS = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v"}
MAX_UPLOAD_BYTES = 512 * 1024 * 1024  # 512 Mio
CHUNK_SIZE = 1024 * 1024  # 1 Mio

_UNSAFE_CHARS = re.compile(r"[^A-Za-z0-9._-]+")


def _ensure_media_dir() -> Path:
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    return MEDIA_DIR


def _safe_stem(original_name: str) -> str:
    """Réduit un nom de fichier à une racine ASCII sûre."""
    stem = Path(original_name).stem
    cleaned = _UNSAFE_CHARS.sub("-", stem).strip("-._")
    return cleaned[:80] or "video"


def _media_url(filename: str) -> str:
    return f"/api/media/videos/{quote(filename)}"


def _asset(path: Path, original_name: str | None = None) -> dict[str, Any]:
    stat = path.stat()
    return {
        "filename": path.name,
        "original_name": original_name or path.name,
        "url": _media_url(path.name),
        "size_bytes": stat.st_size,
        "content_type": mimetypes.guess_type(path.name)[0] or "application/octet-stream",
        "uploaded_at": datetime.fromtimestamp(
            stat.st_mtime, tz=timezone.utc
        ).isoformat(),
    }


def _parse_range(range_header: str, file_size: int) -> tuple[int, int] | None:
    """Parse a single HTTP byte range. Returns None when unsatisfiable."""
    units, _, spec = range_header.partition("=")
    if units.strip().lower() != "bytes" or not spec:
        return None
    first, _, last = spec.partition("-")
    try:
        if first:
            start = int(first)
            end = int(last) if last else file_size - 1
        else:
            suffix = int(last)
            start = max(0, file_size - suffix)
            end = file_size - 1
    except ValueError:
        return None
    if start < 0 or start >= file_size or end < start:
        return None
    return start, min(end, file_size - 1)


def video_files(directory: Path | None = None) -> list[Path]:
    """Vidéos de `directory` (par défaut `media/`), les plus récentes d'abord."""
    directory = directory or MEDIA_DIR
    if not directory.exists():
        return []
    return sorted(
        (
            path
            for path in directory.iterdir()
            if path.is_file() and path.suffix.lower() in ALLOWED_EXTENSIONS
        ),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )


@router.post("/media/upload", status_code=201, tags=["media"])
async def upload_video(file: UploadFile = File(...)):
    """Reçoit une vidéo dashcam et la stocke dans `media/`.

    Le nom d'origine est conservé dans les métadonnées ; le fichier stocké
    reçoit un suffixe unique pour éviter les collisions.
    """
    original_name = Path(file.filename or "video").name
    extension = Path(original_name).suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=415,
            detail=(
                "Format vidéo non supporté. Formats acceptés : "
                + ", ".join(sorted(ALLOWED_EXTENSIONS))
            ),
        )

    media_dir = _ensure_media_dir()
    stored_name = f"{_safe_stem(original_name)}-{uuid.uuid4().hex[:10]}{extension}"
    destination = media_dir / stored_name

    size = 0
    try:
        with destination.open("wb") as output:
            while chunk := await file.read(CHUNK_SIZE):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(
                        status_code=413,
                        detail=(
                            "Fichier trop volumineux (maximum "
                            f"{MAX_UPLOAD_BYTES // (1024 * 1024)} Mio)."
                        ),
                    )
                output.write(chunk)
    except HTTPException:
        destination.unlink(missing_ok=True)
        raise
    except Exception:
        destination.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail="Échec de l'enregistrement du fichier.")
    finally:
        await file.close()

    if size == 0:
        destination.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="Le fichier vidéo est vide.")

    return _asset(destination, original_name)


@router.get("/media/videos", tags=["media"])
async def list_videos():
    """Liste les vidéos disponibles, les plus récentes d'abord."""
    return {"videos": [_asset(path) for path in video_files()]}


@router.get("/media/videos/{filename}", tags=["media"])
async def stream_video(filename: str, request: Request):
    """Sert une vidéo locale (lecture progressive et seek via HTTP Range)."""
    # Refuse tout chemin relatif, séparateur ou nom non autorisé.
    if (
        not filename
        or Path(filename).name != filename
        or Path(filename).suffix.lower() not in ALLOWED_EXTENSIONS
    ):
        raise HTTPException(status_code=404, detail="Vidéo introuvable.")

    path = (MEDIA_DIR / filename).resolve()
    try:
        path.relative_to(MEDIA_DIR.resolve())
    except ValueError:
        raise HTTPException(status_code=404, detail="Vidéo introuvable.")

    if not path.is_file():
        raise HTTPException(status_code=404, detail="Vidéo introuvable.")

    media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    file_size = path.stat().st_size
    range_header = request.headers.get("range")

    if range_header:
        parsed = _parse_range(range_header, file_size)
        if parsed is None:
            return Response(
                status_code=416,
                headers={"Content-Range": f"bytes */{file_size}"},
            )
        start, end = parsed
        length = end - start + 1

        def iter_chunk():
            with path.open("rb") as handle:
                handle.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = handle.read(min(1024 * 1024, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                    yield chunk

        return StreamingResponse(
            iter_chunk(),
            status_code=206,
            media_type=media_type,
            headers={
                "Accept-Ranges": "bytes",
                "Content-Range": f"bytes {start}-{end}/{file_size}",
                "Content-Length": str(length),
            },
        )

    return FileResponse(
        path,
        media_type=media_type,
        headers={"Accept-Ranges": "bytes"},
    )
