"""Small converted world with source blockers, built by the real pipeline.

The mission below goes through parse_world_records, compile_world (which runs
emit_blockers) and build_catalog, so the files under <directory>/generated are
exactly what the converter and catalog emit. Only the SLI-007 terrain records
and the SLI-009 catalog manifest are stubs: the catalog needs them, but they
carry no blockers. The world is named Hub2012 because the catalog accepts only
real world names; its content is this fixture.

Godot frame = (source x, source z, -source y). Each blocker's object box is
(-dx,-dy,0)..(dx,dy,dz) times its scale (VehicleBlocker::onAdd 0x5104d0), so
with dimensions 0.5 0.5 1:

- wall:     position 0 3 10, scale 8 0.5 3 -> x [-4, 4], y [10, 13], z [-3.25, -2.75]
- turned:   position -10 0 10, rotated 90 degrees about z, scale 8 0.5 3
            -> x [-10.25, -9.75], y [10, 13], z [-4, 4]
- vehicle:  position 8 0 10, scale 4 4 3 -> x [6, 10], y [10, 13], z [-2, 2]

Run as a script to write the fixture for tests/native_static/test_blocker_pipeline.gd:
    python3 -m tests.converters.blocker_pipeline_fixture <directory>
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

MISSION = """//--- OBJECT WRITE BEGIN ---
new SimGroup(MissionGroup) {
   canSaveDynamicFields = "1";

   new ClientEditPlayerBlocker() {
      canSaveDynamicFields = "1";
      position = "0 3 10";
      rotation = "1 0 0 0";
      scale = "8 0.5 3";
      dimensions = "0.5 0.5 1";
   };
   new ClientEditPlayerBlocker() {
      canSaveDynamicFields = "1";
      position = "-10 0 10";
      rotation = "0 0 1 90";
      scale = "8 0.5 3";
      dimensions = "0.5 0.5 1";
   };
   new ClientEditVehicleBlocker() {
      canSaveDynamicFields = "1";
      position = "8 0 10";
      rotation = "1 0 0 0";
      scale = "4 4 3";
      dimensions = "0.5 0.5 1";
   };
};
//--- OBJECT WRITE END ---
"""
WORLD = "Hub2012"


def build(directory: Path) -> Path:
    """Writes the fixture under directory; returns the catalog path."""
    from converters.packages.catalog import build_catalog, canonical
    from converters.packages.sli008_static_assets import compile_world

    directory.mkdir(parents=True, exist_ok=True)
    mission = directory / f"{WORLD}.builder.mis"
    mission.write_text(MISSION, encoding="utf-8")
    generated = directory / "generated"
    compile_world(mission, generated / "sli008")
    stub7 = generated / "sli007" / WORLD
    stub7.mkdir(parents=True, exist_ok=True)
    (stub7 / "world-records.json").write_bytes(canonical({"records": [], "terrain_assets": []}))
    stub9 = generated / "sli009" / WORLD
    stub9.mkdir(parents=True, exist_ok=True)
    (stub9 / "catalog-manifest.json").write_bytes(canonical({"base_hash": "0" * 64, "chunks": []}))
    catalog = build_catalog(WORLD, generated)
    path = generated / "sli010" / "world_catalog" / f"{WORLD}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical(catalog))
    return path


if __name__ == "__main__":
    print(json.dumps({"catalog": str(build(Path(sys.argv[1]).resolve()))}))
