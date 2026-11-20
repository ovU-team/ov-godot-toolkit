"""Terrain lightmap page import: the page must reach the renderer byte for byte."""
from __future__ import annotations

import hashlib
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from converters.lighting.interior_lightmaps import png_rgb
from converters.lighting.terrain_lightmap import PAGE_SIZE, expand5, write_page

LOADER = """extends SceneTree
func _init():
	var img: Image = (load("res://terrain_lightmap/page.png") as Texture2D).get_image()
	if img.is_compressed():
		img.decompress()
	print("FORMAT ", img.get_format(), " MIPS ", img.has_mipmaps(), " SIZE ", img.get_width(), "x", img.get_height())
	print("SHA256 ", Marshalls.raw_to_base64(img.get_data()).sha256_text())
	quit()
"""


def expanded_page() -> bytes:
    """Every one of the 32 five-bit levels appears in every channel, in a pattern that shifts per channel and row."""
    out = bytearray()
    for y in range(PAGE_SIZE):
        for x in range(PAGE_SIZE):
            out += bytes((expand5((x + y) % 32), expand5((x * 3 + y) % 32), expand5((x + y * 5 + 7) % 32)))
    return bytes(out)


@unittest.skipUnless(shutil.which("godot"), "godot executable not on PATH; the page import is not measured")
class TerrainPageImportTests(unittest.TestCase):
    """Protects: the terrain lightmap page imports lossless with no mip chain, on every platform, so the shader
    samples exactly the 5-bit values the converter expanded; a lossy VRAM import (compress/mode=2) would alter texels.
    Truth: the decoded texture (a real headless Godot import and load) equals the expanded 8-bit page byte for byte;
    the page is 512 x 512 RGB8 (hand: 262,144 texels * 3 = 786,432 bytes) and the shader reads it with texture() at
    filter_linear, no lod, so mips are not needed (runtime/resources/shaders/source_terrain_lightmap.gdshader line 43 and 65).
    """
    def test_import_params_are_lossless_without_mipmaps(self):
        with tempfile.TemporaryDirectory() as tmp:
            sidecar = write_page(Path(tmp), png_rgb(PAGE_SIZE, PAGE_SIZE, expanded_page())).read_text().splitlines()
        for line in ("compress/mode=0", "mipmaps/generate=false", "detect_3d/compress_to=0"):
            self.assertIn(line, sidecar)

    def test_decoded_texture_equals_the_expanded_page(self):
        raw = expanded_page()
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "project.godot").write_text('config_version=5\n[rendering]\nrenderer/rendering_method="gl_compatibility"\n')
            folder = project / "terrain_lightmap"
            folder.mkdir()
            write_page(folder, png_rgb(PAGE_SIZE, PAGE_SIZE, raw))
            (project / "load.gd").write_text(LOADER)
            subprocess.run(["godot", "--headless", "--path", str(project), "--import"], capture_output=True, text=True, timeout=300)
            run = subprocess.run(["godot", "--headless", "--path", str(project), "--script", "res://load.gd"],
                                 capture_output=True, text=True, timeout=120)
        import base64
        expected = hashlib.sha256(base64.b64encode(raw)).hexdigest()
        self.assertIn(f"SHA256 {expected}", run.stdout, run.stdout + run.stderr)
        self.assertIn(f"SIZE {PAGE_SIZE}x{PAGE_SIZE}", run.stdout)
        self.assertIn("MIPS false", run.stdout)
