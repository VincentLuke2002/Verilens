# Runtime model bundles

`current/` is mounted read-only into the API and web containers. Generated JSON artifacts are intentionally ignored by Git because they may be large or derived from restricted annotations. Keep versioned releases under `models/releases/` locally and promote only validation-gated artifacts with `training/promote_bundle.py`.

VeriLens starts safely without a bundle and uses its transparent rule-based pipeline.
