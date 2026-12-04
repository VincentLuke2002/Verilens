# System debugging pass — 2026-12-04

This pass uses the existing Graphify map as navigation and verifies behavior
against source, regression suites and the local Docker deployment. It does not
establish real-world misinformation-detection accuracy.

## Confirmed defects corrected

- Install PHP mbstring explicitly in the web image. Upload, analysis and evidence
  handlers depend on its Unicode string functions.
- Route automatically detected TXT uploads through file extraction instead of
  treating them as an empty pasted-text submission.
- Reject malformed passing-gate models at load time: invalid dimensions, labels,
  weight indices, non-finite coefficients and invalid thresholds now produce
  explicit load errors and retain the rule fallback.
- Remove Model Lab's first-40-reports queue ceiling. Load each large analysis
  document only when needed, avoiding a sort of complete JSON documents.
- Distinguish unavailable/disabled public-web discovery from a locked model in
  Model Lab. An absent API response no longer implies that GDELT is ready.
- Reject missing/null group identifiers in preprocessing and duplicate report
  groups in trust calibration. Repeated rows cannot satisfy the independent
  report minimum.
- Return a plain HTTP 503 on database initialization failure instead of leaking
  a PHP stack trace with HTTP 200.
- Use standard HTTP 403 for invalid CSRF tokens; this Apache/PHP deployment
  translated the previous nonstandard 419 response into HTTP 500. Model Lab
  validates CSRF before opening the database.
- Bind the development database port to 127.0.0.1, preserving local tools without
  exposing MySQL on every host network interface.

## Verification

- 76 API unit/regression tests passed again on the rebuilt API image and current
  source bind mount (includes two new model-loader regression methods).
- Six training tests passed, including invalid and duplicate dataset groups.
- PHP trust-score and model-runtime suites passed; PHP source syntax checked.
- Six HTTP smoke tests passed on the rebuilt stack: pages, saved-report
  progressive disclosure, Model Lab CSRF, async evidence CSRF/JSON,
  pasted-text review and automatically inferred TXT-upload review.
- Forced an isolated CLI database connection failure: HTTP 503 and no stack trace.
- Existing synthetic challenge benchmark passed 34 stance, 24 sensationalism
  and nine registry cases. These are synthetic regression results only.
- A live evidence request completed through Wikipedia, Crossref, OpenAlex and
  Google Fact Check Tools. Relevance screening retained no leads for the sample;
  this confirms transport/payload handling, not retrieval recall or accuracy.
- Runtime status confirms both optional text models are absent and scraping is
  inactive. No fake training annotations or model artifacts were installed.

Run read-only/session-only HTTP checks after starting the stack:

```powershell
py -3 tests/smoke_http.py -v
```

These checks create temporary PHP sessions but never save test reports, evidence
or annotations. Database availability is required. They do not exercise every
file format or every provider against live data.

## Remaining boundaries

Authentication, per-user authorization, durable retrieval jobs and representative
multilingual evaluation are still required before unrestricted public hosting.
Gated scraping needs a real validated evidence model; no safety gate was lowered.
No visual screenshot comparison or dependency-vulnerability audit was performed.
