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

- **Godot Engine:** Godot 4.7.x (pinned in `tools/native/dependencies.json`)
- **Python:** Python 3.10+ (for running converter tools and test suites)

### Running Unit & Pipeline Tests

Python pipeline tests:
```bash
python3 -m unittest discover -s tests -t . -p "test_*.py"
```

Tests that need recovered or converted content skip with a reason unless the matching environment variable (for example `ONVERSE_SOURCE_ROOT`, `ONVERSE_SOURCE`, `SLI005_FIXTURES`, `SLI008_FIXTURES`, `OV_GENERATED_ROOT`) is set. Tests that exercise DTS conversion also need dtslib (see License).

Native build and consumer tests: see `CMakeLists.txt` and `tools/native/`.

---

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
