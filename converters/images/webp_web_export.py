"""Finalize generated Web export images and references before publication."""
from __future__ import annotations

from pathlib import Path
from typing import Any
import hashlib
import json
import re

from converters.images.webp_codec import WebPEncodeError, _sha256_file, verify_webp_file
from converters.images.webp_export import encode_webp_batch
from converters.images.webp_packing import inspect_pck_webp_payloads
from converters.images.webp_project import RASTERS

def finalize_web_export_images(export_dir: str | Path) -> dict[str, Any]:
    """Convert Godot web-exporter PNG intermediates (splash/favicon/PWA) to lossless WebP.

    Rewrites dependent references in HTML, PWA manifest, and service worker
    precache lists while preserving custom head includes (such as SoundCloud API).
    """
    root = Path(export_dir).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"web export directory does not exist: {root}")
    raster_files = sorted(
        p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in RASTERS - {".webp"}
    )
    converted: list[dict[str, Any]] = []
    replacements: dict[str, str] = {}
    if raster_files:
        pairs = [(src, src.with_suffix(".webp")) for src in raster_files]
        for _, destination in pairs:
            if destination.exists():
                raise WebPEncodeError("webp_destination_collision", str(destination))
        batch_records = encode_webp_batch(pairs)
        for src, record in zip(raster_files, batch_records):
            dst = src.with_suffix(".webp")
            rel_old = src.relative_to(root).as_posix()
            rel_new = dst.relative_to(root).as_posix()
            replacements[rel_old] = rel_new
            replacements[src.name] = dst.name
            src.unlink()
            converted.append(
                {
                    "old_path": rel_old,
                    "new_path": rel_new,
                    "source_sha256": record["source_sha256"],
                    "webp_sha256": record["webp_sha256"],
                    "width": record["width"],
                    "height": record["height"],
                }
            )
    rewritten_files: dict[str, str] = {}
    for text_file in sorted(root.rglob("*")):
        if not text_file.is_file() or text_file.suffix.lower() not in {".html", ".js", ".json", ".webmanifest"}:
            continue
        original_text = text_file.read_text(encoding="utf-8")
        updated_text = original_text
        for old_name, new_name in sorted(replacements.items(), key=lambda item: -len(item[0])):
            updated_text = updated_text.replace(old_name, new_name)
        if text_file.suffix.lower() in {".html", ".json", ".webmanifest"} and replacements:
            updated_text = updated_text.replace("image/png", "image/webp").replace("image/jpeg", "image/webp")
        if updated_text != original_text:
            text_file.write_text(updated_text, encoding="utf-8")
            rewritten_files[text_file.relative_to(root).as_posix()] = _sha256_file(text_file)
        for reference in re.findall(r'["\']([^"\'\n]+\.(?:png|jpe?g))["\']', updated_text, re.I):
            if not reference.startswith(("https://", "http://", "data:")):
                raise WebPEncodeError("stale_web_image_reference", f"{text_file}: {reference}")
    precache = root / "precache.json"
    if precache.is_file():
        document = json.loads(precache.read_text(encoding="utf-8"))
        digest = hashlib.sha256()
        for url in document["urls"]:
            asset = root / url.removeprefix("./")
            if not asset.is_file() or not asset.resolve().is_relative_to(root):
                raise WebPEncodeError("stale_precache_reference", url)
            digest.update(url.encode("utf-8") + b"\0")
            digest.update(asset.read_bytes() + b"\0")
        document["version"] = digest.hexdigest()
        precache.write_text(json.dumps(document, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    remaining_non_webp = [
        p.relative_to(root).as_posix()
        for p in sorted(root.rglob("*"))
        if p.is_file() and p.suffix.lower() in RASTERS - {".webp"}
    ]
    if remaining_non_webp:
        raise WebPEncodeError("web_export_non_webp_remaining", ", ".join(remaining_non_webp))
    for webp_file in sorted(root.rglob("*.webp")):
        verify_webp_file(webp_file, require_lossless=True)
    for pck_file in sorted(root.rglob("*.pck")):
        inspect_pck_webp_payloads(pck_file)
    return {
        "export_dir": str(root),
        "converted_images": converted,
        "rewritten_files": rewritten_files,
        "file_hashes": {p.relative_to(root).as_posix(): _sha256_file(p) for p in sorted(root.rglob("*")) if p.is_file()},
    }
