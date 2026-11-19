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

Tests that need recovered or converted content skip with a reason unless the matching environment variable (for example `ONVERSE_SOURCE_ROOT`, `ONVERSE_SOURCE`, `OVU_WORLD_PACKAGE_FIXTURES`, `OVU_ASSET_FIXTURES`, `OV_GENERATED_ROOT`) is set. The earlier names of the fixture variables are still read with a warning (see `tests/converters/env_compat.py`). Tests that exercise DTS conversion also need dtslib (see License).

### Test guard

Two standard-library tools check that a branch's tests protect its changes:

- `tools/test_guard.py` applies simple textual mutants (flipped comparisons, `and`/`or` swaps,
  negated `if` conditions, boolean swaps, `return None`/`null`, deleted statements, numeric
  literal changes) to the changed lines of non-test `.py` and `.gd` files, inside an isolated
  `git archive` copy of the head revision, and runs the tests against each mutant. A mutant
  that makes the tests fail is killed.
- `tools/test_header_lint.py` requires every test added or changed on the branch to carry
  `Protects:` and `Truth:` lines (Python: method or class docstring; GDScript: the `##`/`#`
  block above the function or at the top of the file). A `Truth:` that only names the code
  under test is a warning.

Run both on a lane branch (the base is merge-base'd with `--head`, default `HEAD`):
```bash
python3 tools/test_guard.py --base main --changed-tests-only --json guard.json
python3 tools/test_header_lint.py --base main
```
Useful options: `--test-cmd`, `--max-mutants-per-hunk` (default 4), `--hunk-lines` (hunks are
split into windows of 40 lines), `--timeout`, `--max-runtime`, and `--allow FILE` (lines of
`path[:first-last]  # reason`). Other languages: `--godot-test res://tests/x.gd` (repeatable,
run through `tools/native/run_fixture.py`; the project is the isolated copy, so stage the
addon and `project.godot` into it with `--overlay DIR`, optionally `--godot-marker`), and
`--cpp-build-cmd` with `--cpp-test-cmd` to mutate `.cpp`/`.hpp` (each mutant rebuilds).
Without them, `.gd` and C++ hunks are listed as `MANUAL`.

Reading the report: each hunk window shows its mutant and killed counts. `PROTECTED` means at
least one mutant was killed; `UNPROTECTED` (exit code 1) means mutants ran and none failed a
test, and the survivors are printed as diffs; `ALLOWED` is an allow-listed `UNPROTECTED`;
`NO-MUTANTS` means no candidate mutation applied; `MANUAL` was not run. Survivors inside a
`PROTECTED` hunk still show untested lines. The tool also lists each test function changed on
the branch and whether it failed under any mutant. Tests skipped for missing fixtures kill
nothing, so their hunks read `UNPROTECTED` until the fixtures are set. Mutation is textual
and heuristic: equivalent mutants can survive, and Python mutants are checked with `ast.parse`
while GDScript mutants are only kept to single-line, in-place replacements.

### Contracts and reference

The code is the documentation: every class and public API carries a contract comment
(Doxygen in C++, `##` in GDScript, docstrings in Python). One command lists what lacks one:
```bash
python3 tools/contract_check.py --baseline tools/contract-baseline.txt runtime converters tools transpilers
```
It prints `path:line: kind name` per missing contract and a `checked=N missing=M` summary per
language, and exits 1 when a miss is not in the baseline. The baseline
(`tools/contract-baseline.txt`, lines of `path:kind:name`) may only shrink: remove lines as
contracts are written, never add one. `--format json` gives machine-readable output; the tool
also runs on other repositories (`--write-baseline FILE` writes the current missing set).

Build the C++ reference with `doxygen` from the repository root (create the output folder
first: `mkdir -p build/reference`). The result is `build/reference/html/index.html`; undocumented
items are listed in `build/reference/warnings.log`.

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
To cross-build the Linux arm64 or x86_64 library (glibc 2.34 or newer, libm,
libc++ linked statically; use `zig-x86_64-linux-gnu.cmake` for x86_64) with `zig` on `PATH`, build only the library target; the
protocol constants generator would be a Linux binary, so take
`protocol_constants.json` from the native build above:
```bash
cmake -S . -B build-linux -DCMAKE_TOOLCHAIN_FILE=tools/native/toolchains/zig-aarch64-linux-gnu.cmake \
  -DOV_GODOT_CPP_DIR=<godot-cpp checkout> -DOV_EXTENSION_API=<extension_api.json>
cmake --build build-linux --target ov_toolkit -j4   # build-linux/addon/bin/libov_toolkit.so
```
Pass it to `package_runtime.py` as `--library linux.arm64=<renamed .so>` (or
`linux.x86_64=...`) next to the macOS one.

To cross-build the Windows x86_64 library (a DLL that imports only KERNEL32 and
the Universal CRT forwarders, exports only `ov_toolkit_library_init`, no
libstdc++, libgcc or winpthread DLLs), use `zig-x86_64-windows-gnu.cmake` the same
way; the output is `build-windows/libov_toolkit.dll`. Pass it to
`package_runtime.py` as `--library windows.x86_64=<renamed .dll>`.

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
  --library macos.arm64=<renamed library> --library linux.x86_64=<renamed library> \
  --library windows.x86_64=<renamed library> --library android.arm64=<renamed library> \
  --resources runtime/resources \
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
c++ -std=c++20 -Iruntime/core/include $(find runtime/core -name '*.cpp') tests/native/terrain_relight_test.cpp -o terrain_relight_test && ./terrain_relight_test
c++ -std=c++20 -Iruntime/core/include $(find runtime/core -name '*.cpp') tests/native/terrain_shadow_squares_test.cpp -o terrain_shadow_squares_test && ./terrain_shadow_squares_test
c++ -std=c++20 -Iruntime/core/include $(find runtime/core -name '*.cpp') tests/native/terrain_object_shadow_test.cpp -o terrain_object_shadow_test && ./terrain_object_shadow_test
c++ -std=c++20 -Iruntime/core/include $(find runtime/core -name '*.cpp') tests/native/terrain_interior_shadow_test.cpp -o terrain_interior_shadow_test && ./terrain_interior_shadow_test
c++ -std=c++20 -Iruntime/core/include $(find runtime/core -name '*.cpp') tests/native/terrain_point_light_test.cpp -o terrain_point_light_test && ./terrain_point_light_test
```

`tests/native/terrain_relight_compare.cpp` measures the terrain sun relight against an original `.lm`
terrain page (inputs from `tools/lighting/dump_terrain_reference.py` and `dump_object_mask.py`);
`terrain_relight_bench.cpp` times the page and streamed outputs and counts their heap.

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

Start with an existing prepared Godot consumer project containing the required native
add-ons, runtime scripts and package compiler scripts. Use a read-only recovered source
archive and a mission file inside it. The commands below run from the toolkit checkout;
`<consumer>` is that prepared project, `<mission>` is its source world mission, and
`<archive>` is the source archive root. Generation needs Godot and the converter's
native dependencies. These commands do not prepare those prerequisites.

The folder names under `generated/` and the format IDs, node groups and package magic written into the content
are the component names listed in `converters/content_names.py` (UNB-209). Content converted before that rename,
with `sli005` to `sli010` folders and `sliNNN.*` format IDs, is still read by the catalog builder, the package
unpackers and the native runtime through that table; the packaging scripts `tools/compile_world_package.gd` and
`tools/compile_streaming_package.gd` preload `tools/content_names.gd`, so a consumer project copies that file with them.

```sh
python3 converters/packages/world_packages.py <mission> --output <consumer>/generated/packages
python3 converters/terrain/terrain_materials.py <mission> --output <consumer>/generated/terrain --archive-root <archive>
python3 converters/packages/static_assets.py <mission> --output <consumer>/generated/world
godot --headless --path <consumer> --editor --import --quit
python3 converters/packages/streaming.py Hub2012 --input-root <consumer> --output <consumer>/generated/streaming
python3 converters/packages/catalog.py --world Hub2012 --generated-root <consumer>/generated --source-root <archive> --output <consumer>/generated/catalog/Hub2012.json
```

Use the corresponding mission for `Hub2012` in this example. The world catalog JSON is a
separate authority artifact; the seeder publishes the streaming package and its instance
catalog descriptor, not this JSON. The authority still needs a delivery path to the
catalog and the collision resources referenced by it.

Create a fresh, existing `object_storage_dir` for the initial seed. The seeder verifies
`base.pck` against its streaming manifest, writes packages before the world descriptor,
and refuses corrupt or conflicting stored bytes. Seed with a content-addressed ID:

```sh
python3 converters/packages/seed_object_storage.py --storage <object_storage_dir> \
  --client-version <client> --toolkit-version <version> --toolkit-revision <revision> \
  --converter-output <consumer>/generated/streaming/Hub2012 --world Hub2012 --content-addressed
```

The world ID is `hub2012`; the package ID is its full verified SHA-256. Repeating the
command with identical inputs changes nothing. After generating a new package, rerun
it to publish the new package and update the world descriptor while retaining the old
package. Without the option, the package ID remains `hub2012-base`, and different bytes
under that ID are refused. `--content-addressed` requires `--converter-output` and cannot
be combined with `--package`. Set `ONV_CATALOG_HOST` to a built ovU-backend
`catalog_host` example to run the catalog test.

## Attribution & Acknowledgments

This project builds upon the work of developers, community members, and preservationists who recovered, archived, and maintained surviving Onverse client files (which include client-side assets, while server-side infrastructure was not shared) and reverse-engineering experiments over the years:

- **Tim & Crystal** — Forerunners of the `ovNow` revival effort and early community preservation.
- **PlutoIsAPlanet** — Client preservation, archiving client versions, wiki stewardship, and archival recovery.
- **Biggs** — Archiving client versions, community leadership, guidance, and independent experimentation and testing across `OVNow`.
- **Mango** — Reverse engineering, bytecode decoding, and runtime hooking architecture on the `ovopen` project (2020).
- **Steve Pierce (StevEO) and other developers** — Original creators of Onverse.
- **OVWiki Circle (RubensTUI, Christina, Ethella, Glessy)** — Memories, encouragement, testing, and lending a Claude account 😎.
- **The Onverse Community** — All past guides, players, and contributors who preserved files, screenshots, and memories.

See [CONTRIBUTORS.md](CONTRIBUTORS.md) for further context and details.

---

## License

This project is licensed under the [MIT License](LICENSE.md).

This repository is MIT-licensed. The DTS converter additionally needs **dtslib** from [henrikhasell/io_scene_dts](https://github.com/henrikhasell/io_scene_dts), which is licensed GPL-3.0 and is therefore not included here. Fetch the pinned copy separately with:

```bash
python3 converters/fetch_dtslib.py
```

It is cloned into the gitignored `third_party/io_scene_dts/` and used only as an offline conversion-time tool; it is never linked into or distributed with the Godot runtime. Anything that bundles dtslib is subject to the GPLv3 for that combined distribution. See [THIRD_PARTY.md](THIRD_PARTY.md) for all third-party components, pins and licenses.
