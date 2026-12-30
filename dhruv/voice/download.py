"""Fetches model files, each only once."""

from __future__ import annotations

import hashlib
from pathlib import Path


class DownloadError(RuntimeError):
    """The message is shown to the user."""


def fetch(base: str, folder: Path, name: str, sha256: str) -> Path:
    """Download a model file once, and only keep it if its checksum is right."""
    path = folder / name
    if path.exists():
        return path
    import httpx

    folder.mkdir(parents=True, exist_ok=True)
    partial, digest = path.with_suffix(".part"), hashlib.sha256()
    with httpx.stream("GET", f"{base}/{name}", follow_redirects=True, timeout=60) as response:
        response.raise_for_status()
        with partial.open("wb") as out:
            for chunk in response.iter_bytes():
                digest.update(chunk)
                out.write(chunk)
    if digest.hexdigest() != sha256:
        partial.unlink()
        raise DownloadError(f"The download of {name} was damaged; please try again")
    return partial.replace(path)
