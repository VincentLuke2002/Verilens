"""Train calibrated claim and evidence models using local JSONL annotations.

No network calls are made. Splits are group-based so sentences from one document
cannot leak into both training and validation sets.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "api"))

from ml_features import (  # noqa: E402
    dot_sparse,
    evidence_pair_features,
    hashed_text_features,
    infer_language_variant,
    sigmoid,
    softmax,
)


CLAIM_LABELS = ["factual", "opinion", "prediction", "interpretation", "non_claim"]


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_number}: invalid JSON: {exc}") from exc
            if not isinstance(row, dict):
                raise ValueError(f"{path}:{line_number}: each line must be an object")
            row["_line"] = line_number
            rows.append(row)
    return rows


def dataset_fingerprint(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def group_split(rows: list[dict[str, Any]], validation_percent: int) -> tuple[list, list]:
    train, validation = [], []
    for row in rows:
        group = str(row.get("group_id") or row.get("document_id") or "")
        if not group:
            raise ValueError(f"line {row['_line']}: group_id is required to prevent document leakage")
        bucket = int.from_bytes(hashlib.sha256(group.encode()).digest()[:4], "big") % 100
        (validation if bucket < validation_percent else train).append(row)
    if not train or not validation:
        raise ValueError("Group split produced an empty partition; add more document groups or change --validation-percent")
    return train, validation


def group_three_way_split(
    rows: list[dict[str, Any]], validation_percent: int, calibration_percent: int,
) -> tuple[list, list, list]:
    if validation_percent + calibration_percent >= 70:
        raise ValueError("validation and calibration partitions leave too little training data")
    train, calibration, validation = [], [], []
    for row in rows:
        group = str(row.get("group_id") or row.get("document_id") or "")
        if not group:
            raise ValueError(f"line {row['_line']}: group_id is required to prevent document leakage")
        bucket = int.from_bytes(hashlib.sha256(group.encode()).digest()[:4], "big") % 100
        if bucket < validation_percent:
            validation.append(row)
        elif bucket < validation_percent + calibration_percent:
            calibration.append(row)
        else:
            train.append(row)
    if not train or not calibration or not validation:
        raise ValueError("Three-way group split produced an empty partition; add more document groups or adjust split percentages")
    return train, calibration, validation


def sparse_update(weights: dict[int, float], features: dict[int, float], gradient: float, rate: float, l2: float) -> None:
    for index, value in features.items():
        current = weights.get(index, 0.0)
        updated = current * (1.0 - rate * l2) - rate * gradient * value
        if abs(updated) > 1e-10:
            weights[index] = updated
        elif index in weights:
            del weights[index]


def classification_metrics(expected: list[str], predicted: list[str], labels: list[str]) -> dict[str, Any]:
    by_label = {}
    for label in labels:
        tp = sum(e == label and p == label for e, p in zip(expected, predicted))
        fp = sum(e != label and p == label for e, p in zip(expected, predicted))
        fn = sum(e == label and p != label for e, p in zip(expected, predicted))
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        by_label[label] = {"precision": round(precision, 4), "recall": round(recall, 4), "f1": round(f1, 4), "support": sum(e == label for e in expected)}
    return {
        "accuracy": round(sum(e == p for e, p in zip(expected, predicted)) / max(1, len(expected)), 4),
        "macro_f1": round(sum(item["f1"] for item in by_label.values()) / len(labels), 4),
        "by_label": by_label,
    }


def expected_calibration_error(probabilities: list[float], correct: list[bool], bins: int = 10) -> float:
    total = max(1, len(probabilities))
    error = 0.0
    for index in range(bins):
        low, high = index / bins, (index + 1) / bins
        members = [
            i for i, value in enumerate(probabilities)
            if (low <= value <= high if index == bins - 1 else low <= value < high)
        ]
        if not members:
            continue
        confidence = sum(probabilities[i] for i in members) / len(members)
        accuracy = sum(correct[i] for i in members) / len(members)
        error += len(members) / total * abs(confidence - accuracy)
    return round(error, 4)


def train_claim(rows: list[dict[str, Any]], args: argparse.Namespace) -> tuple[dict, dict]:
    required = {"text", "label", "group_id"}
    for row in rows:
        missing = required - row.keys()
        if missing or row.get("label") not in CLAIM_LABELS:
            raise ValueError(f"line {row['_line']}: invalid claim row; missing={sorted(missing)} label={row.get('label')!r}")
    counts = Counter(row["label"] for row in rows)
    if min(counts.get(label, 0) for label in CLAIM_LABELS) < args.minimum_per_label:
        raise ValueError(f"claim data needs at least {args.minimum_per_label} examples per label; found {dict(counts)}")
    train, validation = group_split(rows, args.validation_percent)
    weights = {label: {} for label in CLAIM_LABELS}
    bias = {label: 0.0 for label in CLAIM_LABELS}
    randomizer = random.Random(args.seed)
    for epoch in range(args.epochs):
        randomizer.shuffle(train)
        rate = args.learning_rate / math.sqrt(epoch + 1)
        for row in train:
            language = infer_language_variant(row["text"], row.get("language"))
            features = hashed_text_features(row["text"], language, args.dimension)
            probabilities = softmax(dot_sparse(weights[label], features) + bias[label] for label in CLAIM_LABELS)
            for label, probability in zip(CLAIM_LABELS, probabilities):
                gradient = probability - (1.0 if row["label"] == label else 0.0)
                sparse_update(weights[label], features, gradient, rate, args.l2)
                bias[label] -= rate * gradient
    expected, predicted, confidence, correct = [], [], [], []
    language_pairs: dict[str, tuple[list[str], list[str]]] = defaultdict(lambda: ([], []))
    for row in validation:
        language = infer_language_variant(row["text"], row.get("language"))
        features = hashed_text_features(row["text"], language, args.dimension)
        probabilities = softmax(dot_sparse(weights[label], features) + bias[label] for label in CLAIM_LABELS)
        best = max(range(len(CLAIM_LABELS)), key=probabilities.__getitem__)
        prediction = CLAIM_LABELS[best]
        expected.append(row["label"]); predicted.append(prediction)
        confidence.append(probabilities[best]); correct.append(prediction == row["label"])
        language_pairs[language][0].append(row["label"]); language_pairs[language][1].append(prediction)
    metrics = classification_metrics(expected, predicted, CLAIM_LABELS)
    metrics["ece"] = expected_calibration_error(confidence, correct)
    metrics["by_language"] = {lang: classification_metrics(values[0], values[1], CLAIM_LABELS) for lang, values in language_pairs.items()}
    artifact = {
        "schema_version": 1, "model_type": "hashed_softmax", "version": args.version,
        "trained_at": datetime.now(timezone.utc).isoformat(), "dataset_fingerprint": dataset_fingerprint(args.input),
        "languages": sorted({infer_language_variant(row["text"], row.get("language")) for row in rows}),
        "labels": CLAIM_LABELS, "dimension": args.dimension,
        "weights": {label: {str(index): round(value, 9) for index, value in values.items()} for label, values in weights.items()},
        "bias": {label: round(value, 9) for label, value in bias.items()},
        "selection_policy": {"minimum_factual_probability": args.factual_threshold, "minimum_confidence": args.confidence_threshold},
        "training": {"epochs": args.epochs, "seed": args.seed, "validation_percent": args.validation_percent, "counts": dict(counts)},
        "validation_metrics": metrics,
        "deployment_gate": {
            "minimum_macro_f1": args.minimum_macro_f1,
            "maximum_ece": args.maximum_ece,
            "passed": metrics["macro_f1"] >= args.minimum_macro_f1 and metrics["ece"] <= args.maximum_ece,
        },
    }
    return artifact, metrics


def fit_platt(logits: list[float], labels: list[int], epochs: int = 400) -> tuple[float, float]:
    slope, intercept = 1.0, 0.0
    for epoch in range(epochs):
        rate = 0.05 / math.sqrt(epoch + 1)
        grad_slope = grad_intercept = 0.0
        for logit, label in zip(logits, labels):
            error = sigmoid(slope * logit + intercept) - label
            grad_slope += error * logit
            grad_intercept += error
        count = max(1, len(labels))
        slope -= rate * grad_slope / count
        intercept -= rate * grad_intercept / count
    return slope, intercept


def binary_metrics(labels: list[int], probabilities: list[float], threshold: float) -> dict[str, Any]:
    predicted = [value >= threshold for value in probabilities]
    tp = sum(label == 1 and pred for label, pred in zip(labels, predicted))
    fp = sum(label == 0 and pred for label, pred in zip(labels, predicted))
    fn = sum(label == 1 and not pred for label, pred in zip(labels, predicted))
    tn = sum(label == 0 and not pred for label, pred in zip(labels, predicted))
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"threshold": round(threshold, 4), "precision": round(precision, 4), "recall": round(recall, 4), "f1": round(f1, 4), "tp": tp, "fp": fp, "tn": tn, "fn": fn}


def train_evidence(rows: list[dict[str, Any]], args: argparse.Namespace) -> tuple[dict, dict]:
    required = {"claim", "title", "snippet", "provider", "source_type", "directness", "relevant", "group_id"}
    for row in rows:
        missing = required - row.keys()
        if missing or row.get("relevant") not in (True, False, 0, 1):
            raise ValueError(f"line {row['_line']}: invalid evidence row; missing={sorted(missing)}")
    counts = Counter(int(bool(row["relevant"])) for row in rows)
    if min(counts.get(label, 0) for label in (0, 1)) < args.minimum_per_label:
        raise ValueError(f"evidence data needs at least {args.minimum_per_label} positive and negative rows; found {dict(counts)}")
    train, calibration_rows, validation = group_three_way_split(
        rows, args.validation_percent, args.calibration_percent,
    )
    for name, partition in (("calibration", calibration_rows), ("validation", validation)):
        if {int(bool(row["relevant"])) for row in partition} != {0, 1}:
            raise ValueError(f"{name} partition must contain both relevant and irrelevant examples; add more groups")
    weights: dict[int, float] = {}; bias = 0.0
    randomizer = random.Random(args.seed)
    for epoch in range(args.epochs):
        randomizer.shuffle(train); rate = args.learning_rate / math.sqrt(epoch + 1)
        for row in train:
            language = infer_language_variant(row["claim"], row.get("language"))
            features = evidence_pair_features(row["claim"], row["title"], row["snippet"], row["provider"], row["source_type"], row["directness"], language, args.dimension)
            error = sigmoid(dot_sparse(weights, features) + bias) - int(bool(row["relevant"]))
            sparse_update(weights, features, error, rate, args.l2); bias -= rate * error
    calibration_logits, calibration_labels = [], []
    for row in calibration_rows:
        language = infer_language_variant(row["claim"], row.get("language"))
        features = evidence_pair_features(row["claim"], row["title"], row["snippet"], row["provider"], row["source_type"], row["directness"], language, args.dimension)
        calibration_logits.append(dot_sparse(weights, features) + bias)
        calibration_labels.append(int(bool(row["relevant"])))
    slope, intercept = fit_platt(calibration_logits, calibration_labels)
    calibration_probabilities = [sigmoid(slope * value + intercept) for value in calibration_logits]
    candidates = [index / 100 for index in range(20, 91, 2)]
    threshold = max(candidates, key=lambda value: binary_metrics(calibration_labels, calibration_probabilities, value)["f1"])

    logits, labels, languages = [], [], []
    for row in validation:
        language = infer_language_variant(row["claim"], row.get("language")); languages.append(language)
        features = evidence_pair_features(row["claim"], row["title"], row["snippet"], row["provider"], row["source_type"], row["directness"], language, args.dimension)
        logits.append(dot_sparse(weights, features) + bias); labels.append(int(bool(row["relevant"])))
    probabilities = [sigmoid(slope * value + intercept) for value in logits]
    metrics = binary_metrics(labels, probabilities, threshold)
    metrics["brier"] = round(sum((probability - label) ** 2 for probability, label in zip(probabilities, labels)) / len(labels), 4)
    metrics["by_language"] = {}
    for language in sorted(set(languages)):
        indexes = [i for i, value in enumerate(languages) if value == language]
        metrics["by_language"][language] = binary_metrics([labels[i] for i in indexes], [probabilities[i] for i in indexes], threshold)
    artifact = {
        "schema_version": 1, "model_type": "hashed_logistic", "version": args.version,
        "trained_at": datetime.now(timezone.utc).isoformat(), "dataset_fingerprint": dataset_fingerprint(args.input),
        "languages": sorted(set(languages)), "dimension": args.dimension,
        "weights": {str(index): round(value, 9) for index, value in weights.items()}, "bias": round(bias, 9),
        "calibration": {"method": "platt", "slope": round(slope, 9), "intercept": round(intercept, 9)},
        "decision_threshold": threshold,
        "training": {
            "epochs": args.epochs, "seed": args.seed,
            "calibration_percent": args.calibration_percent,
            "validation_percent": args.validation_percent,
            "counts": dict(counts),
        },
        "validation_metrics": metrics,
        "deployment_gate": {
            "minimum_f1": args.minimum_binary_f1,
            "maximum_brier": args.maximum_brier,
            "passed": metrics["f1"] >= args.minimum_binary_f1 and metrics["brier"] <= args.maximum_brier,
        },
    }
    return artifact, metrics


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("kind", choices=("claim", "evidence"))
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--metrics", type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--dimension", type=int, default=4096)
    parser.add_argument("--epochs", type=int, default=18)
    parser.add_argument("--learning-rate", type=float, default=0.12)
    parser.add_argument("--l2", type=float, default=0.0005)
    parser.add_argument("--seed", type=int, default=1701)
    parser.add_argument("--validation-percent", type=int, default=20)
    parser.add_argument("--calibration-percent", type=int, default=15)
    parser.add_argument("--minimum-per-label", type=int, default=20)
    parser.add_argument("--factual-threshold", type=float, default=0.55)
    parser.add_argument("--confidence-threshold", type=float, default=0.55)
    parser.add_argument("--minimum-macro-f1", type=float, default=0.65)
    parser.add_argument("--maximum-ece", type=float, default=0.15)
    parser.add_argument("--minimum-binary-f1", type=float, default=0.65)
    parser.add_argument("--maximum-brier", type=float, default=0.25)
    args = parser.parse_args()
    rows = read_jsonl(args.input)
    artifact, metrics = train_claim(rows, args) if args.kind == "claim" else train_evidence(rows, args)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(artifact, indent=2, ensure_ascii=False), encoding="utf-8")
    metrics_path = args.metrics or args.output.with_suffix(".metrics.json")
    metrics_path.write_text(json.dumps(metrics, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"artifact": str(args.output), "metrics": str(metrics_path), "validation": metrics}, indent=2))


if __name__ == "__main__":
    main()
