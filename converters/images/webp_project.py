"""Finalize an owned export staging project, never the recovered input tree."""
from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Final

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from converters.images.webp_codec import WebPEncodeError, _sha256_bytes, _sha256_file, quantize_16to8_png_bytes, verify_webp_file
from converters.images.webp_export import encode_webp_batch, write_lossless_webp_import_sidecar

type Json = str | int | float | bool | None | list[Json] | dict[str, Json]

RASTERS: Final = {".png", ".jpg", ".jpeg", ".bmp", ".tga", ".gif", ".webp", ".hdr", ".exr", ".dds", ".ktx", ".ktx2"}
TEXT: Final = {".tscn", ".tres", ".gd", ".godot", ".cfg", ".mtl", ".obj"}
OMITTED: Final = {".git", ".godot", "docs", "tests", "tools", "evidence", ".qa", ".webp-qa", "ovNow", "onverse", "ov-2015-03-17"}
MANIFEST: Final = "webp-assets.json"
BBCODE_IMAGE: Final = re.compile(r"(\[img\])([^\[\]\n]+)(\[/img\])")


@dataclass(frozen=True, slots=True)
class ConvertedImage:
    source_path: str
    source_sha256: str
    path: str
    sha256: str
    intermediate_sha256: str | None = None
    quantization_metrics: dict[str, str | int | float] | None = None


def _files(root: Path) -> list[Path]:
    files = sorted(p for p in root.rglob("*") if p.is_file()
                  and not any(part in OMITTED for part in p.relative_to(root).parts)
                  and not any(part.startswith(".") for part in p.relative_to(root).parts))
    for path in files:
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise WebPEncodeError("unsafe_export_source", str(path))
    return files


def _local(root: Path, directory: Path, reference: str) -> Path | None:
    candidates = (root / reference.removeprefix("res://"),) if reference.startswith("res://") else (
        directory / reference, root / reference,
    )
    for path in candidates:
        resolved = path.resolve()
        if resolved.is_relative_to(root) and path.is_file():
            return path
    return None


