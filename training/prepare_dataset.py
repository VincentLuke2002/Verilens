"""Validate, normalize, and de-duplicate local VeriLens annotation JSONL files."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "api"))

from ml_features import normalize_ml_text  # noqa: E402


CLAIM_LABELS = {"factual", "opinion", "prediction", "interpretation", "non_claim"}


def validate(row: dict, task: str, line: int) -> dict:
    clean = dict(row)
    if not isinstance(clean.get("group_id"), str) or not clean["group_id"].strip():
        raise ValueError(f"line {line}: group_id is required to prevent train/validation leakage")
    clean["group_id"] = str(clean["group_id"]).strip()
    if task == "claim":
        clean["text"] = normalize_ml_text(str(clean.get("text", "")))
        if len(clean["text"].split()) < 2:
            raise ValueError(f"line {line}: claim text is too short")
        if clean.get("label") not in CLAIM_LABELS:
            raise ValueError(f"line {line}: label must be one of {sorted(CLAIM_LABELS)}")
        clean["language"] = str(clean.get("language", "und")).lower()
    elif task == "evidence":
        for field in ("claim", "title", "snippet"):
            clean[field] = normalize_ml_text(str(clean.get(field, "")))
        if not clean["claim"] or not clean["title"]:
            raise ValueError(f"line {line}: evidence rows require claim and title")
        if clean.get("relevant") not in (True, False, 0, 1):
            raise ValueError(f"line {line}: relevant must be a boolean")
        clean["relevant"] = bool(clean["relevant"])
        clean["language"] = str(clean.get("language", "und")).lower()
    else:
        raise ValueError(f"unsupported task: {task}")
    clean.pop("_line", None)
    return clean


def row_key(row: dict, task: str) -> tuple[str, ...]:
    if task == "claim":
        return row["group_id"], row["text"]
    return row["group_id"], row["claim"], row["title"], row["snippet"]


def target(row: dict, task: str) -> object:
    return row["label"] if task == "claim" else row["relevant"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", choices=("claim", "evidence"), required=True)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    accepted: dict[tuple[str, ...], dict] = {}
    rejected = 0
    for line_number, raw_line in enumerate(args.input.read_text(encoding="utf-8").splitlines(), 1):
        if not raw_line.strip():
            continue
        try:
            raw = json.loads(raw_line)
            if not isinstance(raw, dict):
                raise ValueError("row is not an object")
            row = validate(raw, args.task, line_number)
        except (json.JSONDecodeError, ValueError) as exc:
            rejected += 1
            print(f"rejected {args.input}:{line_number}: {exc}", file=sys.stderr)
            continue
        key = row_key(row, args.task)
        if key in accepted and target(accepted[key], args.task) != target(row, args.task):
            raise ValueError(f"conflicting annotations for {key!r}")
        accepted[key] = row

    if not accepted:
        raise ValueError("no valid rows remain after preprocessing")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="\n") as handle:
        for row in accepted.values():
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    print(json.dumps({"accepted": len(accepted), "rejected": rejected, "output": str(args.output)}))


if __name__ == "__main__":
    main()
