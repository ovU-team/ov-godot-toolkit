"""Encode read-only raster inputs and configure lossless Godot texture imports."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Iterable

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from converters.images.webp_codec import (WebPEncodeError, _sha256_bytes, _sha256_file,
                              validate_source_image_for_webp, verify_webp_bytes)

def _default_cache_dir() -> Path:
    configured = os.environ.get("ONVERSE_WEBP_CACHE_DIR")
    if configured:
        target = Path(configured)
        target.mkdir(parents=True, exist_ok=True)
        return target
    project_godot_dir = Path(__file__).resolve().parents[2] / ".godot"
    target = project_godot_dir / "webp_cache_v1"
    target.mkdir(parents=True, exist_ok=True)
    return target


def _has_unexpected_godot_error(output: str) -> bool:
    """Reject Godot errors except its exact isolated macOS trust-store warning."""
    lines = output.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        if line.startswith("SCRIPT ERROR:") or line.startswith("ERROR:"):
            certificate_query = (
                line == 'ERROR: Condition "ret != noErr" is true. Returning: ""'
                and index + 1 < len(lines)
                and lines[index + 1] == "   at: get_system_ca_certificates (platform/macos/os_macos.mm:1035)"
            )
            if not certificate_query:
                return True
            index += 2
            continue
        index += 1
    return False


def _run_godot_webp_batch(pairs: list[tuple[Path, Path]], godot: str | None = None, *, verify_only: bool = False) -> None:
    if not pairs:
        return
    executable = shutil.which(godot or os.environ.get("GODOT", "godot")) or shutil.which("godot4")
    if not executable:
        raise RuntimeError("Godot executable is required for lossless WebP encoding")
    script_path = Path(__file__).resolve().parent / "webp_batch_encode.gd"
    with tempfile.TemporaryDirectory(prefix="onverse-webp-batch-") as temp_name:
        temp_root = Path(temp_name)
        (temp_root / "project.godot").write_text("config_version=5\n", encoding="utf-8")
        encoder_copy = temp_root / "webp_batch_encode.gd"
        shutil.copyfile(script_path, encoder_copy)
        runtime_env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        for key in ("HOME", "TMPDIR", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
            subdir = temp_root / key
            subdir.mkdir(parents=True, exist_ok=True)
            runtime_env[key] = str(subdir)
        jobs = [{"src": str(src.resolve()), "dst": str(dst.resolve()), "verify_only": verify_only} for src, dst in pairs]
        jobs_path = temp_root / "jobs.json"
        jobs_path.write_text(json.dumps(jobs), encoding="utf-8")
        log_path = temp_root / "godot.log"
        command = [
            executable,
            "--headless",
            "--log-file",
            str(log_path),
            "--path",
            str(temp_root),
            "--script",
            "res://webp_batch_encode.gd",
            "--",
            str(jobs_path),
        ]
        completed = subprocess.run(command, cwd=temp_root, env=runtime_env, capture_output=True, text=True, timeout=180)
        combined = "\n".join(
            [
                completed.stdout,
                completed.stderr,
                log_path.read_text(encoding="utf-8", errors="replace") if log_path.is_file() else "",
            ]
        )
        if completed.returncode == 3 or "oversized_webp_dimensions" in combined:
            raise WebPEncodeError("oversized_webp_dimensions", combined.strip())
        if completed.returncode == 4 or "unsupported_hdr_or_float_precision" in combined:
            raise WebPEncodeError("unsupported_hdr_or_float_precision", combined.strip())
        if "alpha_or_pixel_corruption" in combined:
            raise WebPEncodeError("alpha_or_pixel_corruption", combined.strip())
        if (
            completed.returncode != 0
            or f"WEBP_BATCH_OK count={len(pairs)}" not in combined
            or _has_unexpected_godot_error(combined)
        ):
            raise WebPEncodeError("webp_encode_failed", f"Godot batch encoder exited {completed.returncode}: {combined.strip()}")


def warm_webp_cache(sources: Iterable[str | Path], *, use_cache: bool = True) -> dict[str, bytes]:
    """Ensure every unique source image in ``sources`` is encoded to lossless WebP."""
    cache_dir = _default_cache_dir() if use_cache else None
    unique_by_hash: dict[str, Path] = {}
    cached_pairs: list[tuple[Path, Path]] = []
    result: dict[str, bytes] = {}
    for item in sources:
        src = Path(item)
        validate_source_image_for_webp(src)
        digest = _sha256_file(src)
        if cache_dir is not None:
            cached_file = cache_dir / f"{digest}.webp"
            if cached_file.is_file():
                try:
                    data = cached_file.read_bytes()
                    verify_webp_bytes(data, require_lossless=True)
                    result[digest] = data
                    cached_pairs.append((src, cached_file))
                    continue
                except (OSError, WebPEncodeError):
                    pass
        unique_by_hash.setdefault(digest, src)
    _run_godot_webp_batch(cached_pairs, verify_only=True)
    if unique_by_hash:
        with tempfile.TemporaryDirectory(prefix="onverse-webp-stage-") as stage_name:
            stage = Path(stage_name)
            pairs = [(src, stage / f"{digest}.webp") for digest, src in sorted(unique_by_hash.items())]
            _run_godot_webp_batch(pairs)
            for digest, source in sorted(unique_by_hash.items()):
                if _sha256_file(source) != digest:
                    raise WebPEncodeError("source_changed", str(source))
                produced = (stage / f"{digest}.webp").read_bytes()
                verify_webp_bytes(produced, require_lossless=True)
                if cache_dir is not None:
                    with tempfile.NamedTemporaryFile(dir=cache_dir, suffix=".webp", delete=False) as temporary:
                        temporary.write(produced)
                        tmp_target = Path(temporary.name)
                    tmp_target.replace(cache_dir / f"{digest}.webp")
                result[digest] = produced
    return result


def encode_webp_batch(pairs: Iterable[tuple[str | Path, str | Path]], *, use_cache: bool = True) -> list[dict[str, Any]]:
    """Encode ``(source, destination)`` image pairs to lossless WebP."""
    items = [(Path(src), Path(dst)) for src, dst in pairs]
    if not items:
        return []
    sources = {src.resolve() for src, _ in items}
    destinations: set[Path] = set()
    for _, dst in items:
        resolved = dst.resolve()
        if dst.suffix.lower() != ".webp" or resolved in sources or resolved in destinations:
            raise WebPEncodeError("invalid_destination", str(dst))
        destinations.add(resolved)
    encoded_map = warm_webp_cache([src for src, _ in items], use_cache=use_cache)
    records: list[dict[str, Any]] = []
    for src, dst in items:
        source_sha = _sha256_file(src)
        webp_bytes = encoded_map[source_sha]
        info = verify_webp_bytes(webp_bytes, require_lossless=True)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(webp_bytes)
        records.append(
            {
                "source": str(src),
                "destination": str(dst),
                "source_sha256": source_sha,
                "webp_sha256": _sha256_bytes(webp_bytes),
                **info,
            }
        )
    return records


def encode_webp_file(source: str | Path, destination: str | Path, *, use_cache: bool = True) -> dict[str, Any]:
    """Encode a single source image to lossless WebP at ``destination``."""
    return encode_webp_batch([(source, destination)], use_cache=use_cache)[0]


def verify_webp_roundtrip(source: str | Path, destination: str | Path) -> None:
    """Decode both images in Godot and compare every RGBA byte, including alpha."""
    verify_webp_bytes(Path(destination).read_bytes())
    _run_godot_webp_batch([(Path(source), Path(destination))], verify_only=True)


def write_lossless_webp_import_sidecar(path: str | Path, *, mipmaps: bool = True) -> Path:
    """Write or normalize a Godot texture .import sidecar for lossless WebP CTEX.

    Enforces ``compress/mode=0`` (Lossless WebP in Godot 4.7) and
    ``detect_3d/compress_to=0`` so 3D material usage never switches the texture
    to S3TC/ETC2 VRAM compression. If an already-imported sidecar has identical
    params and a non-VRAM single-path remap, its bytes are left untouched so
    the editor filesystem cache MD5 remains valid.
    """
    texture_path = Path(path)
    sidecar = texture_path.with_name(texture_path.name + ".import")
    parameter_lines = [
        "compress/mode=0",
        "compress/high_quality=false",
        "compress/lossy_quality=0.7",
        "compress/uastc_level=0",
        "compress/rdo_quality_loss=0.0",
        "compress/hdr_compression=1",
        "compress/normal_map=0",
        "compress/channel_pack=0",
        f"mipmaps/generate={'true' if mipmaps else 'false'}",
        "mipmaps/limit=-1",
        "roughness/mode=0",
        'roughness/src_normal=""',
        "process/channel_remap/red=0",
        "process/channel_remap/green=1",
        "process/channel_remap/blue=2",
        "process/channel_remap/alpha=3",
        "process/fix_alpha_border=false",
        "process/premult_alpha=false",
        "process/normal_map_invert_y=false",
        "process/hdr_as_srgb=false",
        "process/hdr_clamp_exposure=false",
        "process/size_limit=0",
        "detect_3d/compress_to=0",
    ]
    if sidecar.is_file():
        raw_text = sidecar.read_text(encoding="utf-8")
        if (
            "path.s3tc=" not in raw_text
            and "path.etc2=" not in raw_text
            and '"vram_texture": true' not in raw_text
            and all(line in raw_text.splitlines() for line in parameter_lines)
        ):
            return sidecar
    project_root = next((parent for parent in texture_path.resolve().parents if (parent / "project.godot").is_file()), None)
    if project_root is not None:
        res_url = "res://" + texture_path.resolve().relative_to(project_root).as_posix()
        import_md5 = hashlib.md5(res_url.encode("utf-8")).hexdigest()
        ctex_path = f"res://.godot/imported/{texture_path.name}-{import_md5}.ctex"
        lines = [
            "[remap]",
            "",
            'importer="texture"',
            'type="CompressedTexture2D"',
            f'path="{ctex_path}"',
            "metadata={",
            '"vram_texture": false',
            "}",
            "",
            "[deps]",
            "",
            f'source_file="{res_url}"',
            f'dest_files=["{ctex_path}"]',
            "",
            "[params]",
            "",
            *parameter_lines,
        ]
    else:
        lines = [
            "[remap]",
            'importer="texture"',
            'type="CompressedTexture2D"',
            "",
            "[params]",
            *parameter_lines,
        ]
    sidecar.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return sidecar
