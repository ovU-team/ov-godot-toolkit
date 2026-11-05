#!/usr/bin/env python3
"""Capture debug shell screenshots of scripted movement scenarios.

Runs tests/motion_debug/capture_motion.gd in a windowed Godot (headless mode
does not render) inside a project that holds the packaged addons/ov_toolkit and
this repository's tests/ directory, then writes:

  <out>/<category>-<mode>/<scenario>/tick_NNN.png   screenshots at the chosen ticks
  <out>/<category>-<mode>/<scenario>/frames/*.png   every tick, with --frames (GIF input)
  <out>/<category>-<mode>/<scenario>/motion.gif     with --gif (needs ffmpeg)
  <out>/capture.json                                SHA-256, item states, panel
                                                    rectangles and text sizes per image

Each --category (default movement) is captured in --mode full or compact
(default full). --display-scale (alias --ui-scale) is the fixed physical
display scale panel text and world labels follow (the shell may reduce panel
text to fit); without --size the image renders at that multiple of 1280x720 as
a HiDPI stand-in.

Determinism: the display scale is set explicitly (default 1) and never read
from the screen, and the scene renders in a fixed SubViewport, so the window
size, monitor and OS display scaling cannot change an image. Ticks advance one
simulation step per image, never by wall time. The Performance category shows
live engine values and is not reproducible. The GIF palette and encoding are
ffmpeg's (same version, same input frames, same bytes).

With --repeat the whole capture runs twice (<out>/run-1, <out>/run-2) and the
command fails unless both runs produced byte-identical images.

Example:
  python3 tools/native/capture_motion_debug.py --project <project> --out <dir> \\
      --category movement --category collision --display-scale 2 --repeat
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
# Built-in categories; scaffolded ones are accepted too.
CATEGORIES = ["overview", "movement", "collision", "network", "performance"]
MODES = ["full", "compact"]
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
            frames: bool, gif: bool, formulas: bool = False, display_scale: float = 1.0,
            size: str | None = None, reserved_top: float = 0.0, categories: list[str] | None = None,
            mode: str = "full", expand: bool = False, pin: list[str] | None = None) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    summary: dict = {"captures": {}}
    for category in categories or ["movement"]:
        for scenario in scenarios:
            command = [godot, "--path", str(project), "--resolution", "320x180", "--script", SCRIPT, "--",
                       "--scenario", scenario, "--out", str(out), "--ticks", ",".join(map(str, ticks[scenario])),
                       "--category", category, "--mode", mode, "--display-scale", str(display_scale)]
            if size:
                command += ["--size", size]
            if reserved_top:
                command += ["--reserved-top", str(reserved_top)]
            if pin:
                command += ["--pin", ",".join(pin)]
            if formulas:
                command.append("--formulas")
            if expand:
                command.append("--expand")
            if frames or gif:
                command.append("--frames")
            result = subprocess.run(command, text=True, capture_output=True, timeout=300)
            output = result.stdout + result.stderr
            errors = [line for line in output.splitlines()
                      if "SCRIPT ERROR" in line or (line.startswith("ERROR:") and 'Condition "ret != noErr"' not in line)]
            if result.returncode != 0 or "MOTION_CAPTURE_OK" not in output or errors:
                raise RuntimeError(f"{category}/{scenario} capture failed ({result.returncode}):\n" + "\n".join(errors or output.splitlines()[-20:]))
            key = f"{category}-{mode}/{scenario}"
            directory = out / key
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
            entry = {"ticks": ticks[scenario], "images": images,
                     **{field: manifest[field] for field in ("size", "display_scale", "reserved_top", "hud_font_size", "panel_font_size",
                                                             "ui_scale", "world_label_size", "layout_fits", "reproducible", "pinned")}}
            if gif:
                entry["gif_sha256"] = sha256(directory / "motion.gif")
            summary["captures"][key] = entry
    (out / "capture.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    return summary


def compare(first: dict, second: dict) -> list[str]:
    differences = []
    for key, entry in first["captures"].items():
        other = second["captures"][key]
        for name, image in entry["images"].items():
            if other["images"].get(name, {}).get("sha256") != image["sha256"]:
                differences.append(f"{key}/{name}")
        if entry.get("gif_sha256") != other.get("gif_sha256"):
            differences.append(f"{key}/motion.gif")
    return differences


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--godot", default="godot")
    parser.add_argument("--project", required=True, type=Path, help="project with addons/ov_toolkit and tests/")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--scenario", action="append", choices=SCENARIOS, help="default: all scenarios")
    parser.add_argument("--category", action="append", help="category id, e.g. " + ", ".join(CATEGORIES) + " (default: movement)")
    parser.add_argument("--mode", choices=MODES, default="full", help="shell compactness level (default full)")
    parser.add_argument("--ticks", action="append", default=[], metavar="SCENARIO=T1,T2",
                        help="override the screenshot ticks of one scenario")
    parser.add_argument("--frames", action="store_true", help="also save every tick for GIFs")
    parser.add_argument("--gif", action="store_true", help="also encode frames into motion.gif (ffmpeg)")
    parser.add_argument("--formulas", action="store_true", help="show the formula text panel beside Movement")
    parser.add_argument("--expand", action="store_true", help="expand the Movement visual captions")
    parser.add_argument("--pin", action="append", help="pin a category's drawings")
    parser.add_argument("--display-scale", "--ui-scale", dest="display_scale", type=float, default=1.0,
                        help="physical display scale text follows; images render at this multiple of 1280x720 (default 1)")
    parser.add_argument("--size", metavar="WxH", help="image size instead of 1280x720 times --display-scale")
    parser.add_argument("--reserved-top", type=float, default=0.0, help="pixels at the top the shell keeps free of panels and labels")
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
    options = dict(formulas=args.formulas, display_scale=args.display_scale, size=args.size, reserved_top=args.reserved_top,
                   categories=args.category, mode=args.mode, expand=args.expand, pin=args.pin)
    if not args.repeat:
        summary = capture(args.godot, project, args.out.resolve(), scenarios, ticks, args.frames, args.gif, **options)
        count = sum(len(entry["images"]) for entry in summary["captures"].values())
        print(json.dumps({"ok": True, "images": count, "out": str(args.out.resolve())}))
        return 0
    runs = [capture(args.godot, project, args.out.resolve() / f"run-{index}", scenarios, ticks, args.frames, args.gif, **options)
            for index in (1, 2)]
    differences = compare(*runs)
    count = sum(len(entry["images"]) for entry in runs[0]["captures"].values())
    count += sum(1 for entry in runs[0]["captures"].values() if "gif_sha256" in entry)
    unreproducible = sorted(key for key, entry in runs[0]["captures"].items() if not entry["reproducible"])
    report = {"ok": not differences, "images": count, "byte_identical": count - len(differences),
              "different": differences, "not_reproducible_by_design": unreproducible, "out": str(args.out.resolve())}
    (args.out.resolve() / "repeat.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))
    return 0 if not differences else 1


if __name__ == "__main__":
    sys.exit(main())
