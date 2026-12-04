<p align="center"><img src="docs/assets/logo.svg" alt="VeriLens logo" width="420"></p>

# VeriLens — Evidence-first content analysis

<p align="center"><strong>Look closer. Trace the evidence. Understand the limits.</strong><br>Multilingual claim analysis with explainable signals and human-reviewed evidence.</p>

<p align="center">
  <img alt="Status: ongoing development" src="https://img.shields.io/badge/status-ongoing_development-e3b45b?style=for-the-badge">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-357d86?style=for-the-badge"></a>
  <img alt="Stage: local prototype" src="https://img.shields.io/badge/stage-local_prototype-174e5b?style=for-the-badge">
  <img alt="Languages: English, Filipino, Taglish" src="https://img.shields.io/badge/languages-EN_%C2%B7_FIL_%C2%B7_TAGLISH-357d86?style=for-the-badge">
</p>

<p align="center">
  <a href="#screenshots">Preview</a> &nbsp;·&nbsp;
  <a href="#technology-stack">Tech stack</a> &nbsp;·&nbsp;
  <a href="#external-sources-and-apis">Evidence APIs</a> &nbsp;·&nbsp;
  <a href="#start-with-docker-desktop">Quick start</a> &nbsp;·&nbsp;
  <a href="#training-status-and-validation">Model training</a> &nbsp;·&nbsp;
  <a href="SECURITY.md">Security</a>
</p>

> [!IMPORTANT]
> **Under active development—not production-ready.** VeriLens highlights claims and evidence gaps. It does not provide an automatic truth verdict, and its evidence estimate is not a probability that an article is true.

---

## About

