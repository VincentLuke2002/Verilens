# VeriLens architecture and verification flow

VeriLens is a local three-service application: PHP renders the workflow and
stores reports, FastAPI performs extraction, scanning, and evidence discovery,
and MySQL stores the reviewed state. The system flags claims for inspection and
keeps evidence provenance visible; it does not silently turn search matches into
truth verdicts.

```mermaid
flowchart LR
    U[User input] --> P[PHP submission UI]
    P -->|text or public URL or upload| A[FastAPI extraction]
    A --> F[Sentence segmentation and boilerplate filter]
    F --> C{Approved local claim model?}
    C -->|yes| CM[Calibrated claim classification]
    C -->|no| CR[Transparent claim rules]
    CM --> S[Claim and communication scan]
    CR --> S
    S --> R[Optional review and claim selection]
    R --> D[(MySQL report)]
    D --> O[Concise report overview]
    O --> X[Expandable analysis sections]
    O --> E[Retrieve evidence]
    E --> B[Ordered batches of 12]
    B --> V[Bounded provider searches]
    V --> ER{Approved relevance model?}
    ER -->|yes| EC[Rules plus calibrated ranking]
    ER -->|no| RR[Transparent relevance rules]
    EC --> M[Validate count, order, claim, status, HTTPS fields]
    RR --> M
    EC --> WG{Qualifying structured API lead?}
    WG -->|yes| GD[GDELT discovery]
    GD --> RB[Robots + SSRF + size checks]
    RB --> MR[Trained relevance threshold]
    MR --> M
    WG -->|no| M
    M --> T[Transactional evidence update]
    T --> D
```

## Input and preprocessing

`web/public/app/new.php` accepts pasted text, public article or social-post URLs,
screenshots, PDFs, and text files. `api/main.py` blocks local/private URL targets,
extracts public article bodies, and can use Open Graph or Twitter preview text for
public social posts. Preview-only results are labeled and linked media is recorded
as unverified context. Login-only pages return a paste-or-screenshot fallback.

Sentence splitting protects common titles, initials, acronyms, and decimals.
Standalone greetings, transitions, navigation labels, cookie prompts, and
newsletter text are omitted from scoring. The original normalized text, original
sentence indexes, raw document metrics, and a list of skipped sentences remain in
the report for auditability. Filtering therefore reduces scoring noise without
rewriting the submitted source.

## Report component hierarchy

The first viewport in `web/public/app/report.php` contains the factual status,
selected-claim count, evidence coverage, direct-check coverage, confidence, and
the highest-priority claims. `Show all` controls open the relevant native
`details` section and move focus to its summary. Independent sections expose:

1. evidence interpretation and score components;
2. article context and extraction quality;
3. sentence-by-sentence flags and skipped boilerplate;
4. claim-specific evidence leads, split into structured providers and a separate
   collapsible public-web context group with explicit model/API gate badges;
5. writing and persuasion signals;
6. original submitted content; and
7. methodology and limitations.

The evidence workspace also reads `GET /model-status` and shows whether public-web
discovery is ready, disabled, unavailable, or locked pending a promoted model.
This state is explanatory only: the normal structured providers remain usable.
The evidence loading dialog uses an indeterminate progress state until the server
returns. It does not mark guessed backend stages complete. Light and midnight
themes share the same layout and semantic colors, including loading and error
states.

## Evidence state rules

`web/public/app/evidence.php` acquires one named lock per report, retrieves results
before changing the database, then locks the submission row for the transaction.
Unsearchable claim fragments and failed/partial provider responses preserve saved
evidence. A complete provider pass intentionally replaces that claim's prior
results. The report recalculates its coverage and confidence from stored rows on
each request.

The numerical estimate is a review aid built from source transparency, evidence
coverage, source type, independent source leads, and sourcing discipline, with
narrow adjustments for direct published reviews and exact registry checks. Caps
prevent research leads or partial direct checks from presenting a report as fully
supported. When `models/current/trust_calibrator.json` passes its recorded
deployment gate, PHP applies its explicit linear coefficients before the same
safety caps. Otherwise it retains the rule score. The report exposes the method,
artifact version, and calibrated per-feature contributions.

## Optional model lifecycle

`api/ml_features.py` is the shared feature contract for training and serving.
`training/prepare_dataset.py` normalizes and de-duplicates local annotations;
`training/train_models.py` trains claim and evidence models with document-group
splits; `training/calibrate_trust.py` fits the score calibrator. Evidence ranking
uses separate training, probability-calibration, and final validation groups.

Only artifacts whose deployment gate passed can be promoted by
`training/promote_bundle.py`. Promotion uses atomic file replacement. The API
reloads claim/evidence artifacts when their file signatures change, while PHP
reloads the score artifact when its modification time changes. Missing, malformed,
or failed-gate artifacts are ignored, preserving the transparent fallback.

`GET /model-status` returns version, training timestamp, dataset fingerprint,
language coverage, and load errors without exposing annotations or credentials.
Saved evidence caveats record whether relevance came from rules alone or a named
model version.

`web/public/app/model-lab.php` is the local annotation boundary. It records
human sentence labels, exact-claim evidence relevance decisions, and reviewed
trust components in three normalized database tables. Exports preserve report
or claim group identifiers so training and validation cannot split related
examples. `training/run_training.ps1` consumes only these reviewed exports and
retains every existing deployment gate before atomically promoting a bundle.

## Gated public-web discovery

Public-web extraction is downstream of the existing APIs, not a replacement for
them. A validation-gated evidence model and at least one sufficiently relevant,
claim-specific structured API lead are both required before GDELT discovery is
attempted. Candidate pages then pass robots-policy, public-address, standard-port,
redirect, HTTPS, HTML, size, readable-text, and model-threshold checks. At most
one public page survives per claim after final relevance filtering.

The resulting item remains `context` with low source quality. Its model version,
relevance method, verification gate, and corroborating API providers are stored
in dedicated evidence columns and rendered as visible report badges; the caveat
also retains the GDELT provenance for auditability. It never becomes a direct
fact-check and cannot by itself label a claim supported or contradicted.

## Operational boundary

This remains a local prototype. Retrieval runs in a PHP request, authentication
and per-user ownership are absent, and a provider timeout can produce partial
coverage. Public deployment should add a durable worker queue, job status table,
authentication, rate limits, structured monitoring, and an annotated evaluation
set before presenting accuracy claims.

