"""Two asset references with identical DTS bytes count as one SLI-008 asset (UNB-204).

Protects: `_sli008_asset_meta` accepts a world whose records reference two asset ids with the same asset hash when
`renderable_asset_count` equals the number of distinct hashes, and still rejects a count that is wrong.
Truth: Ancient_Cultures (ovNow corpus): 86 asset ids, 85 distinct hashes, SLI-008 renderable_asset_count 85; the pair is
tree_blossom_cherry.dts and tree_blossom_cherry_owned.dts (counted by hand from world_object_records.json).
"""
import unittest

from converters.packages.sli009_streaming import _sli008_asset_meta


def record(object_id, asset_id, digest):
    return {"object_id": object_id, "asset_id": asset_id, "renderable": {"asset_hash": digest, "mesh": {"obj": f"{digest}/mesh.obj"}}}


RECORDS = [record("1", "~/a/tree_blossom_cherry.dts", "a" * 64), record("2", "~/a/tree_blossom_cherry_owned.dts", "a" * 64),
           record("3", "~/a/rock.dts", "b" * 64)]


class SharedHashTests(unittest.TestCase):
    def test_distinct_hash_count_is_accepted(self):
        meta = _sli008_asset_meta("W", RECORDS, {"renderable_asset_count": 2})
        self.assertEqual(len(meta), 3)

    def test_wrong_count_is_rejected(self):
        with self.assertRaises(ValueError):
            _sli008_asset_meta("W", RECORDS, {"renderable_asset_count": 3})


if __name__ == "__main__":
    unittest.main()
