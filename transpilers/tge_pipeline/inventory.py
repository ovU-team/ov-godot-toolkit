"""Complete, deterministic source-tree inventory."""
from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from .common import rel_path, sha256_bytes
from .manifest import iter_source_files

# Categories describe what the pipeline knows how to retain; they do not imply
# that binary assets can be transpiled.
EXTENSION_CATEGORIES = {
    ".cs": "script_source", ".gui": "gui_source", ".mis": "mission_source",
    ".ter": "terrain_source", ".dml": "data_source", ".ifl": "data_source",
    ".cfg": "data_source", ".bat": "data_source", ".erb": "data_source",
    ".txt": "data_source", ".json": "data_source", ".xml": "data_source",
    ".dso": "compiled_script", ".dts": "binary_asset", ".dsq": "binary_asset",
    ".dif": "binary_asset", ".lm": "binary_asset", ".png": "image_asset",
    ".jpg": "image_asset", ".jpeg": "image_asset", ".gif": "image_asset",
    ".psd": "image_asset", ".ogg": "audio_asset", ".uft": "font_asset",
    ".dll": "native_binary", ".so": "native_binary", ".exe": "native_binary",
    ".pdb": "native_binary", ".bin": "native_binary", ".db": "data_asset",
    ".dat": "data_asset", ".obj": "model_asset", ".mtl": "model_asset",
    ".max": "model_asset", ".log": "log", ".ini": "data_source",
}
SOURCE_EXTENSIONS = {".cs", ".gui", ".mis", ".dml", ".ifl", ".cfg", ".bat", ".erb", ".txt", ".json", ".xml", ".ini"}


def build_inventory(source_root: str | Path, manifest: dict[str, Any]) -> dict[str, Any]:
    root = Path(source_root).resolve()
    records: list[dict[str, Any]] = []
    source_paths: set[str] = set()
    for path in iter_source_files(root):
        relative = rel_path(root, path)
        ext = path.suffix.lower()
        if ext in SOURCE_EXTENSIONS:
            source_paths.add(relative)
    for path in iter_source_files(root):
        relative = rel_path(root, path)
        ext = path.suffix.lower()
        data = path.read_bytes()
        category = EXTENSION_CATEGORIES.get(ext, "unknown")
        record: dict[str, Any] = {
            "path": relative,
            "extension": ext,
            "category": category,
            "sha256": sha256_bytes(data),
            "size": len(data),
        }
        if ext == ".dso":
            expected = relative[:-4]
            if expected in source_paths:
                record["dso_status"] = "compiled_source_present"
            else:
                record["category"] = "source-less_dso"
                record["dso_status"] = "source_missing"
        records.append(record)
    records.sort(key=lambda item: item["path"])
    by_category = Counter(item["category"] for item in records)
    by_extension = Counter(item["extension"] or "<none>" for item in records)
    unknown = [item["path"] for item in records if item["category"] == "unknown"]
    source_less = [item["path"] for item in records if item["category"] == "source-less_dso"]
    return {
        "schema_version": 1,
        "version_id": manifest["version_id"],
        "source_root": manifest["source_root"],
        "source_root_sha256": manifest["source_root_sha256"],
        "records": records,
        "counts": {
            "total": len(records),
            "by_category": dict(sorted(by_category.items())),
            "by_extension": dict(sorted(by_extension.items())),
            "source_files": sum(1 for item in records if item["extension"] in SOURCE_EXTENSIONS),
            "source_less_dso": len(source_less),
            "unknown_files": len(unknown),
        },
        "unknown_files": unknown,
        "source_less_dso": source_less,
    }
