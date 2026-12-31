"""Tests of the production validator and publication path, on synthetic data."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from resolve_customers import publish, validate_clusters

EMPTY = {"mobile": set(), "internet": set(), "cable": set(), "streaming": set()}
INVENTORY = {**EMPTY, "cable": {"C1"}, "mobile": {"M1", "M2"}}


def document(*groups):
    clusters = [
        {
            "cluster_id": number,
            "records": [{"source": s, "record_id": i} for s, i in group],
        }
        for number, group in enumerate(groups, 1)
    ]
    return {"clusters": clusters}


CROSS_SOURCE = document([("cable", "C1"), ("mobile", "M1")], [("mobile", "M2")])


def changed(edit):
    result = copy.deepcopy(CROSS_SOURCE)
    edit(result)
    return result


INVALID = {
    "missing record": document([("cable", "C1"), ("mobile", "M1")]),
    "duplicate record": document(
        [("cable", "C1"), ("mobile", "M1")], [("mobile", "M1")], [("mobile", "M2")]
    ),
    "unknown record": changed(lambda d: d["clusters"][1]["records"][0].update(record_id="M9")),
    "unknown source": changed(lambda d: d["clusters"][1]["records"][0].update(source="fax")),
    "extra top-level key": changed(lambda d: d.update(extra=1)),
    "extra cluster key": changed(lambda d: d["clusters"][0].update(extra=1)),
    "extra record key": changed(lambda d: d["clusters"][0]["records"][0].update(extra=1)),
    "clusters not a list": {"clusters": {}},
    "empty cluster": changed(lambda d: d["clusters"][0].update(records=[])),
    "record ID not a string": changed(
        lambda d: d["clusters"][1]["records"][0].update(record_id=2)
    ),
    "boolean cluster ID": changed(lambda d: d["clusters"][0].update(cluster_id=True)),
    "cluster ID gap": changed(lambda d: d["clusters"][1].update(cluster_id=3)),
    "unsorted records": changed(lambda d: d["clusters"][0]["records"].reverse()),
    "unsorted clusters": document([("mobile", "M2")], [("cable", "C1"), ("mobile", "M1")]),
}


class ValidatorTest(unittest.TestCase):
    def test_valid(self):
        singletons = document([("cable", "C1")], [("mobile", "M1")], [("mobile", "M2")])
        same_source = document([("cable", "C1")], [("mobile", "M1"), ("mobile", "M2")])
        for valid in (CROSS_SOURCE, singletons, same_source):
            self.assertIsNone(validate_clusters(valid, INVENTORY))
        self.assertIsNone(validate_clusters(document(), EMPTY))

    def test_invalid(self):
        for name, invalid in INVALID.items():
            with self.subTest(name), self.assertRaises(ValueError) as caught:
                validate_clusters(invalid, INVENTORY)
            self.assertTrue(str(caught.exception).strip())


class PublicationTest(unittest.TestCase):
    def test_success_replaces_output(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "clusters.json"
            output.write_text("previous")
            publish(CROSS_SOURCE, INVENTORY, output)
            self.assertEqual(json.loads(output.read_text()), CROSS_SOURCE)
            self.assertEqual(list(output.parent.iterdir()), [output])

    def test_rejection_preserves_output(self):
        for name, invalid in INVALID.items():
            for existing in (True, False):
                with self.subTest(name, existing=existing):
                    with tempfile.TemporaryDirectory() as directory:
                        output = Path(directory) / "clusters.json"
                        if existing:
                            output.write_bytes(b"previous")
                        with self.assertRaises(ValueError):
                            publish(invalid, INVENTORY, output)
                        files = {p.name: p.read_bytes() for p in Path(directory).iterdir()}
                        self.assertEqual(
                            files, {"clusters.json": b"previous"} if existing else {}
                        )


if __name__ == "__main__":
    unittest.main()
