"""The content-name tables of the three languages agree, and the converters read both spellings (UNB-209 step 4a)."""
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from converters import content_names as names  # noqa: E402
from converters.packages.catalog import asset_record, build_catalog  # noqa: E402
from converters.packages.seed_object_storage import from_converter_output  # noqa: E402
from converters.packages.version_manifest.build_manifest import collect_converter_records  # noqa: E402

HPP = ROOT / "runtime/core/include/native_core/content_names.hpp"
GD = ROOT / "tools/content_names.gd"
# Python table name -> (C++ array name, GDScript constant name).
TABLES = {
    "LAYER_FOLDERS": ("layer_folders", "LAYER_FOLDERS"),
    "FORMAT_IDS": ("format_ids", "FORMAT_IDS"),
    "GROUPS": ("groups", "GROUPS"),
    "PACKAGE_MAGICS": ("package_magics", "PACKAGE_MAGICS"),
    "TERRAIN_RUNTIME_SCRIPTS": ("terrain_runtime_scripts", "TERRAIN_RUNTIME_SCRIPTS"),
    "FIELDS": ("fields", "FIELDS"),
    "TEXTS": ("texts", "TEXTS"),
}
PAIR = re.compile(r'[\[{]\s*"([^"]+)"\s*,\s*"([^"]+)"\s*[\]}]')


def cpp_pairs(array: str) -> list:
    text = HPP.read_text(encoding="utf-8")
    return PAIR.findall(re.search(r"inline constexpr Pair " + array + r"\[\] = \{(.*?)\};", text, re.S).group(1))


def gd_pairs(constant: str) -> list:
    text = GD.read_text(encoding="utf-8")
    return PAIR.findall(re.search(r"const " + constant + r": Array = \[(.*?)\]\n", text, re.S).group(1))


class TableAgreementTests(unittest.TestCase):
    def test_the_three_languages_hold_the_same_pairs(self):
        """Protects: a pair added or changed in one table and not the others fails here, so the Python converters, the
        native runtime and the GDScript tools never disagree about which names are retired.
        Truth: the tables themselves must match each other; the contents are fixed by the independent rule tests below."""
        for python_name, (cpp_name, gd_name) in TABLES.items():
            with self.subTest(table=python_name):
                expected = [tuple(pair) for pair in getattr(names, python_name)]
                self.assertTrue(expected)
                self.assertEqual(cpp_pairs(cpp_name), expected)
                self.assertEqual(gd_pairs(gd_name), expected)

    def test_format_ids_follow_the_approved_rule(self):
        """Protects: every format ID drops its slice number and raises its version by one, except the three world
        indexes the maintainer named, and no two current IDs collide.
        Truth: the approved UNB-209 map (`sliNNN.<name>.vN` -> `ovu.<name>.v(N+1)`) and the maintainer's answer of
        2026-11-14 for `world-index` (three names), written out by hand below, not read from the table."""
        named = {
            "sli005.world-index.v2": "ovu.world-index.v3",
            "sli007.world-index.v1": "ovu.terrain-index.v2",
            "sli009.world-index.v1": "ovu.streaming-index.v2",
        }
        for old, new in names.FORMAT_IDS:
            with self.subTest(old=old):
                if old in named:
                    self.assertEqual(new, named[old])
                    continue
                if old == "sli-004-area-directory-v1":  # hyphen form of the UI directory schema; the maintainer named it
                    self.assertEqual(new, "ovu.area-directory.v2")
                    continue
                match = re.fullmatch(r"sli\d{3}\.(.+)\.v(\d+)", old)
                self.assertIsNotNone(match)
                self.assertEqual(new, f"ovu.{match.group(1)}.v{int(match.group(2)) + 1}")
        self.assertEqual(len({new for _, new in names.FORMAT_IDS}), len(names.FORMAT_IDS))
        self.assertEqual(len(names.FORMAT_IDS), 28)

    def test_layers_groups_magic_and_script_follow_the_approved_map(self):
        """Protects: the layer folders, node groups, package magic and terrain script keep the approved names.
        Truth: the approved UNB-209 rename map and the maintainer's follow-up answer of 2026-11-14
        (sli010/avatar to avatar), typed out here."""
        self.assertEqual(dict(names.LAYER_FOLDERS), {
            "sli005": "packages", "sli007": "terrain", "sli008": "world", "sli009": "streaming",
            "sli010/world_catalog": "catalog", "sli010/avatar": "avatar"})
        self.assertEqual(dict(names.GROUPS)["sli007_terrain_camera"], "terrain_camera")
        self.assertEqual({old: new for old, new in names.GROUPS if old.startswith("sli008_placed_")},
                         {f"sli008_placed_{kind}": f"placed_{kind}"
                          for kind in ("interior", "interactive", "static", "static_collision", "liquid")})
        self.assertEqual(names.PACKAGE_MAGICS, (("SLI005ZSTD", "OVUPKZST"),))
        self.assertEqual(names.TERRAIN_RUNTIME_SCRIPTS, (
            ("res://scripts/sli007_terrain_runtime.gd", "res://world/rendering/terrain_runtime.gd"),))

    def test_no_retired_name_is_spelled_outside_the_tables(self):
        """Protects: writers and readers go through the tables, so a retired name typed into converter, tool or
        runtime code fails here.
        Truth: the literal requirement of UNB-209 contract v2 ("old names appear nowhere else in code except the tables and
        tests of the old layout"), a reference outside the code under test; hyphen-form IDs count too (maintainer
        answer of 2026-11-14)."""
        pattern = re.compile(r"sli-?0\d\d|SLI005ZSTD", re.I)
        tables = {ROOT / "converters/content_names.py", HPP, GD}
        offenders = []
        for folder, suffixes in (("converters", (".py", ".json")), ("tools", (".py", ".gd")), ("runtime", (".cpp", ".hpp", ".gd")),
                                 ("transpilers", (".py",))):
            for path in sorted((ROOT / folder).rglob("*")):
                if path.suffix not in suffixes or path in tables or "third_party" in path.parts:
                    continue
                for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                    if pattern.search(line):
                        offenders.append(f"{path.relative_to(ROOT)}:{number}")
        self.assertEqual(offenders, [])


