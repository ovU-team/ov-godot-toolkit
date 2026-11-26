# Third-party components

This repository is MIT-licensed (see [LICENSE.md](LICENSE.md)). Nothing below is vendored except the attribution files noted.

| Component | URL | Pin | License | How it is used |
| --- | --- | --- | --- | --- |
| dtslib from henrikhasell/io_scene_dts | https://github.com/henrikhasell/io_scene_dts (`dtslib/`) | `5add0eb60d8ed16b80dcbff32f746701a47ce787` | GPL-3.0 | External, not vendored. Fetched by `converters/fetch_dtslib.py` (pin in `converters/dependencies.json`) into the gitignored `third_party/io_scene_dts/`. Imported by the DTS shape converters as an offline conversion-time reader only. |
| SimplyEpic5/io_scene_dts | https://github.com/SimplyEpic5/io_scene_dts | not pinned | MIT | Reference tool for DTS format behavior. No code is included here. |
| SimplyEpic5/io_mesh_ter | https://github.com/SimplyEpic5/io_mesh_ter | not pinned | MIT | Reference tool for TER terrain format behavior. No code is included here. |
| SimplyEpic5/io_dif | https://github.com/SimplyEpic5/io_dif | not pinned | no license file upstream | Reference tool for DIF format behavior only. No code is included here. |
| HiGuyMB PlatinumQuest tools | https://github.com/HiGuyMB | not pinned | see upstream repositories | Used to extract content from Onverse.exe. No code is included here. |
| HiGuyMB/Dif | https://github.com/HiGuyMB/Dif | `818a7d95cb2153d80e16cbdd7463385707da8b9a` | BSD-3-Clause | Reference for the DIF interior format. `converters/interiors/dif/` is a Python port; `tools/third_party/higuy_dif/` keeps the upstream LICENSE and NOTICE. |
| godot-cpp | https://github.com/godotengine/godot-cpp.git | `1b089f20a959e67e79e32e352a57065b3058dbfd` (`tools/native/dependencies.json`) | MIT | Supplied externally to the native build (`OV_GODOT_CPP_DIR`); not vendored. |