def prepare_webp_project(
    project: str | Path,
    *,
    use_cache: bool = True,
    authorized_ui_quantization: dict[str, str] | None = None,
) -> tuple[ConvertedImage, ...]:
    """Convert private export intermediates after UI slicing, before Godot import.

    Callers own this disposable tree. Source provenance fields remain unchanged;
    live resource references and their generated hashes are rewritten together.
    """
    root = Path(project).resolve()
    if not (root / "project.godot").is_file():
        raise FileNotFoundError(root / "project.godot")
    files = _files(root)
    original_source_hashes: dict[str, str] = {}
    intermediate_hashes: dict[str, str] = {}
    persisted_quantization_metrics: dict[str, dict[str, str | int | float]] = {}
    for p in files:
        if p.suffix.lower() == ".png":
            rel_str = p.relative_to(root).as_posix()
            raw = p.read_bytes()
            if raw[:8] == bytes([137, 80, 78, 71, 13, 10, 26, 10]) and len(raw) >= 25:
                depth = raw[24]
                if depth == 16:
                    raw_sha = _sha256_bytes(raw)
                    if (
                        rel_str.startswith("assets/ui/")
                        and authorized_ui_quantization is not None
                        and rel_str in authorized_ui_quantization
                        and authorized_ui_quantization[rel_str] == raw_sha
                    ):
                        quantized, q_metrics = quantize_16to8_png_bytes(raw)
                        p.write_bytes(quantized)
                        original_source_hashes[rel_str] = raw_sha
                        intermediate_hashes[rel_str] = _sha256_bytes(quantized)
                        persisted_quantization_metrics[rel_str] = q_metrics
                    else:
                        raise WebPEncodeError(
                            "unsupported_16bit_png_precision",
                            f"PNG bit_depth=16 exceeds lossless 8-bit WebP precision: {p.name}",
                        )
    previous = root / MANIFEST
    previous_records = json.loads(previous.read_text(encoding="utf-8"))["converted"] if previous.is_file() else []
    sources = [p for p in files if p.suffix.lower() in RASTERS and p.suffix.lower() != ".webp"]
    destination_counts: dict[Path, int] = {}
    for source in sources:
        target = source.with_suffix(".webp")
        destination_counts[target] = destination_counts.get(target, 0) + 1
    pairs = [
        (p, p.with_name(p.name + ".webp")
         if p.with_suffix(".webp").exists() or destination_counts[p.with_suffix(".webp")] > 1
         else p.with_suffix(".webp"))
        for p in sources
    ]
    if any(dst.exists() for _, dst in pairs):
        raise WebPEncodeError("webp_destination_collision", str(next(dst for _, dst in pairs if dst.exists())))
    encoded = encode_webp_batch(pairs, use_cache=use_cache)
    converted = tuple(
        ConvertedImage(
            src.relative_to(root).as_posix(),
            original_source_hashes.get(src.relative_to(root).as_posix(), record["source_sha256"]),
            dst.relative_to(root).as_posix(),
            record["webp_sha256"],
            intermediate_sha256=intermediate_hashes.get(src.relative_to(root).as_posix()),
            quantization_metrics=persisted_quantization_metrics.get(src.relative_to(root).as_posix()),
        )
        for (src, dst), record in zip(pairs, encoded, strict=True)
    )

    rewrites_by_directory: dict[Path, dict[str, str]] = {}

    def rewrite(reference: str, directory: Path) -> str:
        if directory not in rewrites_by_directory:
            choices: dict[str, str] = {}
            for item in converted:
                old, new = root / item.source_path, root / item.path
                # Retain the original first-match order for ambiguous paths.
                choices.setdefault("res://" + item.source_path, "res://" + item.path)
                choices.setdefault(item.source_path, item.path)
                choices.setdefault(Path(os.path.relpath(old, directory)).as_posix(),
                                   Path(os.path.relpath(new, directory)).as_posix())
            rewrites_by_directory[directory] = choices
        choices = rewrites_by_directory[directory]
        if reference in choices:
            return choices[reference]
        return BBCODE_IMAGE.sub(lambda match: match[1] + choices.get(match[2], match[2]) + match[3], reference)

    def transform(value: Json, directory: Path) -> Json:
        match value:
            case str():
                return rewrite(value, directory)
            case list():
                return [transform(item, directory) for item in value]
            case dict():
                return {rewrite(key, directory): (item if key == "source" or key.startswith("source_")
                                                  else transform(item, directory)) for key, item in value.items()}
            case _:
                return value

    for path in files:
        if path.suffix.lower() == ".json" and path.name != MANIFEST:
            parsed: Json = json.loads(path.read_text(encoding="utf-8"))
            changed = transform(parsed, path.parent)
            if changed != parsed:
                path.write_text(json.dumps(changed, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        elif path.suffix.lower() in TEXT:
            original = path.read_text(encoding="utf-8")
            updated = re.sub(r'(?P<quote>["\'])(?P<path>[^"\'\n]+)(?P=quote)',
                             lambda m: m["quote"] + rewrite(m["path"], path.parent) + m["quote"], original)
            updated = BBCODE_IMAGE.sub(
                lambda match: match[1] + rewrite(match[2], path.parent) + match[3], updated,
            )
            # OBJ/MTL texture names are unquoted.
            updated = re.sub(r"(?m)^(map_Kd\s+)(.+)$",
                             lambda m: m[1] + rewrite(m[2], path.parent), updated)
            if updated != original:
                path.write_text(updated, encoding="utf-8")
    for src, _ in pairs:
        src.unlink()
        sidecar = src.with_name(src.name + ".import")
        if sidecar.exists():
            sidecar.unlink()
    for path in _files(root):
        if path.suffix.lower() == ".webp":
            verify_webp_file(path)
            write_lossless_webp_import_sidecar(path)
    settings = root / "project.godot"
    text = settings.read_text(encoding="utf-8")
    setting = "textures/lossless_compression/force_png=false"
    if re.search(r"(?m)^textures/lossless_compression/force_png=", text):
        text = re.sub(r"(?m)^textures/lossless_compression/force_png=.*$", setting, text)
    elif "[rendering]" in text:
        text = text.replace("[rendering]", "[rendering]\n" + setting, 1)
    else:
        text += "\n[rendering]\n" + setting + "\n"
    settings.write_text(text, encoding="utf-8")

    def rehash(value: Json, directory: Path, key: str = "") -> Json:
        match value:
            case dict():
                updated = {name: (item if name == "source" or name.startswith("source_")
                                  else rehash(item, directory, name)) for name, item in value.items()}
                if key in {"artifact_hashes", "inputs", "files"}:
                    for name in updated:
                        path = _local(root, directory, name)
                        if path is not None and isinstance(updated[name], str):
                            updated[name] = _sha256_file(path)
                for name in ("staged_output", "runtime_path", "godot_texture", "resource_path"):
                    reference = updated.get(name)
                    if isinstance(reference, str):
                        path = _local(root, directory, reference)
                        if path is not None:
                            for digest in ("sha256", "export_sha256", "staged_output_sha256"):
                                if digest in updated:
                                    updated[digest] = _sha256_file(path)
                return updated
            case list():
                return [rehash(item, directory) for item in value]
            case _:
                return value

    # Dependency manifests may hash child manifests; converge after child updates.
    documents = [p for p in _files(root) if p.suffix == ".json" and p.name != MANIFEST]
    for _ in range(len(documents) + 1):
        dirty = False
        for path in documents:
            parsed = json.loads(path.read_text(encoding="utf-8"))
            updated = rehash(parsed, path.parent)
            if updated != parsed:
                path.write_text(json.dumps(updated, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
                dirty = True
        if not dirty:
            break
    else:
        raise WebPEncodeError("cyclic_generated_hashes", str(root))
    manifest = {
        "schema": "onv.webp-assets/v1",
        "converted": previous_records + [
            {k: v for k, v in asdict(item).items() if v is not None}
            for item in converted
        ],
        "files": {p.relative_to(root).as_posix(): _sha256_file(p) for p in _files(root)
                  if p.suffix.lower() == ".webp"},
    }
    (root / MANIFEST).write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    validate_webp_project(root)
    return converted


def validate_webp_project(project: str | Path) -> int:
    """Reject stale generated hashes/references and disguised image payloads."""
    root = Path(project).resolve()
    manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    count = 0
    for name, digest in manifest["files"].items():
        path = root / name
        if not path.is_file():
            raise WebPEncodeError("stale_reference", name)
        if _sha256_file(path) != digest:
            raise WebPEncodeError("stale_hash", name)
    for path in _files(root):
        with path.open("rb") as source:
            prefix = source.read(12)
        if (prefix.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff"))
                or (prefix[:4] == b"RIFF" and prefix[8:12] == b"WEBP")) and path.suffix.lower() != ".webp":
            raise WebPEncodeError("non_webp_project_image", str(path))
        if path.suffix.lower() in RASTERS:
            if path.suffix.lower() != ".webp":
                raise WebPEncodeError("non_webp_project_image", str(path))
            verify_webp_file(path)
            if path.relative_to(root).as_posix() not in manifest["files"]:
                raise WebPEncodeError("unrecorded_image", str(path))
            count += 1
        if path.suffix.lower() in TEXT:
            text = path.read_text(encoding="utf-8")
            references = re.findall(r'["\'](res://[^"\'\n]+\.(?:png|jpe?g|bmp|tga|webp))["\']', text, re.I)
            references.extend(match[2] for match in BBCODE_IMAGE.finditer(text) if match[2].startswith("res://"))
            for reference in references:
                if _local(root, root, reference) is None:
                    raise WebPEncodeError("stale_reference", f"{path}: {reference}")
            if path.suffix.lower() != ".gd":
                for reference in re.findall(r'["\']([^"\'\n]+\.(?:png|jpe?g|bmp|tga|webp))["\']', text, re.I):
                    if not reference.startswith(("user://", "https://", "http://")) and _local(root, path.parent, reference) is None:
                        raise WebPEncodeError("stale_reference", f"{path}: {reference}")
    return count


def verify_project_texture_imports(project: str | Path) -> int:
    """Inspect active remap products, never obsolete unreferenced cache entries."""
    from converters.images.webp_packing import inspect_ctex_bytes
    root = Path(project).resolve()
    count = 0
    for source in _files(root):
        if source.suffix.lower() not in {".webp", ".svg"}:
            continue
        sidecar = source.with_name(source.name + ".import")
        if not sidecar.is_file():
            raise WebPEncodeError("missing_texture_import", str(source))
        products = re.findall(r'(?m)^path(?:\.[^=]+)?="(res://[^"]+\.ctex)"', sidecar.read_text(encoding="utf-8"))
        if not products:
            raise WebPEncodeError("missing_texture_import", str(source))
        for product in products:
            path = _local(root, root, product)
            if path is None:
                raise WebPEncodeError("stale_reference", product)
            inspect_ctex_bytes(path.read_bytes(), product)
            count += 1
    return count
