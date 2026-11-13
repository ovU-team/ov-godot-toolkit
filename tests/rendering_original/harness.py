"""A throw-away Godot project for rendering tests: the shaders under test are installed at the res:// path the client uses,
so a shader's `#include "res://addons/ov_toolkit/resources/shaders/..."` resolves the way it does in the game."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SHADERS = ROOT / "runtime/resources/shaders"
INSTALLED = "res://addons/ov_toolkit/resources/shaders/"


def global_bool(name: str) -> str:
    return f'{name}={{\n"type": "bool",\n"value": false\n}}\n'


def run_script(script: Path, shader: str, globals_: list[str], resolution: str, extra: list[str] = ()) -> str:
    """Runs `script` in a temp project that declares `globals_` and has every shader installed; returns stdout.
    `shader` is a file name under runtime/resources/shaders; the script receives its res:// path first."""
    with tempfile.TemporaryDirectory() as project:
        shader_dir = Path(project) / "addons/ov_toolkit/resources/shaders"
        shader_dir.mkdir(parents=True)
        for item in SHADERS.glob("*.gdshader*"):
            if item.suffix != ".uid":
                shutil.copy(item, shader_dir / item.name)
        (Path(project) / "project.godot").write_text(
            'config_version=5\n[rendering]\nrenderer/rendering_method="gl_compatibility"\n[shader_globals]\n' + "".join(global_bool(g) for g in globals_))
        run = subprocess.run(["godot", "--path", project, "--rendering-method", "gl_compatibility", "--resolution", resolution,
                              "--script", str(script), "--", INSTALLED + shader, *extra], capture_output=True, text=True, timeout=180)
    return run.stdout + run.stderr
