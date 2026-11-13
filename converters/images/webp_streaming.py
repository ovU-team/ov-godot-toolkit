"""Prepare disposable streaming-package imports without touching source projects."""
from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Iterable
from pathlib import Path

from converters.images.webp_codec import WebPEncodeError
from converters.images.webp_project import ConvertedImage, prepare_webp_project, verify_project_texture_imports


def prepare_streaming_project(sources: Iterable[Path], source_root: Path, project: Path) -> tuple[ConvertedImage, ...]:
    """Copy selected inputs, rewrite live references, then import WebP-only products.

    The caller verifies upstream imports first. Existing mesh import parameters
    survive the copy; texture policy is deliberately replaced by lossless WebP.
    All engine state belongs to the caller-owned disposable project.
    """
    project.mkdir(parents=True)
    _ = (project / "project.godot").write_text(
        'config_version=5\n[application]\nconfig/features=PackedStringArray("4.7")\n' +
        '[rendering]\nrenderer/rendering_method="gl_compatibility"\n',
        encoding="utf-8",
    )
    for source in sorted(set(sources)):
        target = project / source.relative_to(source_root)
        target.parent.mkdir(parents=True, exist_ok=True)
        _ = shutil.copyfile(source, target)
        sidecar = source.with_name(source.name + ".import")
        if sidecar.is_file():
            _ = shutil.copyfile(sidecar, target.with_name(target.name + ".import"))
    converted = prepare_webp_project(project, use_cache=False)
    tools = project / "tools"
    tools.mkdir()
    _ = shutil.copyfile(Path(__file__).with_name("compile_streaming_package.gd"), tools / "compile_streaming_package.gd")
    environment = dict(os.environ)
    for key in ("HOME", "TMPDIR", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
        folder = project.parent / key
        folder.mkdir(exist_ok=True)
        environment[key] = str(folder)
    executable = shutil.which("godot") or shutil.which("godot4")
    if executable is None:
        raise WebPEncodeError("missing_godot", "Godot is required for streaming-package imports")
    completed = subprocess.run(
        [executable, "--headless", "--editor", "--path", str(project), "--import"],
        env=environment, capture_output=True, text=True, timeout=180,
    )
    diagnostics = completed.stdout + "\n" + completed.stderr
    if completed.returncode or "ERROR:" in diagnostics:
        raise WebPEncodeError("streaming_import_failed", diagnostics)
    _ = verify_project_texture_imports(project)
    return converted
