"""Offline workers preserve chunk bytes and publication order."""
from concurrent.futures import ThreadPoolExecutor
import copy
import time
import unittest
from unittest.mock import patch

from converters.packages import sli009_streaming as streaming


class ParallelChunksTest(unittest.TestCase):
    def setUp(self):
        self.groups = {str(i): [{"object_id": str(i), "asset_id": "mesh", "value": i}]
                       for i in range(8)}
        self.args = ("fixture", "1" * 64, self.groups,
                     {"mesh": {"source_sha256": "2" * 64}})

    def test_process_workers_produce_identical_bytes(self):
        before = copy.deepcopy(self.groups)
        expected = streaming.encode_chunks(*self.args, workers=1)
        self.assertEqual(expected, streaming.encode_chunks(*self.args, workers=2))
        self.assertEqual(before, self.groups)
        for _, binary, transport, manifest in expected:
            self.assertEqual(binary, streaming.decode_transport(transport))
            self.assertEqual(streaming.sha(transport), manifest["transport_sha256"])

    def test_completion_order_does_not_select_output_order(self):
        expected = streaming.encode_chunks(*self.args)
        encoder = streaming._encode_chunk_job
        completed = []

        def delayed(job):
            time.sleep((8 - int(job[1])) * 0.01)
            result = encoder(job)
            completed.append(job[1])
            return result

        with patch.object(streaming, "ProcessPoolExecutor", ThreadPoolExecutor), \
                patch.object(streaming, "_encode_chunk_job", delayed):
            actual = streaming.encode_chunks(*self.args, workers=8)
        self.assertEqual(expected, actual)
        self.assertNotEqual(sorted(completed), completed)
        self.assertEqual(sorted(self.groups), [item[0] for item in actual])

    def test_invalid_worker_counts_are_rejected(self):
        for workers in (0, -1, True, 65, 1.5):
            with self.subTest(workers=workers), self.assertRaises(ValueError):
                streaming.encode_chunks(*self.args, workers=workers)

    def test_worker_failure_returns_no_batch(self):
        invalid = {"0": [{"object_id": "a"}],
                   "1": [{"object_id": "b", "invalid": float("nan")}]}
        with self.assertRaises(ValueError):
            streaming.encode_chunks("fixture", "1" * 64, invalid, {}, workers=2)


if __name__ == "__main__":
    unittest.main()