Created by [Vincent Luke Elpedez](https://github.com/VincentLuke2002), VeriLens helps readers investigate articles and social posts using explainable signals, multilingual claim screening, and attributed evidence leads. It focuses on English, Filipino and Taglish. A flag is a reason to investigate—not a declaration that content is fake. Its 1–100 evidence estimate is not a probability of truth. Dataset collection, evaluation and security hardening remain ongoing.

### Built around a clearer review experience

| Inspect the claim | Follow the evidence | Keep the context |
| :--- | :--- | :--- |
| Separate factual assertions from opinions, predictions and filler. | Search multiple providers and retain source attribution and limitations. | Read a concise overview, then expand only the analysis you need. |
| **English · Filipino · Taglish** | **Published reviews · Research · Registries** | **Explainable estimates · Human review** |

## Screenshots

<p><img alt="Midnight theme" src="https://img.shields.io/badge/UI-midnight_%2B_light-174e5b?style=flat-square"> <img alt="Progressive disclosure" src="https://img.shields.io/badge/reports-progressive_disclosure-357d86?style=flat-square"></p>

Earlier development captures provided by the project owner; current wording and metrics may differ.

### At a glance

![Report overview and claims needing review](docs/screenshots/report-overview.png)

<details>
<summary><strong>Explore the detailed report layout</strong></summary>

Each section opens independently, keeping granular analysis available without filling the first viewport.

![Independently expandable detailed analysis sections](docs/screenshots/report-sections.png)

</details>

---

## Technology stack

<p align="center">
  <img alt="Python 3.12" src="https://img.shields.io/badge/Python_3.12-3776AB?style=for-the-badge&amp;logo=python&amp;logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&amp;logo=fastapi&amp;logoColor=white">
  <img alt="PHP 8.3" src="https://img.shields.io/badge/PHP_8.3-777BB4?style=for-the-badge&amp;logo=php&amp;logoColor=white">
  <img alt="Apache" src="https://img.shields.io/badge/Apache-D22128?style=for-the-badge&amp;logo=apache&amp;logoColor=white">
  <img alt="MySQL 8.4" src="https://img.shields.io/badge/MySQL_8.4-4479A1?style=for-the-badge&amp;logo=mysql&amp;logoColor=white">
</p>
<p align="center">
  <img alt="HTML5" src="https://img.shields.io/badge/HTML5-E34F26?style=for-the-badge&amp;logo=html5&amp;logoColor=white">
  <img alt="CSS" src="https://img.shields.io/badge/CSS-663399?style=for-the-badge&amp;logo=css&amp;logoColor=white">
  <img alt="JavaScript" src="https://img.shields.io/badge/JavaScript-F7DF1E?style=for-the-badge&amp;logo=javascript&amp;logoColor=black">
  <img alt="Docker" src="https://img.shields.io/badge/Docker-2496ED?style=for-the-badge&amp;logo=docker&amp;logoColor=white">
  <img alt="spaCy" src="https://img.shields.io/badge/spaCy-09A3D5?style=for-the-badge&amp;logo=spacy&amp;logoColor=white">
</p>

| Layer | Technologies |
| --- | --- |
| Interface | Server-rendered HTML, CSS, vanilla JavaScript; responsive progressive disclosure; light/midnight themes |
| Web backend | PHP 8.3, Apache, PDO/MySQL, cURL, sessions and CSRF tokens |
| Analysis API | Python 3.12 container, FastAPI, Uvicorn, Pydantic, HTTPX, python-multipart |
| Extraction | Trafilatura, PyMuPDF, Pillow, pytesseract, Tesseract OCR (English pack) |
| NLP | spaCy + en_core_web_sm; Lingua language detector; targeted Filipino/Taglish rules |
| Optional local ML | Hashed word/character features, softmax claim classifier, logistic evidence ranker, linear trust calibration; CPU-only |
| Storage | MySQL 8.4, Docker volume, local JSON models and JSONL datasets |
| Tooling | Docker Desktop/Compose, PowerShell, Python unittest, PHP tests, Graphify architecture mapping |
| Visual identity | CSS V brand mark; Inter, Newsreader and IBM Plex Mono through Google Fonts |
| Optional demo tunnel | Cloudflare Tunnel (cloudflared); does not replace authentication or production security |

Pinned Python versions: [api/requirements.txt](api/requirements.txt). Training requires Python 3.11+ and no GPU.

## External sources and APIs

<p align="center">
  <img alt="Fact-check reviews" src="https://img.shields.io/badge/ClaimReview-published_reviews-174e5b?style=flat-square">
  <img alt="Scholarly discovery" src="https://img.shields.io/badge/Research-scholarly_discovery-357d86?style=flat-square">
  <img alt="Registry metadata" src="https://img.shields.io/badge/Registries-metadata_checks-526780?style=flat-square">
  <img alt="Gated web discovery" src="https://img.shields.io/badge/Public_web-model_gated-e3b45b?style=flat-square">
</p>

| Provider | Role | Configuration |
| --- | --- | --- |
| Google Fact Check Tools | Published ClaimReview and attributed publisher ratings | Optional GOOGLE_FACT_CHECK_API_KEY |
| Wikipedia | Multilingual background context | No key |
| Wikidata | Entity identifiers, properties and qualifiers | No key |
| Crossref | DOI/publication metadata and available abstracts | Optional CROSSREF_MAILTO |
| Europe PMC | Biomedical literature/abstract discovery | No key |
| ClinicalTrials.gov v2 | NCT identifiers and narrow registry checks | No key; registration is not efficacy proof |
| OpenAlex | Scholarly metadata, abstracts and open-access locations | Optional OPENALEX_API_KEY |
| Internet Archive Wayback Availability | Archived source/provenance hints | No key |
| GDELT DOC 2.0 + bounded page extraction | Public-news context | Requires promoted evidence model, model relevance and structured-API corroboration |

Providers return leads, not universal truth verdicts. Access requirements/quotas can change. Use your own credentials, kept only in the ignored .env file. See [API_AUDIT.md](API_AUDIT.md).

## Clone

```powershell
git clone https://github.com/VincentLuke2002/Verilens.git
cd Verilens
```

Then follow the Docker instructions below.

VeriLens is an evidence-first content analysis prototype. It supports pasted text, social-media posts, public article URLs, screenshots, text files, and PDFs; user-reviewed candidate claims; detailed sentence-level reliability signals; communication indicators; locally saved evidence leads; and honest abstention when retrieved sources do not establish a verdict.

## Included services

- `web`: PHP 8.3 with Apache
- `api`: FastAPI analysis service
- `db`: MySQL 8.4

## Article URL extraction

The Article URL input downloads a publicly accessible HTML page, removes navigation and unrelated page elements, extracts the likely article body, and shows the result for user correction before scanning. It also attempts to identify the title, publisher, author, and publication date from page metadata.

Safety controls block localhost, Docker/internal services, private and special-use IP addresses, embedded credentials, nonstandard ports, excessive redirects, non-HTML responses, pages over 2 MB, and slow responses. Paywalled, login-only, heavily scripted, or extraction-resistant pages may not work; users can upload a screenshot instead.

## Start with Docker Desktop

1. Install and open Docker Desktop.
2. Make sure Docker Desktop is using Linux containers.
3. Open PowerShell in this project directory.
4. Create the local environment file:

   ```powershell
   Copy-Item .env.example .env
   ```

5. Open `.env` and replace both example database passwords.
6. Build and start the application:

   ```powershell
   docker compose up --build
   ```

7. Wait until the `db`, `api`, and `web` services are healthy/running.
8. Open `http://localhost:8081` (or the `WEB_PORT` configured in `.env`).
9. Select **Try VeriLens**, paste content or upload a supported file, review the extraction and candidate claims, and create the report.

## What the detailed scanner examines

- Every sentence, including sentences with no configured concern
- Factual claims, opinions, predictions, interpretations, and general statements
- Claim checkworthiness and review priority
- Unnamed or vague attribution
- Numbers without visible sourcing
- Missing comparison baselines, time periods, populations, and denominators
- Absolute certainty and unsupported generalizations
- A first-pass article understanding estimate: likely purpose, main message, supporting points, stance, and topic keywords
- Contextual emotional language with seven explainable categories, intensity, likely target, and exact matched wording
- Separation of author/narrator language from direct quotations and attributed-source language
- Negation and emphasis context so quoted or negated emotion is not treated like a direct author statement
- Social-post warning levels with a clear "Not factually verified" status and verify-before-sharing guidance
- Appeal to pity, guilt pressure, sharing pressure, fear appeals, and other persuasive tactics
- Urgency, sharing pressure, emotionally loaded language, and fear appeals
- Conspiracy framing, bandwagon language, personal attacks, and possible false dilemmas
- Anecdotal generalization and causal claims
- Direct attributions, dates, uncertainty language, and methodology references
- Content-domain detection for health, science, finance, government, law, consumer products, technology, education, disasters, and culture
- Claim decomposition into named entities, numbers, dates, quoted wording, and source cues
- A sentence-specific verification plan, evidence requirements, and reasoning checks
- Commercial conflicts, citation markers without references, testimonials, unsupported rankings, causal sequences, unattributed quotations, and time-sensitive claims
- Reading level, sentence length, lexical diversity, punctuation, capitalization, and numeric-expression counts
- Local detection for 75 languages, with a visible confidence and coverage label on every new report
- Full English NLP parsing plus targeted Filipino/Tagalog and Taglish cues for certainty, uncertainty, urgency, sharing pressure, pity, guilt, secrecy framing, loaded wording, and emotion
- Honest limited-coverage warnings for languages without a validated language-specific rule set

The report also displays a transparent 1–100 evidence-based trust estimate. It combines source transparency, evidence coverage, source type, independent corroboration, and sourcing problems. It is capped when the system has only topic context or research leads, and it is not a guarantee of truth. An optional, validation-gated local calibrator may adjust these same visible components; the report always discloses whether rules or a model produced the pre-cap estimate.

Qualifying Google Fact Check results are included as a disclosed adjustment to the trust estimate. A direct Google-indexed review must have a published rating, `Direct fact-check` classification, relevance of at least 65/100, and source-type quality of at least 75/100. A supporting rating adds 6 points (maximum +12); a contradicting rating subtracts 25 points (maximum -50). Duplicate results from the same publisher for the same claim count once. Google indexes these reviews but does not author the publisher's verdict.

## Local evidence retrieval

Open a saved report and select **Retrieve evidence**. VeriLens searches selected factual claims in rate-limit-safe batches and stores the results in the local MySQL database.

- Wikipedia context search works without a key and uses the detected language edition when available (for example, Filipino claims use Tagalog Wikipedia).
- Crossref scholarly metadata search works without a key.
- Europe PMC biomedical literature search works without a key and is used for health and science content.
- ClinicalTrials.gov API v2 works without a key. VeriLens checks exact NCT identifiers and explicit named-institution trial assertions, then clearly separates registry metadata from evidence of treatment effectiveness.
- Google Fact Check Tools search is optional. Add `GOOGLE_FACT_CHECK_API_KEY` to `.env`, then recreate the API container to enable published fact-check reviews.
- OpenAlex scholarly discovery is optional. Create a free key at `https://openalex.org/settings/api`, add it as `OPENALEX_API_KEY`, and recreate the API container.
- `CROSSREF_MAILTO` is optional and identifies the client to Crossref's polite pool.
- GDELT-backed public-web discovery is enabled with `ENABLE_PUBLIC_WEB_DISCOVERY=true`, but it remains locked until a validation-gated evidence model is promoted. It fetches at most `PUBLIC_WEB_MAX_PAGES` candidate pages, respects robots policies, and saves at most one model-relevant page only when an existing API also produced a qualifying claim-specific lead.

Each retrieved item records a relevance score, source-type quality, and whether it is a direct fact-check, research lead, or background context. Research and context results never automatically become supporting evidence. The user must open each result and confirm that it addresses the same claim before changing a factual assessment.

Scraped public pages are always background context. They record the model version and the structured providers that unlocked them, receive a deliberately low source-quality value, and cannot independently produce a support or contradiction status.

### Training & Model Lab

Open **Model Lab** from the application sidebar to turn saved reports into
human-reviewed claim, evidence-relevance, and trust-calibration annotations.
The page shows per-label readiness counters, exports valid JSONL into
`training/data`, and reports the live model/GDELT gate state. When every review
minimum is satisfied, run `powershell -ExecutionPolicy Bypass -File
training/run_training.ps1`; the script preserves the validation gates and stops
instead of promoting a weak or incomplete bundle.

See [API_AUDIT.md](API_AUDIT.md) for the provider-by-provider capability audit, [ARCHITECTURE.md](ARCHITECTURE.md) for the current processing and evidence-state flow, and [training/README.md](training/README.md) for annotation contracts, preprocessing, training, evaluation, and artifact promotion.

ClinicalTrials.gov conclusions are deliberately narrow:

- A found NCT record supports registration metadata only.
- A condition, intervention, or named-organization mismatch can contradict that specific metadata claim.
- An efficacy or safety claim remains a research lead even when registry results are posted; the registry is not treated as an automatic efficacy verdict.
- A sponsor search with no match is inconclusive unless the submitted text explicitly claims registration in ClinicalTrials.gov.

Run the offline hard-negative benchmark for the stance, sensationalism, and registry layers:

```powershell
docker compose exec -T api python /app/benchmark_new_features.py
```

The benchmark is a curated synthetic challenge set and reports precision, recall, and F1. It is a regression gate, not a population-level accuracy estimate or substitute for evaluation on independently annotated real-world articles.

## Useful Docker commands

Start in the background:

```powershell
docker compose up --build -d
```

View service status:

```powershell
docker compose ps
```

View recent logs:

```powershell
docker compose logs --tail=100
```

Stop the containers while keeping database data:

```powershell
docker compose down
```

Reset the local database completely:

```powershell
docker compose down -v
docker compose up --build
```

The reset command permanently removes prototype reports stored in the Docker database volume.

## Current limitations

- OCR currently uses the English Tesseract language pack; pasted and URL-extracted text can still be language-detected independently.
- Detailed language rules are currently strongest for English and targeted Filipino/Tagalog/Taglish. Other detected languages retain structural checks and evidence retrieval but are labeled Limited coverage.
- Candidate claims use transparent prototype rules by default. A locally trained classifier can assist only after its validation gate passes; neither path is a fact-check verdict.
- Evidence relevance uses transparent matching by default and may be calibrated by a validation-gated local ranker. Provider results still require human review.
- A missing ClinicalTrials.gov result applies only to that registry; it does not prove that no study exists in another registry.
- Google Fact Check results require an optional user-provided API key and quota.
- OpenAlex requires a free user-provided API key under its current API policy.
- No collection of free APIs covers every possible claim. Some claims require court records, regulator databases, official statistics, local-language sources, or manual research.
- Authentication is not included in this first vertical slice.

## Next implementation phase

1. Add manual evidence approval and final verdict controls.
2. Evaluate Filipino/Taglish rules on an annotated Philippine news and social-post test set, then add Cebuano and other regional-language resources.
3. Add authentication and per-user report ownership.
4. Evaluate claim extraction, flags, and evidence relevance using annotated examples.

## Repository layout

```text
api/                  Analysis, extraction, provider integrations and tests
web/public/           PHP pages and frontend assets
web/src/              Database helpers, scoring and PHP model runtime
web/tests/            PHP regression checks
database/schema.sql   MySQL initialization schema
training/             Annotation preprocessing, training and promotion
training/data/        Private local annotation exports (ignored)
models/current/       Promoted artifacts (ignored)
models/releases/      Candidate model bundles (ignored)
uploads/              Private user files (ignored)
tests/                Benchmarks and staged-publication checks
docs/                 Logo and development screenshots
graphify-out/         Local generated project map (ignored)
```

## Training status and validation

No trained model or private dataset is bundled. If models/current is empty, the app uses transparent rules and public-web discovery stays locked. Restarting Docker does not train a model. Review examples in Model Lab, export all three datasets, then run:

```powershell
powershell -ExecutionPolicy Bypass -File training/run_training.ps1
```

The runner stops on missing data or failed gates. Minimum dataset counts alone do not prove accuracy. See [training/README.md](training/README.md).

```powershell
docker compose exec -T api python -m unittest discover -s /app -p 'test_*.py'
py -3 -m unittest discover -s training -p 'test_*.py'
php web/tests/test_trust_score.php
php web/tests/test_model_runtime.php
py -3 tests/smoke_http.py -v
docker compose config --quiet
git diff --check
py -3 tests/check_publication.py
```

The publication check scans staged content for configured local secret values, common credential patterns and runtime/private files. Always review the staged diff too.

## GitHub and deployment

GitHub hosts this source. **GitHub Pages cannot run this PHP/FastAPI/MySQL application.** Use a Docker-capable server for the complete stack. This directory is ready for local development deployment, not unrestricted public production hosting.

Before public hosting, add authentication, per-user authorization, restricted Model Lab access, HTTPS, rate limits, upload controls, backups, dependency updates and a durable evidence-retrieval queue. MySQL port 3307 is bound to localhost for local database tools; keep it private or remove the mapping on a server. Cloudflare Tunnel alone does not secure the application.

Keep .env, API keys, tunnel logs, uploads, database dumps, annotations and private model artifacts out of Git. Use deployment secrets on your server. If any credential has ever leaked, revoke/rotate it—hiding it afterward is not sufficient. See [SECURITY.md](SECURITY.md).

## Documentation and credits

- [Architecture](ARCHITECTURE.md), [provider audit](API_AUDIT.md), [training guide](training/README.md), and [security guidance](SECURITY.md).
- [System debugging results and reproducible smoke checks](docs/DEBUGGING.md).
- [Public APIs catalogue](https://github.com/public-apis/public-apis) for integration discovery; it does not supply API keys.
- Graphify for the generated local architecture map; Docker and the libraries listed above for implementation.
- Provider content and screenshot article excerpts belong to their respective publishers and are illustrative, not endorsed conclusions.

## License

VeriLens is licensed under the [MIT License](LICENSE).

Copyright (c) 2026 Vincent Luke Elpedez. Dependencies, fonts, API content and datasets retain their own licenses and terms.
