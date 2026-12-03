"""Atomically promote validation-gated model artifacts into the runtime bundle."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path


EXPECTED = {
    "claim_model.json": "hashed_softmax",
    "evidence_model.json": "hashed_logistic",
    "trust_calibrator.json": "transparent_linear_trust_calibrator",
}


def checked_artifact(path: Path, expected_type: str) -> dict:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema_version") != 1 or payload.get("model_type") != expected_type:
        raise ValueError(f"{path}: unsupported schema or model type")
    if (payload.get("deployment_gate") or {}).get("passed") is not True:
        raise ValueError(f"{path}: deployment gate did not pass")
    if not str(payload.get("version", "")).strip():
        raise ValueError(f"{path}: version is required")
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release-dir", type=Path, required=True)
    parser.add_argument("--current-dir", type=Path, default=Path("models/current"))
    args = parser.parse_args()
    artifacts = {}
    for filename, expected_type in EXPECTED.items():
        source = args.release_dir / filename
        if not source.is_file():
            raise FileNotFoundError(f"required artifact is missing: {source}")
        artifacts[filename] = checked_artifact(source, expected_type)

    args.current_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "schema_version": 1,
        "promoted_at": datetime.now(timezone.utc).isoformat(),
        "artifacts": {},
    }
    for filename, payload in artifacts.items():
        source = args.release_dir / filename
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        manifest["artifacts"][filename] = {"version": payload["version"], "sha256": digest}
        with tempfile.NamedTemporaryFile("wb", dir=args.current_dir, delete=False) as temp:
            with source.open("rb") as incoming:
                shutil.copyfileobj(incoming, temp)
            temp.flush()
            os.fsync(temp.fileno())
            temporary = Path(temp.name)
        os.replace(temporary, args.current_dir / filename)
    manifest_path = args.current_dir / "manifest.json"
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=args.current_dir, delete=False) as temp:
        json.dump(manifest, temp, ensure_ascii=False, indent=2)
        temp.write("\n")
        temp.flush()
        os.fsync(temp.fileno())
        temporary = Path(temp.name)
    os.replace(temporary, manifest_path)
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
