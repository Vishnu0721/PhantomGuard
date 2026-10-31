"""WP3.5 — Signed export pack (manifest + content hashes).

Packages selected run artefacts with SHA-256 digests for audit/compliance.
Does not re-score or rewrite submission contents.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def sha256_file(path: Path, *, chunk: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            block = fh.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def build_manifest(
    files: Iterable[Path],
    *,
    root: Path,
    model_version: str | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    entries = []
    for path in files:
        path = Path(path)
        if not path.exists() or not path.is_file():
            continue
        rel = str(path.relative_to(root)).replace("\\", "/") if path.is_relative_to(root) else str(path)
        entries.append(
            {
                "path": rel,
                "bytes": path.stat().st_size,
                "sha256": sha256_file(path),
            }
        )
    entries.sort(key=lambda e: e["path"])
    manifest = {
        "generated_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "model_version": model_version,
        "file_count": len(entries),
        "files": entries,
    }
    if extra:
        manifest["extra"] = extra
    # Manifest self-hash over canonical JSON of files list (stable).
    body = json.dumps(entries, sort_keys=True, separators=(",", ":")).encode("utf-8")
    manifest["manifest_sha256"] = hashlib.sha256(body).hexdigest()
    return manifest


def write_signed_pack(
    *,
    out_dir: Path,
    root: Path,
    files: list[Path],
    model_version: str | None = None,
    extra: dict[str, Any] | None = None,
) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = build_manifest(files, root=root, model_version=model_version, extra=extra)
    dest = out_dir / "manifest.json"
    dest.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return dest


def verify_manifest(manifest_path: Path, *, root: Path) -> dict[str, Any]:
    data = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    mismatches = []
    missing = []
    for entry in data.get("files") or []:
        rel = entry["path"]
        path = root / rel
        if not path.exists():
            missing.append(rel)
            continue
        digest = sha256_file(path)
        if digest != entry.get("sha256"):
            mismatches.append(rel)
    return {
        "ok": not missing and not mismatches,
        "missing": missing,
        "mismatches": mismatches,
        "manifest_sha256": data.get("manifest_sha256"),
    }
