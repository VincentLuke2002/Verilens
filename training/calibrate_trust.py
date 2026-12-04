"""Fit a transparent linear calibration for the 1–100 evidence estimate.

Targets must be reviewer-assigned evidence adequacy scores, not unverified truth
labels. The artifact records every coefficient and its validation error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path


FEATURES = [
    "source_transparency", "evidence_coverage", "source_quality",
    "independent_leads", "sourcing_discipline", "direct_support_rate",
    "direct_conflict_rate",
]


def read_rows(path: Path) -> list[dict]:
    rows = []
    groups = set()
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        if not isinstance(row, dict) or not isinstance(row.get("group_id"), str) or not row["group_id"].strip():
            raise ValueError(f"{path}:{line_number}: a nonempty group_id is required")
        row["group_id"] = row["group_id"].strip()
        missing = set(FEATURES + ["target_score", "group_id"]) - row.keys()
        if missing:
            raise ValueError(f"{path}:{line_number}: missing {sorted(missing)}")
        if not 0 <= float(row["target_score"]) <= 100:
            raise ValueError(f"{path}:{line_number}: target_score must be between 0 and 100")
        for feature in FEATURES:
            if not 0 <= float(row[feature]) <= 1:
                raise ValueError(f"{path}:{line_number}: {feature} must be between 0 and 1")
        if row["group_id"] in groups:
            raise ValueError(f"{path}:{line_number}: duplicate report group_id")
        groups.add(row["group_id"])
        rows.append(row)
    return rows


def split(rows: list[dict], validation_percent: int) -> tuple[list[dict], list[dict]]:
    train, validation = [], []
    for row in rows:
        bucket = int.from_bytes(hashlib.sha256(str(row["group_id"]).encode()).digest()[:4], "big") % 100
        (validation if bucket < validation_percent else train).append(row)
    if not train or not validation:
        raise ValueError("Group split produced an empty partition")
    return train, validation


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--minimum-rows", type=int, default=50)
    parser.add_argument("--validation-percent", type=int, default=20)
    parser.add_argument("--maximum-mae", type=float, default=12.0)
    parser.add_argument("--epochs", type=int, default=3500)
    parser.add_argument("--learning-rate", type=float, default=0.025)
    parser.add_argument("--l2", type=float, default=0.01)
    args = parser.parse_args()
    rows = read_rows(args.input)
    if len(rows) < args.minimum_rows:
        raise ValueError(f"need at least {args.minimum_rows} independently reviewed reports; found {len(rows)}")
    train, validation = split(rows, args.validation_percent)
    means = {feature: sum(float(row[feature]) for row in train) / len(train) for feature in FEATURES}
    scales = {
        feature: max(0.05, math.sqrt(sum((float(row[feature]) - means[feature]) ** 2 for row in train) / len(train)))
        for feature in FEATURES
    }
    weights = {feature: 0.0 for feature in FEATURES}
    intercept = sum(float(row["target_score"]) for row in train) / len(train)
    for epoch in range(args.epochs):
        rate = args.learning_rate / math.sqrt(1 + epoch / 100)
        grad_weights = {feature: 0.0 for feature in FEATURES}; grad_intercept = 0.0
        for row in train:
            normalized = {feature: (float(row[feature]) - means[feature]) / scales[feature] for feature in FEATURES}
            prediction = intercept + sum(weights[feature] * normalized[feature] for feature in FEATURES)
            error = prediction - float(row["target_score"])
            grad_intercept += error
            for feature in FEATURES:
                grad_weights[feature] += error * normalized[feature]
        intercept -= rate * grad_intercept / len(train)
        for feature in FEATURES:
            weights[feature] -= rate * (grad_weights[feature] / len(train) + args.l2 * weights[feature])

    errors = []
    for row in validation:
        prediction = intercept + sum(
            weights[feature] * ((float(row[feature]) - means[feature]) / scales[feature]) for feature in FEATURES
        )
        prediction = max(1.0, min(100.0, prediction))
        errors.append(abs(prediction - float(row["target_score"])))
    mae = sum(errors) / len(errors)
    artifact = {
        "schema_version": 1,
        "model_type": "transparent_linear_trust_calibrator",
        "version": args.version,
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "dataset_fingerprint": hashlib.sha256(args.input.read_bytes()).hexdigest(),
        "label_definition": "Independent reviewer score for evidence adequacy and source transparency; not probability of truth.",
        "feature_order": FEATURES,
        "means": means,
        "scales": scales,
        "weights": weights,
        "intercept": intercept,
        "validation": {"rows": len(validation), "mae": round(mae, 4)},
        "deployment_gate": {"maximum_mae": args.maximum_mae, "passed": mae <= args.maximum_mae},
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(artifact, indent=2), encoding="utf-8")
    print(json.dumps({"artifact": str(args.output), "validation_mae": round(mae, 4), "deployment_gate": artifact["deployment_gate"]}, indent=2))


if __name__ == "__main__":
    main()
