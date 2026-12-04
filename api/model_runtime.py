"""Optional calibrated-model runtime with an explainable heuristic fallback."""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Any

from ml_features import (
    dot_sparse,
    evidence_pair_features,
    hashed_text_features,
    infer_language_variant,
    sigmoid,
    softmax,
)


SCHEMA_VERSION = 1
CLAIM_LABELS = {"factual", "opinion", "prediction", "interpretation", "non_claim"}


@dataclass(frozen=True)
class ClaimPrediction:
    label: str
    confidence: float
    probabilities: dict[str, float]
    model_version: str


@dataclass(frozen=True)
class EvidencePrediction:
    relevance: float
    model_version: str


def _weights(raw: Any) -> dict[int, float]:
    if not isinstance(raw, dict):
        raise ValueError("Model weights must be an object.")
    return {int(index): float(value) for index, value in raw.items()}


class ModelBundle:
    def __init__(self, directory: str | Path | None = None) -> None:
        configured = directory or os.getenv("MODEL_BUNDLE_DIR", "/models/current")
        self.directory = Path(configured)
        self.errors: list[str] = []
        self.claim_model = self._load("claim_model.json", "hashed_softmax")
        self.evidence_model = self._load("evidence_model.json", "hashed_logistic")

    def _load(self, filename: str, expected_type: str) -> dict[str, Any] | None:
        path = self.directory / filename
        if not path.is_file():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            if payload.get("schema_version") != SCHEMA_VERSION or payload.get("model_type") != expected_type:
                raise ValueError("unsupported schema or model type")
            if (payload.get("deployment_gate") or {}).get("passed") is not True:
                raise ValueError("validation deployment gate did not pass")
            dimension = payload.get("dimension")
            if type(dimension) is not int or not 1 <= dimension <= 1_000_000:
                raise ValueError("dimension must be an integer between 1 and 1000000")
            if not isinstance(payload.get("version"), str) or not payload["version"].strip():
                raise ValueError("version is required")
            if expected_type == "hashed_softmax":
                labels = payload.get("labels")
                if not isinstance(labels, list) or len(labels) != len(CLAIM_LABELS) or set(labels) != CLAIM_LABELS:
                    raise ValueError("claim model labels do not match the runtime contract")
                vectors = [payload["weights"][label] for label in labels]
                scalars = [payload["bias"][label] for label in labels]
                policy = payload.get("selection_policy", {})
                thresholds = [policy.get("minimum_confidence", 0.55), policy.get("minimum_factual_probability", 0.55)]
            else:
                vectors = [payload["weights"]]
                calibration = payload.get("calibration", {})
                scalars = [payload["bias"], calibration.get("slope", 1.0), calibration.get("intercept", 0.0)]
                thresholds = [payload.get("decision_threshold", 0.5)]
            if not all(math.isfinite(float(value)) and 0 <= float(value) <= 1 for value in thresholds):
                raise ValueError("decision thresholds must be finite probabilities")
            for vector in vectors:
                for index, value in _weights(vector).items():
                    if not 0 <= index < dimension or not math.isfinite(value):
                        raise ValueError("weights must be finite and indices within dimension")
            if not all(math.isfinite(float(value)) for value in scalars):
                raise ValueError("bias and calibration must be finite")
            return payload
        except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
            self.errors.append(f"{filename}: {exc}")
            return None

    def classify_claim(self, text: str, detected_language: str | None = None) -> ClaimPrediction | None:
        model = self.claim_model
        if not model:
            return None
        labels = [str(label) for label in model.get("labels", [])]
        if set(labels) != CLAIM_LABELS:
            raise ValueError("Claim model labels do not match the runtime contract.")
        dimension = int(model.get("dimension", 4096))
        language = infer_language_variant(text, detected_language)
        features = hashed_text_features(text, language, dimension)
        logits = [
            dot_sparse(_weights((model.get("weights") or {}).get(label, {})), features)
            + float((model.get("bias") or {}).get(label, 0.0))
            for label in labels
        ]
        probabilities = dict(zip(labels, softmax(logits)))
        label = max(probabilities, key=probabilities.get)
        return ClaimPrediction(
            label=label,
            confidence=round(probabilities[label], 6),
            probabilities={key: round(value, 6) for key, value in probabilities.items()},
            model_version=str(model.get("version") or "unknown"),
        )

    def evidence_relevance(
        self,
        claim: str,
        title: str,
        snippet: str,
        provider: str,
        source_type: str,
        directness: str,
        detected_language: str | None = None,
    ) -> EvidencePrediction | None:
        model = self.evidence_model
        if not model:
            return None
        dimension = int(model.get("dimension", 4096))
        language = infer_language_variant(claim, detected_language)
        features = evidence_pair_features(
            claim, title, snippet, provider, source_type, directness, language, dimension,
        )
        logit = dot_sparse(_weights(model.get("weights", {})), features) + float(model.get("bias", 0.0))
        calibration = model.get("calibration") or {}
        probability = sigmoid(float(calibration.get("slope", 1.0)) * logit + float(calibration.get("intercept", 0.0)))
        return EvidencePrediction(round(probability, 6), str(model.get("version") or "unknown"))

    def status(self) -> dict[str, Any]:
        return {
            "bundle_directory": str(self.directory),
            "claim_model": self._metadata(self.claim_model),
            "evidence_model": self._metadata(self.evidence_model),
            "errors": list(self.errors),
        }

    @staticmethod
    def _metadata(model: dict[str, Any] | None) -> dict[str, Any]:
        if not model:
            return {"loaded": False}
        return {
            "loaded": True,
            "version": str(model.get("version") or "unknown"),
            "trained_at": model.get("trained_at"),
            "dataset_fingerprint": model.get("dataset_fingerprint"),
            "languages": model.get("languages", []),
        }


_bundle: ModelBundle | None = None
_bundle_key: tuple[str, tuple[tuple[str, int, int], ...]] | None = None
_lock = Lock()


def _bundle_signature(directory: str) -> tuple[str, tuple[tuple[str, int, int], ...]]:
    """Return a cheap change signature so atomically promoted models hot-reload."""
    root = Path(directory)
    entries: list[tuple[str, int, int]] = []
    for filename in ("claim_model.json", "evidence_model.json"):
        path = root / filename
        try:
            stat = path.stat()
            entries.append((filename, stat.st_mtime_ns, stat.st_size))
        except OSError:
            entries.append((filename, 0, 0))
    return directory, tuple(entries)


def get_model_bundle() -> ModelBundle:
    global _bundle, _bundle_key
    directory = os.getenv("MODEL_BUNDLE_DIR", "/models/current")
    key = _bundle_signature(directory)
    with _lock:
        if _bundle is None or _bundle_key != key:
            _bundle = ModelBundle(directory)
            _bundle_key = key
    return _bundle


def reset_model_bundle_for_tests() -> None:
    global _bundle, _bundle_key
    with _lock:
        _bundle = None
        _bundle_key = None
