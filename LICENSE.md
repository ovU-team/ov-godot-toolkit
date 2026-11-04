MIT License

Copyright (c) 2026 https://github.com/akippnn and the torque3d-to-godot Contributors.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

---

### Third-Party Components

This repository is licensed under the MIT License above. Third-party components retain their own licenses; see [THIRD_PARTY.md](THIRD_PARTY.md) for the full list.

- **dtslib** (https://github.com/henrikhasell/io_scene_dts, `dtslib/`, commit `5add0eb60d8ed16b80dcbff32f746701a47ce787`) is licensed GPL-3.0 and is **not included** in this repository. The DTS converter needs it fetched separately (`python3 converters/fetch_dtslib.py`, into the gitignored `third_party/io_scene_dts/`). It is used only as an offline conversion-time tool and is never linked into or distributed with the Godot runtime.
- **HiGuyMB/Dif** (BSD-3-Clause): the DIF reader in `converters/interiors/dif/` is a Python port. License and notice are kept in `tools/third_party/higuy_dif/`.
