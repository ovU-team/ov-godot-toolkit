#!/usr/bin/env python3
"""Run an isolated Godot fixture; script errors cannot be hidden by exit zero."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--godot", default="godot")
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--script", required=True)
    parser.add_argument("--log", required=True, type=Path)
    parser.add_argument("--marker")
    parser.add_argument("--allow-json-rejections", action="store_true")
    args = parser.parse_args()
    args.log.parent.mkdir(parents=True, exist_ok=True)
    engine_log = args.log.with_name(args.log.stem + ".engine.log")
    fixture_directory = tempfile.TemporaryDirectory(prefix="ov-native-fixture-")
    fixture_environment = os.environ.copy()
    fixture_environment["OV_NATIVE_FIXTURE_ROOT"] = str(Path(fixture_directory.name).resolve(strict=True))
    try:
        result = subprocess.run([args.godot, "--headless", "--path", str(args.project),
                                 "--log-file", str(engine_log), "--script", args.script], text=True, capture_output=True,
                                env=fixture_environment, timeout=120)
        output = result.stdout + result.stderr
        exit_code = result.returncode
    except subprocess.TimeoutExpired as failure:
        def decoded(value):
            return value.decode(errors="replace") if isinstance(value, bytes) else (value or "")
        output = decoded(failure.stdout) + decoded(failure.stderr)
        output += "\nERROR: fixture exceeded 120 seconds\n"
        exit_code = 124
    finally:
        fixture_directory.cleanup()
    args.log.write_text(output)
    errors = []
    for line in output.splitlines():
        if "SCRIPT ERROR:" in line or "Program crashed" in line or "Parse Error:" in line:
            errors.append(line)
        elif line.startswith("ERROR:"):
            if 'Condition "ret != noErr"' in line:
                continue  # Isolated macOS certificate-store query; no network is exercised.
            if args.allow_json_rejections and "Parse JSON failed." in line:
                continue
            errors.append(line)
    if args.marker and args.marker not in output:
        errors.append("required completion marker missing")
    report = {"exit_code": exit_code, "errors": errors,
              "ok": exit_code == 0 and not errors, "log": str(args.log)}
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
