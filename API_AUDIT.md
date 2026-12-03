# VeriLens external data and API audit

This audit records the integrations that the current code actually calls. The
`public-apis` GitHub repository is a catalogue; it does not provide credentials,
and adding every listed API would reduce precision and increase failure modes.
VeriLens therefore uses a small set of providers with a defined verification
role.

| Provider | Configuration | Used for | What it cannot establish |
| --- | --- | --- | --- |
| Google Fact Check Tools | `GOOGLE_FACT_CHECK_API_KEY` | Published `ClaimReview` records and the named publisher's rating | Google does not author the verdict; a textual match can still concern a different claim |
| Wikipedia | None | Multilingual topic and revision context | Encyclopedic context is not direct support or contradiction |
| Wikidata | None | Structured entity properties, qualifiers, and identifiers | Collaborative records require reference and revision inspection |
| Crossref | Optional `CROSSREF_MAILTO` | DOI and publication metadata, including abstracts when supplied | Indexing and publication do not prove a paper supports a claim |
| Europe PMC | None | Biomedical literature discovery and abstracts | Search results require study-design, population, outcome, and integrity review |
| ClinicalTrials.gov API v2 | None | Exact NCT records and explicit registry/sponsor assertions | Registration does not establish efficacy or safety |
| OpenAlex | `OPENALEX_API_KEY` | Scholarly discovery, indexed abstracts, open-access locations, and retraction metadata | Citations and metadata are not factual verdicts |
| Internet Archive Wayback Availability | None | Optional archived source URL and capture date | A snapshot preserves provenance; it does not verify the captured claims |
| GDELT DOC 2.0 + bounded page extraction | Validation-gated evidence model and `ENABLE_PUBLIC_WEB_DISCOVERY=true` | Discover up to two recent public-news pages, check robots policy, safely extract text, and rank it against the claim | A scraped article is not proof, is not automatically independent, and cannot produce a support/contradiction verdict |

Tesseract, spaCy, Trafilatura, and the language detector are local libraries,
not external evidence APIs.

## Request and failure handling

- The browser submits evidence retrieval asynchronously and receives JSON.
- PHP sends every selected, searchable claim in ordered batches of 12.
- The API searches up to three claims concurrently, serializes Crossref calls,
  limits structured-provider work to 18 seconds, and limits each claim to 40 seconds when gated web discovery runs.
- Each result repeats the normalized claim and reports `complete`, `partial`, or
  `failed`, plus the providers attempted and completed.
- PHP validates result count, order, claim text, status, and HTTPS source fields
  before starting a database transaction.
- Complete refreshes replace evidence for that claim. Partial and failed searches
  retain existing evidence; partial searches may add newly returned unique URLs.
- A MySQL named lock prevents overlapping retrieval jobs for the same report.

The current request is still a synchronous server operation behind an
asynchronous browser screen. A very large report can take several minutes and
does not survive a web-container restart. A durable queue and job table are the
appropriate next step for public multi-user hosting.

## Evidence interpretation

Provider results are screened for subject and claim-term overlap, deduplicated
within each claim, and capped by source type. One source may legitimately appear
under several claims. Research leads remain `context`; only a sufficiently close
published fact-check rating or a narrow registry metadata check can affect the
direct-check status. The report percentages describe retrieval coverage and
direct-check coverage. They are not probabilities that an article is true.

Public-web discovery has two additional gates. It remains locked until an
evidence-relevance artifact has passed its deployment gate, and it runs only when
an existing structured provider has already returned a sufficiently relevant,
claim-specific lead. GDELT supplies candidate URLs; VeriLens checks public DNS,
standard ports, redirects, response type and size, publisher robots policy, and
the trained relevance threshold before saving at most one scraped page per claim.
The saved page remains `context`, has deliberately low source quality, records
its model version and corroborating providers, and cannot change a direct verdict.
GDELT's official DOC 2.0 description is available at
<https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/>.

No free provider covers every topic. Legal claims, elections, local events,
company filings, official statistics, and claims in under-indexed languages can
require primary records or manual research outside these integrations.

