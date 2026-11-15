"""Optimisation passes (UNB-222) and the first pass, solid textures drawn opaque (UNB-224)."""
import dataclasses
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from converters.packages import optimisation_passes as passes  # noqa: E402

try:
    from converters.packages import static_assets as assets
except ImportError as missing:  # dtslib is fetched separately (converters/fetch_dtslib.py)
    assets = None
    MISSING = str(missing)
else:
    MISSING = ""


def material(slot, policy, *, alpha_present=True, alpha_min=0, ifl=None, name="m", resource=True):
    stats = None if alpha_min is None else {"min": alpha_min, "max": 255, "zero_count": 0, "partial_count": 0, "opaque_count": 0}
    return {"material_slot": slot, "source_name": name, "declared_policy": policy, "ifl_animation": ifl,
            "render_options": {"unshaded": False, "texture_repeat": True},
            "godot_resource": f"renderables/{'ab' * 32}/materials/material_{slot}.tres" if resource else None,
            "texture": {"export_path": f"textures/{name}.png", "width": 64, "height": 32,
                        "alpha_channel_present": alpha_present, "alpha_stats": stats}}


class TestSolidTextureRule(unittest.TestCase):
    def decide(self, policy, present, low, animated=False):
        return passes.solid_texture_drawn_opaque(passes.MaterialFacts(policy, animated, present, low))

    def test_only_alpha_tests_that_can_never_fail_become_opaque(self):
        """Protects: UNB-224, a material turns opaque only when its alpha test (GL_GREATER 0.5) passes for every pixel.
        Truth: TSMesh::setMaterial 0x8390f00 enables the test from a flag alone; a texture whose lowest alpha is 255, or
        that has no alpha channel, gives 255 for every filtered sample, so the test cannot reject a pixel. A single texel
        at 254 is already not proven (hand-chosen boundary), and 0 is a real cut-out."""
        self.assertEqual(self.decide("cutout", False, None).policy, "opaque")
        self.assertEqual(self.decide("cutout", True, 255).policy, "opaque")
        self.assertIsNone(self.decide("cutout", True, 254))
        self.assertIsNone(self.decide("cutout", True, 0))

    def test_unknown_animated_and_blended_materials_are_left_alone(self):
        """Protects: nothing is changed on facts the converter does not have: an image that could not be inspected
        (alpha_channel_present None, or a channel without statistics), an IFL material (only frame 0 was inspected), and
        every policy other than the alpha test.
        Truth: the rule's own statement of what proves a picture identical; these cases are outside the proof."""
        self.assertIsNone(self.decide("cutout", None, None))
        self.assertIsNone(self.decide("cutout", True, None))
        self.assertIsNone(self.decide("cutout", False, None, animated=True))
        for policy in ("opaque", "blend", "additive", "unresolved"):
            self.assertIsNone(self.decide(policy, False, None))


class TestPassSelection(unittest.TestCase):
    def test_presets_run_the_right_picture_classes_in_order(self):
        """Protects: UNB-222 gate classes: "none" runs nothing, Classic runs no pass that may change the picture, and
        Faithful runs every pass, all in the order of PASSES.
        Truth: the maintainer's definition, 2026-11-15: Classic is the pixel-exact original, Faithful is optimised."""
        self.assertEqual(passes.select("none"), ())
        self.assertTrue(all(p.picture == passes.IDENTICAL for p in passes.select("classic")))
        self.assertEqual(passes.select("faithful"), passes.PASSES)
        self.assertEqual([p.id for p in passes.select("classic")], [p.id for p in passes.PASSES if p.picture == passes.IDENTICAL])
        with self.assertRaises(ValueError):
            passes.select("enhanced-maybe")

    def test_pass_ids_are_unique_and_versions_positive(self):
        """Protects: a report row names exactly one rule version. Truth: the report format (pass id + version)."""
        self.assertEqual(len({p.id for p in passes.PASSES}), len(passes.PASSES))
        self.assertTrue(all(p.version >= 1 and p.picture in (passes.IDENTICAL, passes.DEVIATION) for p in passes.PASSES))


