# torque3d-to-godot

A pipeline and compatibility runtime for converting and reconstructing Torque Game Engine (TGE) / Torque 3D assets, GUI layouts, datablocks, world missions, terrain, and network protocols into native Godot 4.

Originally developed under the internal working title `godot-port` for preserving and reconstructing vintage Onverse clients, this repository provides algorithmic converters, typed intermediate representations (IR), and clean Godot scenes/resources without modifying original recovered game archives.

> **Status:** Private pre-release repository undergoing preparation for eventual public open-source release.

Delivery status and scope are tracked in the ovU ledger repository, not in this repository.

---

## Overview

The Torque Game Engine family (including TGE, TGEA, and early Torque 3D) powers a significant era of virtual worlds, MMOs, and indie games. Modern preservation efforts often face the challenge of defunct 32-bit x86 C++ engines, missing server backends, and platform obsolescence.

`torque3d-to-godot` tackles this through an automated, version-aware migration architecture:

- **GUI & Layout Conversion:** Lexes and parses Torque `.gui` control declarations and profiles into native Godot `.tscn` scenes, `Theme` resources, and 9-slice StyleBoxes with exact geometric coordinates and control anchors.
- **Mission & World Extraction:** Parses Torque `.mis` mission files and `.builder.mis` layouts into structured JSON World Intermediate Representation (IR), preserving coordinate transformations, spatial bounds, and object hierarchies.
- **Terrain & Material Synthesis:** Decodes vintage binary terrain heightmaps (`.ter` format v5) and converts them into Godot-native heightmaps integrated with [Terrain3D](https://github.com/TokisanGames/Terrain3D).
- **Shape & Model Geometry:** Converts Torque DTS (3-Space Shape) bind-pose geometry, mesh primitives, materials, and bounding boxes into Godot-compatible meshes.
- **Local Authority & Streaming:** Provides headless and visual verification of chunked spatial loading, scene instantiation, and client-side testing harnesses.

---

## Architecture Principles

1. **Strict Source Read-Only Boundary:** Original game client dumps, assets, and scripts remain completely untouched and immutable. All generation happens programmatically into `generated/`.
2. **Algorithmic Parsing over Transpilation:** Rather than attempting an unsafe generic TorqueScript-to-GDScript transpiler that fails on compiled C++ subsystems, declarative data and layouts are parsed into canonical IR before emitting native Godot resources.
3. **Reproducibility & Traceability:** Every converted resource links back to its source file path, byte span, and cryptographic SHA-256 hash.

---

## Directory Layout

```
.
├── runtime/         # Native C++ runtime: engine-independent core and the Godot GDExtension
│   ├── core/        #   Engine-independent runtime
│   ├── godot/       #   GDExtension classes (core, network, content, motion, controls, rendering)
│   └── resources/   #   Shader sources
├── converters/      # Python converters (images, interiors, shapes, terrain, packages, ui)
├── transpilers/     # TGE source-manifest and IR pipeline
├── profiles/        # Recovered-client structure profiles
├── tools/           # Native build profile and packaging helpers, PCK compile scripts
│   ├── native/      #   Pinned dependency profile and fixture runners
│   └── third_party/ #   Attribution for referenced third-party work
├── tests/           # Python and GDScript test suites, native differential references
├── examples/        # Native consumer example projects
├── CMakeLists.txt   # Native GDExtension build (godot-cpp is supplied externally)
├── THIRD_PARTY.md   # Third-party components, pins and licenses
├── LICENSE.md       # Project license (MIT)
├── CONTRIBUTORS.md  # Attribution and historical preservation credits
├── CONTRIBUTING.md  # Contributor guidelines and development workflow
├── CODE_OF_CONDUCT.md # Community code of conduct
├── AGENTS.md        # Guidelines and boundaries for autonomous AI coding agents
└── SECURITY.md      # Security reporting policy
```

Gitignored working directories (`generated/`, `ovNow/`, `onverse/`, `sources/`, `evidence/`, `third_party/`, `build/`) hold converter output, recovered source corpora and fetched dependencies; none of them are part of this repository.

---

## Getting Started

### Prerequisites

- **Godot Engine:** Godot 4.7.2 on `PATH` as `godot` (pinned in `tools/native/dependencies.json`).
- **Python:** Python 3.10+ (converter tools and Python test suites).
- **Native build only:** CMake 3.24+, a C++20 compiler (Clang or GCC), a
  [godot-cpp](https://github.com/godotengine/godot-cpp) checkout at the commit
  pinned in `tools/native/dependencies.json`, and an `extension_api.json`
  dumped by the pinned Godot. No sibling repositories are needed.

### Running Unit & Pipeline Tests

Python pipeline tests (no build needed):
```bash
python3 -m unittest discover -s tests -t . -p "test_*.py"
```

Tests that need recovered or converted content skip with a reason unless the matching environment variable (for example `ONVERSE_SOURCE_ROOT`, `ONVERSE_SOURCE`, `SLI005_FIXTURES`, `SLI008_FIXTURES`, `OV_GENERATED_ROOT`) is set. Tests that exercise DTS conversion also need dtslib (see License).

### Native build and tests

Produce the API dump and compare its SHA-256 with `extension_api_sha256` in
`tools/native/dependencies.json`:
```bash
godot --headless --dump-extension-api   # writes extension_api.json in the current directory
shasum -a 256 extension_api.json
```

Build the GDExtension (the build never fetches godot-cpp; the paths are required):
```bash
cmake -S . -B build -DOV_GODOT_CPP_DIR=<godot-cpp checkout> -DOV_EXTENSION_API=<extension_api.json>
cmake --build build -j
```
The library is written to `build/addon/bin/libov_toolkit.<ext>`. The build also
writes `build/addon/protocol_constants.json`, generated from
`runtime/core/include/native_core/protocol_constants.hpp`; the package carries it
and the backend reads it at build time.

Package it (the library must be copied or renamed to the platform file name,
for example `libov_toolkit.macos.arm64.dylib`; platforms are listed in
`tools/native/package_runtime.py`):
```bash
python3 tools/native/package_runtime.py build --output <new dir> --version "$(cat VERSION)" \
  --source-identity sha256:<64 hex> --source-commit <full commit> \
  --dependency-lock tools/native/dependencies.json \
  --library macos.arm64=<renamed library> --resources runtime/resources \
  --protocol-constants build/addon/protocol_constants.json
python3 tools/native/package_runtime.py verify <new dir>/addons/ov_toolkit
```
Library bytes depend on the compiler and build settings, so a rebuilt package
generally has a different manifest SHA-256 than the one consumers pin.
Consumers (and `tools/native/verify_consumers.py`, which also needs absolute
`--addon`, `--examples-root` and `--godot` paths) accept only their pinned
manifest hash and source identity.

Engine-independent C++ checks build without Godot:
```bash
c++ -std=c++20 -Iruntime/core/include $(find runtime/core -name '*.cpp') tests/native/runtime_test.cpp -o runtime_test && ./runtime_test
c++ -std=c++20 -Iruntime/core/include $(find runtime/core -name '*.cpp') tests/native/ordered_workers_test.cpp -o ordered_workers_test && ./ordered_workers_test
```

Godot-side native tests (`tests/native*/test_*.gd`) run headless in a project
that has the packaged `addons/ov_toolkit` and a `project.godot`, for example
the repository root with the package copied in:
```bash
godot --headless --import
godot --headless --script res://tests/native/test_core_binding.gd
```
`tests/native_rendering/test_terrain_runtime.gd` and
`tests/native_transport/test_websocket_endpoint.gd` must instead run through
`tools/native/run_fixture.py`, which supplies an isolated fixture directory
(the WebSocket test also needs `OV_WEBSOCKET_PORT` set to a free unprivileged
loopback port):
```bash
OV_WEBSOCKET_PORT=45871 python3 tools/native/run_fixture.py --project "$PWD" \
  --script res://tests/native_transport/test_websocket_endpoint.gd --log <log file>
```

---

### Seeding an instance's object storage

`converters/packages/seed_object_storage.py` publishes an SLI-009 world directory
(`base.pck`, `catalog-manifest.json`) into an ovU instance's `object_storage_dir` in the layout
its world catalog serves. It is atomic per file, idempotent, and refuses to replace a stored
package whose hash differs or to proceed over a stored package that no longer matches its
recorded hash.

```sh
python3 converters/packages/seed_object_storage.py --storage <object_storage_dir> \
  --client-version <client> --toolkit-version <version> --toolkit-revision <revision> \
  --converter-output generated/sli009/Hub2012 --world Hub2012
```

The world id is the lowercase world name (`hub2012`) and the package id is `<world id>-base`.
Set `ONV_CATALOG_HOST` to a built ovU-backend `catalog_host` example to run the catalog test.

## Credits

ov-godot-toolkit is part of Onverse Unbounded and builds on years of community work that kept
Onverse alive, above all ovNow. See [CONTRIBUTORS.md](CONTRIBUTORS.md).

## License

This project is licensed under the [MIT License](LICENSE.md).

This repository is MIT-licensed. The DTS converter additionally needs **dtslib** from [henrikhasell/io_scene_dts](https://github.com/henrikhasell/io_scene_dts), which is licensed GPL-3.0 and is therefore not included here. Fetch the pinned copy separately with:

```bash
python3 converters/fetch_dtslib.py
```

It is cloned into the gitignored `third_party/io_scene_dts/` and used only as an offline conversion-time tool; it is never linked into or distributed with the Godot runtime. Anything that bundles dtslib is subject to the GPLv3 for that combined distribution. See [THIRD_PARTY.md](THIRD_PARTY.md) for all third-party components, pins and licenses.
