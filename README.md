# ov-godot-toolkit

Converters and a native runtime that turn Onverse's original Torque content (GUI layouts,
missions, terrain, interiors, DTS shapes) into Godot 4 scenes and resources. ovU-client and
ovU-backend consume it; the original game files are only ever read, never changed.

## Layout

| Folder | What is in it |
| --- | --- |
| `converters/` | Python converters: images, interiors, shapes, terrain, worlds, packages, UI |
| `runtime/` | C++ runtime: `core/` (engine-independent, also linked by the Rust authority) and `godot/` (GDExtension) |
| `transpilers/`, `profiles/` | TorqueScript source manifests and recovered-client profiles |
| `tools/` | Native build profile, packaging, package compile scripts, test and contract checks |
| `tests/` | Python, GDScript and native tests |

Converter output and recovered files go in gitignored folders (`generated/`, `onverse/`, `sources/`).

## Quick start

To run the whole game locally, use [ovu-dev](https://github.com/Onverse-Unbounded-Team/ovu-dev);
it clones this repository beside the client and backend.

Working on the toolkit itself needs Python 3.10+ and Godot 4.7.2 as `godot`:

```sh
python3 -m unittest discover -s tests -t . -p "test_*.py"
```

Tests that need Onverse files or converted content skip and say which variable to set
(for example `ONVERSE_SOURCE_ROOT`). DTS conversion also needs dtslib:
`python3 converters/fetch_dtslib.py`.

Native builds, packaging, the test guard, contract checks and object-storage seeding are in
[BUILDING.md](BUILDING.md).

## Credits

ov-godot-toolkit is part of Onverse Unbounded and builds on years of community work that kept
Onverse alive, above all ovNow. See [CONTRIBUTORS.md](CONTRIBUTORS.md).

## License

MIT ([LICENSE.md](LICENSE.md)). dtslib, which the DTS converter fetches separately, is GPL-3.0
([henrikhasell/io_scene_dts](https://github.com/henrikhasell/io_scene_dts)) and is not included.
Third-party components are listed in [THIRD_PARTY.md](THIRD_PARTY.md).