class TestMaterialRecords(unittest.TestCase):
    def test_a_pass_cannot_see_a_name(self):
        """Protects: UNB-222 gate rules ("no pass reads an object or world name"): the facts handed to a pass hold the
        policy, two alpha facts and one flag, and two assets that differ only in every name and path get the same changes.
        Truth: the maintainer's rule "a deterministic algorithm ... do not handpick", 2026-11-15."""
        self.assertEqual({f.name for f in dataclasses.fields(passes.MaterialFacts)}, {"policy", "animated", "alpha_channel_present", "alpha_min"})
        first = [material(0, "cutout", alpha_present=False, alpha_min=None, name="hub_lamp"), material(1, "cutout", alpha_min=0, name="hub_leaf")]
        second = json.loads(json.dumps(first).replace("hub_", "renamed_world_").replace("ab" * 32, "cd" * 32))
        rows_a = passes.optimise_materials(first, passes.select("classic"))
        rows_b = passes.optimise_materials(second, passes.select("classic"))
        strip = lambda rows: [(r["material_slot"], r["applied"], r["before"], r["after"]) for r in rows]
        self.assertEqual(strip(rows_a), strip(rows_b))
        self.assertEqual([r["material_slot"] for r in rows_a], [0])

    def test_records_keep_the_original_policy_and_undo_cleanly(self):
        """Protects: declared_policy (the original's policy) is never rewritten; the change is recorded beside it with the
        pass, version, rule and matched facts; running with no passes removes it again; a material without a Godot
        resource is skipped.
        Truth: hand-built records: slot 0 solid (changes), slot 1 real cut-out, slot 2 solid but without a resource."""
        records = [material(0, "cutout", alpha_min=255), material(1, "cutout", alpha_min=0), material(2, "cutout", alpha_min=255, resource=False)]
        rows = passes.optimise_materials(records, passes.select("classic"))
        self.assertEqual(len(rows), 1)
        self.assertEqual((records[0]["declared_policy"], records[0]["effective_policy"]), ("cutout", "opaque"))
        applied = records[0]["optimisation"][0]
        self.assertEqual((applied["pass"], applied["version"], applied["picture"], applied["from"], applied["to"]),
                         ("solid-texture-drawn-opaque", 1, "identical", "cutout", "opaque"))
        self.assertEqual(applied["matched"], {"alpha_channel_present": True, "alpha_min": 255})
        self.assertNotIn("effective_policy", records[1]); self.assertNotIn("effective_policy", records[2])
        self.assertEqual(passes.optimise_materials(records, ()), [])
        self.assertNotIn("effective_policy", records[0]); self.assertNotIn("optimisation", records[0])

    def test_report_bytes_do_not_depend_on_row_order(self):
        """Protects: UNB-222 gate deterministic, for the report: the same changes give the same document whatever order
        the assets were converted in. Truth: two hand-built row lists in opposite order."""
        row = lambda digest, slot: {"asset_sha256": digest, "material_slot": slot, "applied": [{"pass": "solid-texture-drawn-opaque"}]}
        one = passes.build_report("W", "classic", passes.select("classic"), [row("b", 1), row("a", 2), row("b", 0)])
        two = passes.build_report("W", "classic", passes.select("classic"), [row("b", 0), row("b", 1), row("a", 2)])
        self.assertEqual(json.dumps(one, sort_keys=True), json.dumps(two, sort_keys=True))
        self.assertEqual([(r["asset_sha256"], r["material_slot"]) for r in one["changes"]], [("a", 2), ("b", 0), ("b", 1)])
        self.assertEqual((one["changed_material_count"], one["changed_by_pass"]), (3, {"solid-texture-drawn-opaque": 3}))


@unittest.skipIf(assets is None, MISSING)
class TestAssetFiles(unittest.TestCase):
    def build(self, root):
        digest = "ab" * 32
        records = [material(0, "cutout", alpha_min=255, name="solid"), material(1, "cutout", alpha_min=0, name="leaf")]
        asset_dir = root / "renderables" / digest
        (asset_dir / "materials").mkdir(parents=True); (root / "assets").mkdir()
        for record in records:
            assets._godot_material(root / record["godot_resource"], "cutout", "../" + record["texture"]["export_path"])
        (asset_dir / "mesh.obj").write_text("usemtl material_0\nf 1 2 3\nf 1 3 4\nf 1 4 5\nusemtl material_1\nf 5 6 7\n", encoding="utf-8")
        return {"source": {"sha256": digest, "reference": "~/data/live_assets/shapes/x.dts"}, "materials": records}

    def test_material_files_follow_the_passes_and_return_to_the_original_bytes(self):
        """Protects: UNB-222/UNB-224 on disk: the changed material loses its alpha test, the real cut-out keeps its file
        byte for byte, the report row counts the surface, its triangles and its texels, and a later run without passes
        restores the original bytes (gate neutral for a reused output folder).
        Truth: the material text the converter wrote before the passes ran; 3 hand-written faces under material_0;
        a 64 x 32 texture (2,048 texels)."""
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); asset = self.build(root)
            solid = root / asset["materials"][0]["godot_resource"]; leaf = root / asset["materials"][1]["godot_resource"]
            original_solid = solid.read_bytes(); original_leaf = leaf.read_bytes()
            self.assertIn(b"transparency = 2", original_solid)
            rows = assets.apply_material_passes(asset, root, passes.select("classic"))
            self.assertEqual(len(rows), 1)
            self.assertNotIn(b"transparency", solid.read_bytes())
            self.assertEqual(leaf.read_bytes(), original_leaf)
            self.assertEqual(rows[0]["before"], {"policy": "cutout", "surfaces": 1, "triangles": 3, "texels": 2048})
            self.assertEqual(rows[0]["after"], {"policy": "opaque", "surfaces": 1, "triangles": 3, "texels": 2048})
            self.assertEqual((rows[0]["asset_sha256"], rows[0]["source_reference"]), ("ab" * 32, "~/data/live_assets/shapes/x.dts"))
            saved = json.loads((root / "assets" / ("ab" * 32 + ".json")).read_text())
            self.assertEqual(saved["materials"][0]["effective_policy"], "opaque")
            self.assertEqual(assets.apply_material_passes(asset, root, ()), [])
            self.assertEqual(solid.read_bytes(), original_solid)
            self.assertNotIn("effective_policy", json.loads((root / "assets" / ("ab" * 32 + ".json")).read_text())["materials"][0])

    def test_no_passes_on_a_fresh_asset_write_nothing(self):
        """Protects: UNB-222 gate neutral: a conversion without passes touches no file of an asset.
        Truth: the folder listing and bytes before the call."""
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); asset = self.build(root)
            before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
            self.assertEqual(assets.apply_material_passes(asset, root, ()), [])
            self.assertEqual({p: p.read_bytes() for p in root.rglob("*") if p.is_file()}, before)


if __name__ == "__main__":
    unittest.main()
