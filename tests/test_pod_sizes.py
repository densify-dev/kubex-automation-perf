import json
import unittest
from unittest.mock import patch

from scripts import pod_sizes


class PodSizesTest(unittest.TestCase):
    def test_pagination_keeps_selector(self):
        pages = [
            {"items": [1], "metadata": {"continue": "next/token"}},
            {"items": [2], "metadata": {}},
        ]
        with patch.object(pod_sizes, "kubectl", side_effect=list(map(json.dumps, pages))) as client:
            self.assertEqual(list(pod_sizes.pods(pod_sizes.SELECTOR)), [1, 2])
        self.assertIn("continue=next%2Ftoken", client.call_args.args[-1])
        self.assertIn("labelSelector=", client.call_args.args[-1])

    def test_sizes_and_padding(self):
        pod = {"metadata": {
            "name": "demo", "namespace": "perf",
            "labels": {"app.kubernetes.io/name": "kwok-perf"},
            "annotations": {pod_sizes.ANNOTATION: "x" * 8192, "example": "é"},
            "managedFields": [{"manager": "test"}],
        }}
        with patch.object(pod_sizes, "pods", return_value=[pod]):
            result = pod_sizes.measure(8192)
            with self.assertRaisesRegex(RuntimeError, "Unexpected padding"):
                pod_sizes.measure(0)
        full = result["synthetic"]["with_managed_fields"]
        self.assertEqual(full["p95_bytes"], len(pod_sizes.compact(pod).encode("utf-8")))
        self.assertGreater(full["total_bytes"], result["synthetic"]["without_managed_fields"]["total_bytes"])
