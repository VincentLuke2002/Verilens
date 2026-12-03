# VeriLens local model calibration

This directory provides an auditable, dependency-free training path for three optional models. VeriLens continues to work with its transparent rule engine when no artifact is installed or when an artifact fails its validation gate.

The models improve prioritization and evidence matching; they do **not** turn VeriLens into an automated arbiter of truth. The 1–100 value is an evidence-adequacy estimate, not a probability that an article is true.

## What is trained

| Artifact | Purpose | Runtime fallback |
|---|---|---|
| `claim_model.json` | Classify factual claims, opinions, predictions, interpretations, and non-claims | Existing check-worthiness rules |
| `evidence_model.json` | Rank whether a retrieved result directly addresses a claim | Token, entity, number, and directness rules |
| `trust_calibrator.json` | Calibrate the displayed evidence estimate from seven visible components | Existing weighted score |

All text models use the same stable hashed word/character features in training and serving. Character n-grams help with Filipino morphology, spelling variation, and Taglish code-switching without sending private text to a third-party model service.

## Annotation contracts

Claim JSONL requires one object per line:

```json
{"group_id":"article-001","text":"Tumaas ng 5% ang presyo noong 2025.","label":"factual","language":"tl"}
```

Allowed labels are `factual`, `opinion`, `prediction`, `interpretation`, and `non_claim`. `group_id` must identify the original document or thread, so related sentences never leak across training and validation.

Evidence JSONL:

```json
{"group_id":"claim-001","claim":"The rate increased by 5%.","title":"Official annual table","snippet":"The index rose 5 percent in 2025.","provider":"Official statistics","source_type":"Official dataset","directness":"Research lead","relevant":true,"language":"en"}
```

Trust-calibration JSONL has `group_id`, `target_score`, and these reviewer-scored inputs between 0 and 1: `source_transparency`, `evidence_coverage`, `source_quality`, `independent_leads`, `sourcing_discipline`, `direct_support_rate`, and `direct_conflict_rate`. The target must represent evidence adequacy under a written rubric—not whether the reviewer personally agrees with the article.

## Multilingual annotation guidance

- Sample English, Filipino, and Taglish by source type and topic; do not translate one English corpus and call that representative.
- Preserve code-switching, particles (`naman`, `daw`, `raw`, `kasi`), idioms, negation, quotations, and local named entities.
- Label opinions and predictions by meaning, not by language. A confident tone is not proof of factuality.
- Include difficult negative examples: greetings, headlines without predicates, calls to action, rhetorical questions, disclaimers, navigation text, and quoted opinion.
- Record adjudication disagreements. Evaluate each language group separately and block deployment if one group regresses materially, even when the aggregate score improves.
- Remove secrets and unnecessary personal data. Keep provenance and licensing notes outside the training text.

## Local workflow

Use Python 3.11 or newer; no extra training dependency is required.

The local **Model Lab** at `/app/model-lab.php` stores human annotations from
saved reports and exports the three raw JSONL files into `training/data`. Once
its minimum counters are satisfied, the complete prepare, train, calibrate,
promote, restart, and status-check sequence can be run with:

```powershell
powershell -ExecutionPolicy Bypass -File training/run_training.ps1
```

The script stops on missing data, preprocessing failures, failed deployment
gates, promotion errors, or an unhealthy runtime. It never lowers a gate.

```powershell
py -3 training/prepare_dataset.py --task claim --input training/data/claim_raw.jsonl --output training/data/claim_clean.jsonl
py -3 training/prepare_dataset.py --task evidence --input training/data/evidence_raw.jsonl --output training/data/evidence_clean.jsonl

py -3 training/train_models.py claim --input training/data/claim_clean.jsonl --output models/releases/2026-10-18/claim_model.json --version 2026-10-18
py -3 training/train_models.py evidence --input training/data/evidence_clean.jsonl --output models/releases/2026-10-18/evidence_model.json --version 2026-10-18
py -3 training/calibrate_trust.py --input training/data/trust_reviews.jsonl --output models/releases/2026-10-18/trust_calibrator.json --version 2026-10-18

py -3 training/promote_bundle.py --release-dir models/releases/2026-10-18 --current-dir models/current
docker compose up -d --force-recreate api web
```

`train_models.py --help` and `calibrate_trust.py --help` list all thresholds. Training writes artifacts even when a gate fails so the metrics can be inspected, but the runtime and promotion script reject failed artifacts. Promotion requires all three artifacts and replaces each file atomically. The Python API also detects promoted file changes without a restart; recreating both services remains the clearest local deployment step.

## Evaluation and release gates

- Split by `group_id`, never random rows, to prevent text from the same source appearing in multiple partitions. Evidence ranking uses separate training, probability-calibration, and final validation groups so the release gate is not measured on the data used to choose its threshold.
- Inspect macro F1, per-label scores, per-language results, and expected calibration error for claim classification.
- Inspect precision, recall, F1, Brier score, and per-language results for evidence relevance.
- Inspect mean absolute error for the trust calibrator and audit coefficient signs. A positive conflict coefficient is a reason to reject the release even if aggregate MAE passes.
- Run application tests after promotion. Keep the prior release directory so rollback is a deliberate promotion, not model retraining.
- Use human-reviewed, sufficiently large evaluation sets. The small examples in documentation are payload illustrations, not accuracy evidence.

## Runtime payloads and observability

`GET /model-status` reports loaded artifact versions, training timestamps, dataset fingerprints, languages, and load errors. `/health` only reports whether optional claim and evidence models loaded.

`POST /analyze` adds `model_label`, `model_confidence`, and `classification_source` to each claim. Evidence items add `relevance_method` and `relevance_model_version`. These fields allow the UI and saved report to distinguish trained calibration from transparent rules.

The evidence model cannot create evidence. Providers still independently query configured fact-check, scholarly, registry, knowledge-graph, and public-web sources; the model only ranks the returned payloads. Provider failures remain isolated and are returned as warnings rather than emptying successful results.

The optional GDELT public-web layer is intentionally stricter: it does not run until this evidence model passes its release gate and an existing structured API has already returned a qualifying lead. Add both model-positive and model-negative scraped-page pairs to future evidence annotation rounds so the gate is evaluated on publisher text, multilingual reporting, duplicated wire stories, and topic-only news matches.

## API payload safety

- Keep keys in `.env`; never place credentials or raw provider responses in artifacts.
- Validate URLs, identifiers, lengths, and required fields before persisting results.
- Retain provider name, publisher, publication date, directness, relevance method, and limitations with each evidence item.
- Deduplicate by canonical URL/provider identity, not title alone.
- Bound request time and batch size; partial provider failure must not erase evidence already saved.
- Treat model confidence as calibration metadata, never as a truth verdict.
