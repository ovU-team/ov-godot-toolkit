#!/usr/bin/env python3
"""Capture motion debug view screenshots of scripted movement scenarios.

Runs tests/motion_debug/capture_motion.gd in a windowed Godot (headless mode
does not render) inside a project that holds the packaged addons/ov_toolkit and
this repository's tests/ directory, then writes:

  <out>/<scenario>/tick_NNN.png       screenshots at the chosen ticks
  <out>/<scenario>/frames/*.png       every tick, with --frames (GIF input)
  <out>/<scenario>/motion.gif         with --gif (needs ffmpeg)
  <out>/capture.json                  SHA-256 and drawn/absent item states per image

Determinism: the view's text scale is set explicitly (--ui-scale, default 1)
and never read from the display's screen scale or DPI, and the scene renders in
a fixed SubViewport of 1280x720 times that scale. The window size, monitor and
OS display scaling therefore cannot change an image. Ticks advance one
simulation step per image, never by wall time. The GIF palette and encoding
are ffmpeg's (same version, same input frames, same bytes).

With --repeat the whole capture runs twice (<out>/run-1, <out>/run-2) and the
command fails unless both runs produced byte-identical images.

Example:
  python3 tools/native/capture_motion_debug.py --project <project> --out <dir> --frames --repeat
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

SCENARIOS = ["walk", "jump", "wall", "drag", "two_player", "run"]
# Ticks where each scenario shows its characteristic drawings (see motion_scenarios.gd).
DEFAULT_TICKS = {
    "walk": [6, 20, 34],
    "jump": [9, 16, 40],
    "wall": [12, 24, 40],
    "drag": [20, 36, 48],
    "two_player": [8, 15, 20, 39],
    "run": [3, 26, 40],
}
SCRIPT = "res://tests/motion_debug/capture_motion.gd"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def capture(godot: str, project: Path, out: Path, scenarios: list[str], ticks: dict[str, list[int]],
            frames: bool, gif: bool, formulas: bool = False, ui_scale: float = 1.0,
            size: str | None = None, reserved_top: float = 0.0) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    summary: dict = {"scenarios": {}}
    for scenario in scenarios:
        command = [godot, "--path", str(project), "--resolution", "320x180", "--script", SCRIPT, "--",
                   "--scenario", scenario, "--out", str(out), "--ticks", ",".join(map(str, ticks[scenario]))]
        command += ["--ui-scale", str(ui_scale)]
        if size:
            command += ["--size", size]
        if reserved_top:
            command += ["--reserved-top", str(reserved_top)]
        if formulas:
            command.append("--formulas")
        if frames or gif:
            command.append("--frames")
        result = subprocess.run(command, text=True, capture_output=True, timeout=300)
        output = result.stdout + result.stderr
        errors = [line for line in output.splitlines()
                  if "SCRIPT ERROR" in line or (line.startswith("ERROR:") and 'Condition "ret != noErr"' not in line)]
        if result.returncode != 0 or "MOTION_CAPTURE_OK" not in output or errors:
            raise RuntimeError(f"{scenario} capture failed ({result.returncode}):\n" + "\n".join(errors or output.splitlines()[-20:]))
        directory = out / scenario
        manifest = json.loads((directory / "manifest.json").read_text())
        images = {}
        for name, entry in sorted(manifest["images"].items()):
            images[name] = {"sha256": sha256(directory / name), **entry}
        if gif:
            if not shutil.which("ffmpeg"):
                raise RuntimeError("--gif needs ffmpeg on PATH")
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-framerate", "15", "-i", str(directory / "frames/frame_%03d.png"),
                            "-vf", "scale=960:-1:flags=lanczos,split[a][b];[a]palettegen[p];[b][p]paletteuse",
                            str(directory / "motion.gif")], check=True)
        entry = {"ticks": ticks[scenario], "images": images}
        if gif:
            entry["gif_sha256"] = sha256(directory / "motion.gif")
        summary["scenarios"][scenario] = entry
    (out / "capture.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    return summary


def compare(first: dict, second: dict) -> list[str]:
    differences = []
    for scenario, entry in first["scenarios"].items():
        other = second["scenarios"][scenario]["images"]
        for name, image in entry["images"].items():
            if other.get(name, {}).get("sha256") != image["sha256"]:
                differences.append(f"{scenario}/{name}")
    for scenario, entry in first["scenarios"].items():
        if entry.get("gif_sha256") != second["scenarios"][scenario].get("gif_sha256"):
            differences.append(f"{scenario}/motion.gif")
    return differences


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--godot", default="godot")
    parser.add_argument("--project", required=True, type=Path, help="project with addons/ov_toolkit and tests/")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--scenario", action="append", choices=SCENARIOS, help="default: all scenarios")
    parser.add_argument("--ticks", action="append", default=[], metavar="SCENARIO=T1,T2",
                        help="override the screenshot ticks of one scenario")
    parser.add_argument("--frames", action="store_true", help="also save every tick for GIFs")
    parser.add_argument("--gif", action="store_true", help="also encode frames into motion.gif (ffmpeg)")
    parser.add_argument("--formulas", action="store_true", help="show the formula panel")
    parser.add_argument("--ui-scale", type=float, default=1.0,
                        help="fixed view text scale; images render at this multiple of 1280x720 (default 1)")
    parser.add_argument("--size", metavar="WxH", help="image size instead of 1280x720 times --ui-scale; the view shrinks its scale to fit")
    parser.add_argument("--reserved-top", type=float, default=0.0, help="pixels at the top the view keeps free of 2D panels")
    parser.add_argument("--repeat", action="store_true", help="capture twice and require byte-identical images")
    args = parser.parse_args()
    scenarios = args.scenario or SCENARIOS
    ticks = dict(DEFAULT_TICKS)
    for override in args.ticks:
        name, _, values = override.partition("=")
        if name not in SCENARIOS or not values:
            parser.error(f"bad --ticks {override!r}")
        ticks[name] = [int(value) for value in values.split(",")]
    project = args.project.resolve(strict=True)
    if not args.repeat:
        summary = capture(args.godot, project, args.out.resolve(), scenarios, ticks, args.frames, args.gif, args.formulas, args.ui_scale, args.size, args.reserved_top)
        count = sum(len(entry["images"]) for entry in summary["scenarios"].values())
        print(json.dumps({"ok": True, "images": count, "out": str(args.out.resolve())}))
        return 0
    runs = [capture(args.godot, project, args.out.resolve() / f"run-{index}", scenarios, ticks, args.frames, args.gif, args.formulas, args.ui_scale, args.size, args.reserved_top)
            for index in (1, 2)]
    differences = compare(*runs)
    count = sum(len(entry["images"]) for entry in runs[0]["scenarios"].values())
    gifs = sum(1 for entry in runs[0]["scenarios"].values() if "gif_sha256" in entry)
    count += gifs
    report = {"ok": not differences, "images": count, "byte_identical": count - len(differences),
              "different": differences, "out": str(args.out.resolve())}
    (args.out.resolve() / "repeat.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))
    return 0 if not differences else 1


if __name__ == "__main__":
    sys.exit(main())
