from __future__ import annotations
import json, os, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from converters.content_names import WORLD, resolve_layer
from converters.packages.catalog import WORLD_NAMES, adapt_permission_area, build_all, build_catalog, canonical, source_asset_path, validate_catalog

# ONVERSE_SOURCE_ROOT: read-only source corpus; OV_GENERATED_ROOT: output of the
# terrain and world asset converters (generated/ layout).
SOURCE = Path(os.environ["ONVERSE_SOURCE_ROOT"]) if os.environ.get("ONVERSE_SOURCE_ROOT") else None
GENERATED = Path(os.environ["OV_GENERATED_ROOT"]) if os.environ.get("OV_GENERATED_ROOT") else None
if SOURCE is None or GENERATED is None or not resolve_layer(GENERATED, WORLD).is_dir():
    raise unittest.SkipTest("set ONVERSE_SOURCE_ROOT and OV_GENERATED_ROOT (converted terrain and world asset output) to run catalog tests")

def _within(value, spec):
    lo_kind, lo_v, hi_v, hi_kind = spec
    return (value >= lo_v if lo_kind == "closed" else value > lo_v) and (value <= hi_v if hi_kind == "closed" else value < hi_v)

class TestWorldCatalog(unittest.TestCase):
    def test_catalog_referential_integrity_and_nonzero_assets(self):
        for world in WORLD_NAMES:
            c = build_catalog(world, GENERATED, SOURCE)
            assert not validate_catalog(c)
            assert c["assets"] and c["objects"] and c["chunks"]
            assert c["stats"]["assets"] > 0 and c["stats"]["placeable_objects"] > 0
            for obj in c["objects"].values():
                if obj["asset_id"]:
                    assert obj["asset_id"] in c["assets"]
                assert len(obj["source_hash"]) == 64
            for chunk in c["chunks"].values():
                assert all(status == "verified" for status in chunk["dependency_status"].values())
                assert set(chunk["resolved_resource_hashes"]) == set(chunk["dependencies"])
            assert c["permission_areas"]
            for area in c["permission_areas"].values():
                assert area["status"] == "verified_source_transform"
                assert area["bounds"]["space"] == "godot_world"
                lo = area["bounds"]["godot_min"]
                hi = area["bounds"]["godot_max"]
                assert len(lo) == 3 and len(hi) == 3
                assert all(lo[i] < hi[i] for i in range(3))

    def test_interior_objects_have_source_bounds_and_count_for_collision(self):
        """Protects: the catalog built from converted output in either layer-folder spelling gives every placed interior its source bounds and counts it for collision.
        Truth: the recovered archive's converted output selected with OV_GENERATED_ROOT; the bounds in the interior metadata are compared with the catalog's, both read from disk; skipped without the corpus."""
        for world in WORLD_NAMES:
            c = build_catalog(world, GENERATED, SOURCE)
            interiors = [o for o in c["objects"].values() if o["class"] in ("InteriorInstance", "ClientEditInteriorInstance") and o["disposition"] not in ("blocked", "unsupported")]
            assert interiors and c["stats"]["interior_objects"] == len(interiors)
            assert c["stats"]["interior_objects_with_bounds"] == len(interiors)
            for obj in interiors:
                asset = c["assets"][obj["asset_id"]]
                assert asset.get("kind") == "interior" and asset["resource"]["collision"]["status"] == "source"
                meta = json.loads((resolve_layer(GENERATED, WORLD) / world / asset["resource"]["metadata"]).read_text())
                assert obj["bounds"] == asset["bounds"] and obj["bounds"]["space"] == "asset_local"
                for i in range(3):
                    assert obj["bounds"]["godot_min"][i] <= min(meta["bounds"]["min"][i], meta["source_bounds"]["min"][i])
                    assert obj["bounds"]["godot_max"][i] >= max(meta["bounds"]["max"][i], meta["source_bounds"]["max"][i])
                assert obj["collision_profile"] == "source" and not any(d["code"] == "asset_bounds_unknown" for d in obj["diagnostics"])
            statics = sum(1 for o in c["objects"].values() if o["class"] == "ClientEditTSStatic" and o.get("bounds") and o["disposition"] == "converted_candidate")
            assert c["stats"]["placeable_objects"] >= statics + len(interiors)

    def test_catalog_deterministic_two_builds(self):
        for world in WORLD_NAMES:
            a = build_catalog(world, GENERATED, SOURCE)
            b = build_catalog(world, GENERATED, SOURCE)
            assert canonical(a) == canonical(b)

    def test_catalog_rejects_unknown_world(self):
        try:
            build_catalog("Unknown", GENERATED, SOURCE)
        except ValueError:
            pass
        else:
            raise AssertionError("unknown world must fail closed")

    def test_adapt_permission_area_valid_and_fail_closed(self):
        valid_record = {
            "object_id": "area_obj_1",
            "permission_area_id": "hub_home",
            "source_transform": {
                "position": [100.0, 200.0, 300.0],
                "rotation": [0.0, 0.0, 1.0, 0.0],
                "scale": [20.0, 40.0, 10.0],
                "valid": True,
            },
        }
        adapted = adapt_permission_area(valid_record)
        assert adapted["status"] == "verified_source_transform"
        # HomeArea::onAdd (0x8267c50): local box +-1, so half extent = full scale.
        assert adapted["bounds"] == {
            "space": "godot_world",
            "kind": "aabb_envelope_of_oriented_box",
            "godot_min": [80.0, 290.0, -240.0],
            "godot_max": [120.0, 310.0, -160.0],
        }
        assert adapted["oriented_box"]["half_extents"] == [20.0, 10.0, 40.0]
        for bad_record in (
            {"object_id": "bad_missing", "permission_area_id": "bad_1"},
            {
                "object_id": "bad_zero_scale",
                "permission_area_id": "bad_2",
                "source_transform": {"position": [0.0, 0.0, 0.0], "scale": [10.0, 0.0, 10.0], "valid": True},
            },
            {
                "object_id": "bad_nan",
                "permission_area_id": "bad_3",
                "transform": {"position": [float("nan"), 0.0, 0.0], "scale": [10.0, 10.0, 10.0]},
            },
        ):
            denied = adapt_permission_area(bad_record)
            assert denied["status"] == "unverified"
            assert denied["bounds"] is None
        nonunit = adapt_permission_area({"object_id": "bad_axis", "source_transform": {"position": [0, 0, 0], "rotation": [0, 0, 2, 30], "scale": [1, 1, 1], "valid": True}})
        assert nonunit["status"] == "unverified" and nonunit["oriented_box"] is None

    def test_permission_area_samples_and_oriented_box_match_obj_in_area(self):
        """Protects: `adapt_permission_area` oriented boxes agree with the Torque rotation of the same record.
        Truth: the sample table below (axis-angle records with their expected bounds, recorded from the original
        obj_in_area comparison); the import now names `converters.packages.catalog`, where `_torque_rotation_matrix`
        lives, instead of a module that no longer exists, so the test runs when the corpus and generated root are set."""
        import random
        from converters.packages.catalog import _torque_rotation_matrix
        samples = {
            "02d8d31caa21e5009195": ({"position": [59.260788, 11.00263, 1069.875], "rotation": [0.0, 0.0, 1.0, 179.47362], "scale": [5.9734616, 6.3545136, 4.9459162], "valid": True}, [53.2292, 1064.9291, -17.4118], [65.2924, 1074.8209, -4.5935]),
            "8a2bc05bf35e57e9304b": ({"position": [-340.17255, -451.28339, 1038.875], "rotation": [0.0, 0.0, 1.0, 45.836609], "scale": [14.32889, 9.7792435, 8.4126577], "valid": True}, [-357.1708, 1030.4623, 434.1912], [-323.1743, 1047.2877, 468.3756]),
            "dendrite_event": ({"position": [268.64734, 505.2478, 2067.375], "rotation": [1, 0, 0, 0], "scale": [80.0, 80.0, 148.31548], "valid": True}, [188.6473, 1919.0595, -585.2478], [348.6473, 2215.6905, -425.2478]),
            "tilted": ({"position": [10.0, -20.0, 30.0], "rotation": [0.3, -0.5, 0.8124038404635961, 37.0], "scale": [3.0, 5.0, 2.0], "valid": True}, None, None),
        }
        rng = random.Random(20261017)
        for name, (source, lo, hi) in samples.items():
            area = adapt_permission_area({"object_id": name, "source_transform": source})
            assert area["status"] == "verified_source_transform"
            if lo is not None:
                assert [round(v, 4) for v in area["bounds"]["godot_min"]] == lo
                assert [round(v, 4) for v in area["bounds"]["godot_max"]] == hi
            box = area["oriented_box"]
            b, c, h = box["basis_rows"], box["center"], box["half_extents"]
            intervals = box["containment"]["godot_local_intervals"]
            r = _torque_rotation_matrix(source["rotation"][:3], source["rotation"][3])
            s = source["scale"]
            lo_env, hi_env = area["bounds"]["godot_min"], area["bounds"]["godot_max"]
            for _ in range(500):
                loc = [rng.uniform(-1.3, 1.3) * s[i] for i in range(3)]
                # Torque world point p + R*loc; objInArea (0x82684c0) inverts it.
                point_t = [source["position"][i] + sum(r[i][j] * loc[j] for j in range(3)) for i in range(3)]
                torque_inside = all(-s[i] <= loc[i] < s[i] for i in range(3))
                point_g = [point_t[0], point_t[2], -point_t[1]]
                d = [point_g[i] - c[i] for i in range(3)]
                local_g = [sum(b[k][i] * d[k] for k in range(3)) for i in range(3)]
                assert all(abs(local_g[i] - [loc[0], loc[2], -loc[1]][i]) < 1e-6 for i in range(3))
                if all(abs(abs(local_g[i]) - h[i]) > 1e-6 for i in range(3)):
                    assert all(_within(local_g[i], intervals[i]) for i in range(3)) == torque_inside, (name, loc)
                if torque_inside:
                    assert all(lo_env[i] - 1e-6 <= point_g[i] <= hi_env[i] + 1e-6 for i in range(3))
            # Half-open faces: Torque accepts -s and rejects +s on every source axis.
            for axis in range(3):
                for sign in (-1.0, 1.0):
                    loc = [0.0, 0.0, 0.0]; loc[axis] = sign * s[axis]
                    torque_inside = -s[axis] <= loc[axis] < s[axis]
                    local_g = [loc[0], loc[2], -loc[1]]
                    assert all(_within(local_g[i], intervals[i]) for i in range(3)) == torque_inside

    def test_source_asset_path_variants_and_build_all_index_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            for ref in (
                "~/data/live_assets/engine/terrain/tempNewBuilder_ter_10017.ter",
                "onverse/data/live_assets/engine/terrain/tempNewBuilder_ter_10017.ter",
                "data/live_assets/engine/terrain/tempNewBuilder_ter_10017.ter",
                "tempNewBuilder_ter_10017.ter",
            ):
                resolved = source_asset_path(SOURCE, ref)
                assert resolved is not None and resolved.is_file()
            out_dir = tmp_path / "world_catalog"
            build_all(GENERATED, out_dir / "index.json", SOURCE)
            assert (out_dir / "index.json").is_file()
            assert (out_dir / "Hub2012.json").is_file()
            assert (out_dir / "Volcano_Island.json").is_file()

if __name__ == "__main__":
    unittest.main()
