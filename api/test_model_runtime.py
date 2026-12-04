import json
import os
import tempfile
import unittest
from pathlib import Path

from ml_features import hashed_text_features, infer_language_variant
from model_runtime import get_model_bundle, reset_model_bundle_for_tests


class FeatureContractTests(unittest.TestCase):
    def test_language_router_handles_english_filipino_and_taglish(self) -> None:
        self.assertEqual(infer_language_variant("The report is official and contains statistics."), "en")
        self.assertEqual(infer_language_variant("Ang ulat ay may opisyal na datos."), "tl")
        self.assertEqual(infer_language_variant("The report is official and ang data ay kumpleto."), "tl-en")

    def test_feature_hashing_is_stable(self) -> None:
        first = hashed_text_features("Tumaas ang presyo by 5%.", "taglish", 256)
        second = hashed_text_features("Tumaas ang presyo by 5%.", "taglish", 256)
        self.assertEqual(first, second)
        self.assertTrue(first)


class ModelRuntimeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.previous = os.environ.get("MODEL_BUNDLE_DIR")
        self.temp = tempfile.TemporaryDirectory()
        os.environ["MODEL_BUNDLE_DIR"] = self.temp.name
        reset_model_bundle_for_tests()

    def tearDown(self) -> None:
        if self.previous is None:
            os.environ.pop("MODEL_BUNDLE_DIR", None)
        else:
            os.environ["MODEL_BUNDLE_DIR"] = self.previous
        reset_model_bundle_for_tests()
        self.temp.cleanup()

    def write(self, name: str, payload: dict) -> None:
        Path(self.temp.name, name).write_text(json.dumps(payload), encoding="utf-8")

    def test_missing_models_use_safe_fallback(self) -> None:
        bundle = get_model_bundle()
        self.assertIsNone(bundle.classify_claim("A factual claim."))
        self.assertFalse(bundle.status()["claim_model"]["loaded"])

    def test_failed_deployment_gate_is_rejected(self) -> None:
        self.write("claim_model.json", {
            "schema_version": 1, "model_type": "hashed_softmax",
            "deployment_gate": {"passed": False},
        })
        status = get_model_bundle().status()
        self.assertFalse(status["claim_model"]["loaded"])
        self.assertIn("deployment gate", status["errors"][0])

    def test_valid_models_predict_and_report_provenance(self) -> None:
        labels = ["factual", "opinion", "prediction", "interpretation", "non_claim"]
        self.write("claim_model.json", {
            "schema_version": 1, "model_type": "hashed_softmax", "version": "test-1",
            "labels": labels, "dimension": 128, "weights": {label: {} for label in labels},
            "bias": {"factual": 5, "opinion": 0, "prediction": 0, "interpretation": 0, "non_claim": 0},
            "deployment_gate": {"passed": True}, "languages": ["en", "tl", "taglish"],
        })
        self.write("evidence_model.json", {
            "schema_version": 1, "model_type": "hashed_logistic", "version": "test-1",
            "dimension": 128, "weights": {}, "bias": 2,
            "calibration": {"slope": 1, "intercept": 0},
            "deployment_gate": {"passed": True},
        })
        bundle = get_model_bundle()
        prediction = bundle.classify_claim("Inflation reached 3.2 percent.")
        self.assertEqual(prediction.label, "factual")
        self.assertGreater(prediction.confidence, 0.9)
        relevance = bundle.evidence_relevance(
            "Inflation reached 3.2 percent.", "Official inflation table", "3.2 percent",
            "Official statistics", "Official dataset", "Research lead",
        )
        self.assertGreater(relevance.relevance, 0.8)
        self.assertEqual(bundle.status()["claim_model"]["version"], "test-1")

    def test_bundle_hot_reloads_after_atomic_promotion(self) -> None:
        self.assertIsNone(get_model_bundle().classify_claim("A claim."))
        labels = ["factual", "opinion", "prediction", "interpretation", "non_claim"]
        self.write("claim_model.json", {
            "schema_version": 1, "model_type": "hashed_softmax", "version": "new",
            "labels": labels, "dimension": 64, "weights": {label: {} for label in labels},
            "bias": {label: (4 if label == "opinion" else 0) for label in labels},
            "deployment_gate": {"passed": True},
        })
        self.assertEqual(get_model_bundle().classify_claim("This is best.").label, "opinion")

    def test_malformed_passing_models_fall_back_without_crashing(self) -> None:
        base = {
            "schema_version": 1, "model_type": "hashed_logistic", "version": "bad",
            "dimension": 128, "weights": {}, "bias": 0,
            "deployment_gate": {"passed": True},
        }
        cases = [[], {**base, "dimension": 0}, {**base, "weights": {"128": 1}},
                 {**base, "weights": {"1": float("nan")}}, {**base, "bias": float("inf")},
                 {**base, "calibration": []}, {**base, "weights": None},
                 {**base, "decision_threshold": float("nan")}, {**base, "decision_threshold": 2}]
        for payload in cases:
            with self.subTest(payload=payload):
                self.write("evidence_model.json", payload)
                reset_model_bundle_for_tests()
                bundle = get_model_bundle()
                self.assertFalse(bundle.status()["evidence_model"]["loaded"])
                self.assertTrue(bundle.status()["errors"])
                self.assertIsNone(bundle.evidence_relevance("claim", "title", "snippet", "provider", "Context", "Research lead"))

    def test_duplicate_claim_labels_are_rejected_at_load(self) -> None:
        labels = ["factual", "opinion", "prediction", "interpretation", "non_claim", "factual"]
        self.write("claim_model.json", {
            "schema_version": 1, "model_type": "hashed_softmax", "version": "bad",
            "dimension": 128, "labels": labels,
            "weights": {label: {} for label in labels}, "bias": {label: 0 for label in labels},
            "deployment_gate": {"passed": True},
        })
        self.assertFalse(get_model_bundle().status()["claim_model"]["loaded"])


if __name__ == "__main__":
    unittest.main()
