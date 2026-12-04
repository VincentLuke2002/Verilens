import tempfile
import json
import unittest
from pathlib import Path

from prepare_dataset import target, validate
from promote_bundle import checked_artifact
from train_models import group_split, group_three_way_split
from calibrate_trust import FEATURES, read_rows


class DatasetPreparationTests(unittest.TestCase):
    def test_null_or_blank_group_is_rejected(self) -> None:
        for group in [None, "", "  ", 12]:
            with self.subTest(group=group), self.assertRaises(ValueError):
                validate({"group_id": group, "text": "A factual statement.", "label": "factual"}, "claim", 1)

    def test_trust_rows_require_unique_nonempty_document_groups(self) -> None:
        row = dict.fromkeys(FEATURES, 0.5) | {"group_id": "report-1", "target_score": 50}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "trust.jsonl")
            for rows in [[row, row], [{**row, "group_id": " "}], [{**row, "group_id": None}]]:
                path.write_text("\n".join(json.dumps(item) for item in rows), encoding="utf-8")
                with self.assertRaises(ValueError):
                    read_rows(path)

    def test_claim_normalization_preserves_multilingual_content(self) -> None:
        row = validate({
            "group_id": " post-1 ", "text": "  TUMAAS   ang presyo by 5%. ",
            "label": "factual", "language": "Taglish",
        }, "claim", 1)
        self.assertEqual(row["group_id"], "post-1")
        self.assertEqual(row["text"], "tumaas ang presyo by 5%.")
        self.assertEqual(row["language"], "taglish")
        self.assertEqual(target(row, "claim"), "factual")


class SplitSafetyTests(unittest.TestCase):
    @staticmethod
    def rows(count: int = 200) -> list[dict]:
        return [{"_line": index + 1, "group_id": f"document-{index}"} for index in range(count)]

    def test_group_split_never_leaks_groups(self) -> None:
        train, validation = group_split(self.rows(), 20)
        self.assertFalse({row["group_id"] for row in train} & {row["group_id"] for row in validation})

    def test_three_way_split_is_disjoint(self) -> None:
        train, calibration, validation = group_three_way_split(self.rows(), 20, 15)
        partitions = [set(row["group_id"] for row in rows) for rows in (train, calibration, validation)]
        self.assertFalse(partitions[0] & partitions[1])
        self.assertFalse(partitions[0] & partitions[2])
        self.assertFalse(partitions[1] & partitions[2])


class PromotionGateTests(unittest.TestCase):
    def test_failed_artifact_cannot_be_promoted(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "claim_model.json")
            path.write_text(
                '{"schema_version":1,"model_type":"hashed_softmax","version":"bad","deployment_gate":{"passed":false}}',
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "deployment gate"):
                checked_artifact(path, "hashed_softmax")


if __name__ == "__main__":
    unittest.main()