class ReaderTests(unittest.TestCase):
    def test_lookups_accept_both_spellings(self):
        """Protects: readers accept a retired format ID, group or package magic as well as the current one.
        Truth: the pairs of the approved map (`sli008.interior-renderable.v1` and `ovu.interior-renderable.v2`)."""
        self.assertTrue(names.format_matches("sli008.interior-renderable.v1", "ovu.interior-renderable.v2"))
        self.assertTrue(names.format_matches("ovu.interior-renderable.v2", "ovu.interior-renderable.v2"))
        self.assertFalse(names.format_matches("ovu.interior-renderable.v1", "ovu.interior-renderable.v2"))
        self.assertEqual(names.group_names("placed_interior"), ("placed_interior", "sli008_placed_interior"))
        self.assertEqual(names.strip_magic(b"SLI005ZSTD\0body"), b"body")
        self.assertEqual(names.strip_magic(b"OVUPKZST\0body"), b"body")
        self.assertIsNone(names.strip_magic(b"OVUPKZST body"))
        self.assertEqual(names.with_magic(b"x"), b"OVUPKZST\0x")

    def test_layer_folder_prefers_the_current_name_and_falls_back_to_the_retired_one(self):
        """Protects: a consumer converted before the rename is read from its retired folders, and one with both reads
        the current folder.
        Truth: the retired and current folder names of the approved map."""
        with tempfile.TemporaryDirectory() as temporary:
            generated = Path(temporary)
            self.assertEqual(names.resolve_layer(generated, names.WORLD), generated / "world")
            (generated / "sli008").mkdir()
            self.assertEqual(names.resolve_layer(generated, names.WORLD), generated / "sli008")
            (generated / "world").mkdir()
            self.assertEqual(names.resolve_layer(generated, names.WORLD), generated / "world")
            (generated / "sli010/world_catalog").mkdir(parents=True)
            self.assertEqual(names.resolve_layer(generated, names.CATALOG), generated / "sli010/world_catalog")
            self.assertEqual(names.resolve_layer(generated, names.AVATAR), generated / "avatar")
            (generated / "sli010/avatar").mkdir(parents=True)
            self.assertEqual(names.resolve_layer(generated, names.AVATAR), generated / "sli010/avatar")

    def test_interior_metadata_with_the_retired_format_id_is_still_an_interior(self):
        """Protects: the catalog builder treats interior metadata written before the rename as an interior.
        Truth: the real pre-rename writer (fb6a3ae static_assets.py line 1069) wrote the literal `sli008.interior-renderable.v1`
        for interiors, and the known consumer behaviour is that the catalog marks such an asset kind "interior"."""
        for schema in ("sli008.interior-renderable.v1", "ovu.interior-renderable.v2"):
            with self.subTest(schema=schema):
                record = asset_record("a.dif", {"schema": schema, "source": {"sha256": "a" * 64}}, Path("."))
                self.assertEqual(record.get("kind"), "interior")
        self.assertNotIn("kind", asset_record("a.dts", {"schema": "ovu.renderable.v2", "source": {"sha256": "a" * 64}}, Path(".")))

    def _write_layers(self, generated: Path, layers: dict) -> None:
        for folder, files in layers.items():
            for relative, document in files.items():
                path = generated / folder / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(document), encoding="utf-8")

    def test_catalog_reads_an_old_layout_and_a_new_layout_alike(self):
        """Protects: build_catalog over a consumer with the retired layer folders gives the same catalog as over one
        with the current folders, apart from the catalog's own format ID.
        Truth: the same three hand-written documents are written under each layout, a literal fixture; no converter
        output is involved."""
        world = "Hub2012"
        documents = {
            "world": {f"{world}/world_object_records.json": {"records": [], "diagnostics": []}},
            "terrain": {f"{world}/world-records.json": {"records": [], "terrain_assets": []}},
            "streaming": {f"{world}/catalog-manifest.json": {"base_hash": "0" * 64, "chunks": []}},
        }
        retired = {"world": "sli008", "terrain": "sli007", "streaming": "sli009"}
        results = []
        for label in ("current", "retired"):
            with tempfile.TemporaryDirectory() as temporary:
                generated = Path(temporary)
                self._write_layers(generated, {(retired[layer] if label == "retired" else layer): files
                                               for layer, files in documents.items()})
                results.append(build_catalog(world, generated))
        self.assertEqual(results[0]["schema"], "ovu.world-catalog.v2")
        self.assertEqual(results[0], results[1])

    def test_version_manifest_records_read_either_layout(self):
        """Protects: the source-hash records are collected from a consumer with the retired layer folders.
        Truth: the world package manifest is written by hand with a known source hash; the record must carry it."""
        digest = "b" * 64
        manifest = {"source": {"path": "Hub2012.builder.mis", "sha256": digest}}
        for folder in ("packages", "sli005"):
            with self.subTest(folder=folder), tempfile.TemporaryDirectory() as temporary:
                generated = Path(temporary)
                self._write_layers(generated, {folder: {"Hub2012/manifest.json": manifest}})
                rows = collect_converter_records(generated)
                self.assertEqual([(r["area"], r["sha256"]) for r in rows], [("world-packages", digest)])
                self.assertEqual(rows[0]["artifact"], f"{folder}/Hub2012/manifest.json")

    def test_version_manifest_avatar_record_reads_either_layout(self):
        """Protects: the avatar source-hash record is collected from the avatar folder in either spelling.
        Truth: the avatar package is written by hand with a known DTS hash; the record must carry it and the folder
        it was found in (approved map: sli010/avatar to avatar)."""
        digest = "d" * 64
        package = {"source": {"dts": {"path": "a.dts", "sha256": digest}}}
        for folder in ("avatar", "sli010/avatar"):
            with self.subTest(folder=folder), tempfile.TemporaryDirectory() as temporary:
                generated = Path(temporary)
                self._write_layers(generated, {folder: {"avatar.json": package}})
                rows = [r for r in collect_converter_records(generated) if r["area"] == "avatar"]
                self.assertEqual([(r["sha256"], r["artifact"]) for r in rows], [(digest, f"{folder}/avatar.json")])

    def test_table_files_are_bound_into_the_converter_profiles(self):
        """Protects: a change to a content-name table shows as tool drift of the areas that use it.
        Truth: UNB-209 maintainer answer of 2026-11-14 (add both table files to CONVERTER_PROFILES)."""
        from converters.packages.version_manifest.build_manifest import CONVERTER_PROFILES
        for area in ("world-packages", "streaming"):
            self.assertIn("converters/content_names.py", CONVERTER_PROFILES[area]["converters"])
            self.assertIn("tools/content_names.gd", CONVERTER_PROFILES[area]["converters"])
        for area in ("terrain", "world-assets", "collision", "world-catalog", "instance"):
            self.assertIn("converters/content_names.py", CONVERTER_PROFILES[area]["converters"])

    def test_seed_entry_scene_follows_the_layout_the_package_was_built_in(self):
        """Protects: a package built before the rename gets its entry scene and UID registry under the retired world
        folder, and a current package under the current one, so the descriptor names files the package holds.
        Truth: the package's own recorded registry path (`import_provenance.uid_registry_path`), written by hand."""
        digest = "c" * 64
        for folder in ("world", "sli008"):
            with self.subTest(folder=folder), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary)
                (directory / "base.pck").write_bytes(b"PCK")
                from hashlib import sha256
                pack_hash = sha256(b"PCK").hexdigest()
                (directory / "catalog-manifest.json").write_text(json.dumps({
                    "world_id": "Hub2012", "base_package_sha256": pack_hash,
                    "import_provenance": {"uid_registry_path": f"res://generated/{folder}/Hub2012/resource-uids.json",
                                          "uid_registry_sha256": digest}}), encoding="utf-8")
                result = from_converter_output(directory, "Hub2012")
                self.assertEqual(result["entry_scene"], f"res://generated/{folder}/Hub2012/Hub2012.tscn")
                self.assertEqual(result["uid_registry"]["path"], f"res://generated/{folder}/Hub2012/resource-uids.json")


if __name__ == "__main__":
    unittest.main()
