<?php
require_once __DIR__ . '/../../src/bootstrap.php';

$id = filter_input(INPUT_GET, 'id', FILTER_VALIDATE_INT);
if (!$id) {
    http_response_code(404);
    exit('Report not found.');
}

$submissionStatement = db()->prepare('SELECT * FROM submissions WHERE id = ?');
$submissionStatement->execute([$id]);
$submission = $submissionStatement->fetch();
if (!$submission) {
    http_response_code(404);
    exit('Report not found.');
}

$claimsStatement = db()->prepare('SELECT * FROM claims WHERE submission_id = ? ORDER BY position_index');
$claimsStatement->execute([$id]);
$claims = $claimsStatement->fetchAll();

$evidenceStatement = db()->prepare('SELECT e.* FROM evidence e INNER JOIN claims c ON c.id = e.claim_id WHERE c.submission_id = ? ORDER BY c.position_index, e.id');
$evidenceStatement->execute([$id]);
$evidenceByClaim = [];
foreach ($evidenceStatement->fetchAll() as $evidenceItem) {
    $evidenceByClaim[(int) $evidenceItem['claim_id']][] = $evidenceItem;
}
$evidenceCount = array_sum(array_map('count', $evidenceByClaim));
$publicWebEvidenceCount = 0;
foreach ($evidenceByClaim as $items) {
    $publicWebEvidenceCount += count(array_filter(
        $items,
        static fn(array $item): bool => ($item['source_type'] ?? '') === 'Public web article'
    ));
}
$modelStatus = analysis_model_status();
$publicWebStatus = is_array($modelStatus['public_web_discovery'] ?? null)
    ? $modelStatus['public_web_discovery']
    : [];
$publicWebState = empty($modelStatus['available'])
    ? 'unavailable'
    : (!empty($publicWebStatus['active']) ? 'ready' : (!empty($publicWebStatus['configured']) ? 'locked' : 'disabled'));
$renderEvidenceResult = static function (array $evidence, bool $publicWeb = false): void {
    $relationship = in_array(($evidence['relationship'] ?? ''), ['supports', 'contradicts', 'context'], true)
        ? (string) $evidence['relationship']
        : 'context';
    $corroborators = [];
    if (!empty($evidence['corroborated_by_json'])) {
        try {
            $decoded = json_decode((string) $evidence['corroborated_by_json'], true, 32, JSON_THROW_ON_ERROR);
            $corroborators = is_array($decoded) ? array_values(array_filter($decoded, 'is_string')) : [];
        } catch (JsonException) {
            $corroborators = [];
        }
    }
    ?>
    <article class="evidence-result relationship-<?= h($relationship) ?><?= $publicWeb ? ' public-web-result' : '' ?>">
        <div class="evidence-result-head">
            <div><span class="eyebrow"><?= h($evidence['source_type'] ?? 'Context') ?> &middot; <?= h($evidence['provider'] ?? 'Unknown') ?></span><h4><a href="<?= h($evidence['source_url'] ?? '') ?>" target="_blank" rel="noopener noreferrer"><?= h($evidence['source_title'] ?? 'Untitled source') ?></a></h4></div>
            <span class="relationship-badge relationship-<?= h($relationship) ?>"><?= h($relationship === 'context' ? 'Context only' : ucfirst($relationship)) ?></span>
        </div>
        <?php if ($publicWeb): ?>
            <div class="web-verification-strip" aria-label="Public web verification gates">
                <span class="gate-badge gate-pass"><i aria-hidden="true">&#10003;</i> Model relevance passed</span>
                <span class="gate-badge gate-pass"><i aria-hidden="true">&#10003;</i> API corroboration passed</span>
                <span class="gate-badge gate-warning">Context only — not proof</span>
            </div>
        <?php endif; ?>
        <div class="evidence-meta"><span><?= h($evidence['publisher'] ?: 'Publisher not identified') ?></span><?php if (!empty($evidence['published_at'])): ?><span><?= h($evidence['published_at']) ?></span><?php endif; ?><span><?= h($evidence['directness'] ?? 'Background context') ?></span><span>Relevance <?= h((string) ($evidence['relevance_score'] ?? 0)) ?>/100</span><span>Source-type quality <?= h((string) ($evidence['source_quality'] ?? 50)) ?>/100</span><?php if (!empty($evidence['external_rating'])): ?><span>Published rating: <strong><?= h($evidence['external_rating']) ?></strong></span><?php endif; ?></div>
        <?php if ($publicWeb): ?>
            <div class="web-verification-details">
                <div><span>Relevance method</span><strong><?= h($evidence['relevance_method'] ?? 'Validation-gated relevance model') ?></strong></div>
                <div><span>Model version</span><strong><?= h($evidence['relevance_model_version'] ?: 'Not recorded') ?></strong></div>
                <div><span>Corroborating APIs</span><strong><?= h($corroborators ? implode(' · ', $corroborators) : 'Not recorded') ?></strong></div>
            </div>
        <?php endif; ?>
        <p><?= h($evidence['evidence_passage'] ?? '') ?></p>
        <div class="evidence-caveat"><strong><?= $publicWeb ? 'Verification limit:' : 'Use carefully:' ?></strong> <?= h($evidence['caveat'] ?: 'Confirm that this result addresses the same claim before relying on it.') ?></div>
    </article>
    <?php
};
$evidenceNotice = $_SESSION['evidence_notice'] ?? null;
$evidenceWarning = $_SESSION['evidence_warning'] ?? null;
$evidenceError = $_SESSION['evidence_error'] ?? null;
unset($_SESSION['evidence_notice'], $_SESSION['evidence_warning'], $_SESSION['evidence_error']);

$detailStatement = db()->prepare('SELECT * FROM detailed_analyses WHERE submission_id = ?');
$detailStatement->execute([$id]);
$detailRow = $detailStatement->fetch();
$analysis = $detailRow ? json_decode($detailRow['analysis_json'], true) : [];
$extraction = $detailRow && $detailRow['extraction_json'] ? json_decode($detailRow['extraction_json'], true) : null;
$metrics = $analysis['document_metrics'] ?? [];
$summary = $analysis['scan_summary'] ?? [];
$sentences = $analysis['sentences'] ?? [];
$communication = $analysis['communication'] ?? [];
$stanceAudit = $analysis['stance_tone_audit'] ?? [];
$understanding = $analysis['article_understanding'] ?? [];
$contentAssessment = $analysis['content_assessment'] ?? [];
$languageAnalysis = $analysis['language_analysis'] ?? [];
$categories = $summary['categories'] ?? [];
$trustEstimate = calculate_trust_estimate($analysis, $claims, $evidenceByClaim, $extraction);
$contentDomains = $understanding['content_domains'] ?? ['General current affairs'];

$signalPalette = ['#167d7f', '#3568a8', '#82530d', '#8b5aa5', '#b54747', '#687386', '#287a55', '#c17622'];
$signalTotal = array_sum(array_map('intval', $categories));
$signalSegments = [];
$signalCursor = 0.0;
foreach (array_values($categories) as $index => $count) {
    $portion = $signalTotal > 0 ? ((int) $count / $signalTotal) * 100 : 0;
    $signalSegments[] = sprintf('%s %.2f%% %.2f%%', $signalPalette[$index % count($signalPalette)], $signalCursor, $signalCursor + $portion);
    $signalCursor += $portion;
}
$signalChartStyle = $signalSegments
    ? 'background: conic-gradient(' . implode(', ', $signalSegments) . ');'
    : 'background: #e4e9ee;';

$writingStyle = (string) ($communication['writing_style'] ?? 'Unavailable');
$styleOptions = ['Informational or expository', 'Opinion-oriented', 'Persuasive or argumentative'];
$tones = $communication['tones'] ?? [];
$toneOptions = array_values(array_unique(array_merge(['Neutral or informational', 'Emotionally forceful', 'Urgent', 'Emphatic'], $tones)));
$certaintyTerms = $communication['certainty_language'] ?? [];
$uncertaintyTerms = $communication['uncertainty_language'] ?? [];
$languageTotal = count($certaintyTerms) + count($uncertaintyTerms);
$certaintyShare = $languageTotal > 0 ? (count($certaintyTerms) / $languageTotal) * 100 : 50;
$sensationalismScore = (int) ($communication['sensationalism_score'] ?? 0);
$sensationalismLevel = (string) ($communication['sensationalism_level'] ?? 'Low');
$quickStatus = (string) ($trustEstimate['status'] ?? 'insufficient');
$quickStatusTitle = match ($quickStatus) {
    'supported' => 'Selected claims have direct support',
    'contradicted' => 'A claim needs urgent review',
    'unverified' => 'Relevant leads need human review',
    default => 'Not enough evidence yet',
};
$quickStatusMessage = match ($quickStatus) {
    'supported' => 'Each selected claim has a qualifying published review. Check that the review addresses the same wording and context.',
    'contradicted' => 'At least one selected claim conflicts with a published fact-check or an exact registry check. Inspect that source before sharing.',
    'unverified' => 'Possible sources were retrieved, but they do not establish a factual conclusion without human review.',
    default => 'The available evidence does not establish whether the selected claims are true or false.',
};
$quickClaimScores = [];
foreach (($analysis['claims'] ?? []) as $analyzedClaim) {
    $quickClaimScores[trim((string) ($analyzedClaim['text'] ?? ''))] = (int) ($analyzedClaim['checkworthiness'] ?? 0);
}
$quickClaimCandidates = $claims;
usort($quickClaimCandidates, static function (array $left, array $right) use ($quickClaimScores): int {
    $leftScore = $quickClaimScores[trim((string) ($left['claim_text'] ?? ''))] ?? 0;
    $rightScore = $quickClaimScores[trim((string) ($right['claim_text'] ?? ''))] ?? 0;
    return ($rightScore <=> $leftScore) ?: ((int) ($left['position_index'] ?? 0) <=> (int) ($right['position_index'] ?? 0));
});
$flaggedClaims = array_values(array_filter($quickClaimCandidates, static function (array $claim) use ($evidenceByClaim): bool {
    return claim_evidence_signal($evidenceByClaim[(int) $claim['id']] ?? [])['class'] === 'contradicted';
}));
$quickClaimCandidates = array_values(array_unique(array_merge($flaggedClaims, $quickClaimCandidates), SORT_REGULAR));
$quickClaims = array_slice($quickClaimCandidates, 0, 3);
$directReviewCount = (int) ($trustEstimate['supporting_reviews'] ?? 0) + (int) ($trustEstimate['contradicting_reviews'] ?? 0);
$claimCount = count($claims);
$coveragePercent = $claimCount ? (int) round(((int) ($trustEstimate['covered_claims'] ?? 0) / $claimCount) * 100) : 0;
$directCheckedClaims = (int) ($trustEstimate['direct_supported_claims'] ?? 0) + (int) ($trustEstimate['direct_contradicted_claims'] ?? 0);
$directCheckPercent = $claimCount ? (int) round(($directCheckedClaims / $claimCount) * 100) : 0;
$uncheckedClaims = max(0, $claimCount - $directCheckedClaims);
$confidenceReason = $claimCount === 0
    ? 'Select factual claims before evaluating evidence coverage.'
    : ($directCheckedClaims === 0
        ? 'Confidence stays low because no selected claim has a qualifying direct check.'
        : ($uncheckedClaims > 0
            ? $uncheckedClaims . ' selected ' . ($uncheckedClaims === 1 ? 'claim still needs' : 'claims still need') . ' a direct check, so confidence is limited.'
            : 'Every selected claim has a direct check; source coverage and independent leads determine confidence.'));
$scanCount = (int) ($summary['sentences_scanned'] ?? count($sentences));
$flagPercent = $scanCount ? (int) round(((int) ($summary['sentences_with_flags'] ?? 0) / $scanCount) * 100) : 0;

app_header($submission['title'], 'reports');
?>
<div class="page-head">
    <div>
        <span class="eyebrow">Detailed content scan · Scanner <?= h($analysis['scanner_version'] ?? 'legacy') ?></span>
        <h1><?= h($submission['title']) ?></h1>
        <p><?= h(ucfirst($submission['input_type'])) ?> submission · <?= h(date('F j, Y', strtotime($submission['created_at']))) ?> · <?= count($sentences) ?> sentences analyzed</p>
    </div>
    <a class="btn btn-primary" href="/app/new.php">New Analysis</a>
</div>

<?php if ($evidenceNotice): ?><div class="notice evidence-success" role="status"><?= h($evidenceNotice) ?></div><?php endif; ?>
<?php if ($evidenceWarning): ?><div class="notice warning" role="status"><?= h($evidenceWarning) ?></div><?php endif; ?>
<?php if ($evidenceError): ?><div class="error-box" role="alert"><?= h($evidenceError) ?></div><?php endif; ?>

<section class="card quick-report quick-status-<?= h($quickStatus) ?>" aria-labelledby="quick-report-title">
    <div class="quick-report-head">
        <div>
            <span class="eyebrow">Report overview</span>
            <h2 id="quick-report-title"><?= h($quickStatusTitle) ?></h2>
            <p><?= h($quickStatusMessage) ?></p>
        </div>
        <span class="quick-status-badge"><?= h($contentAssessment['factual_status'] ?? 'Not factually verified') ?></span>
    </div>

    <div class="quick-report-stats" aria-label="Report summary">
        <div><span>Evidence estimate</span><strong><?= h((string) $trustEstimate['score']) ?>/100</strong><small>A review aid, not truth probability</small></div>
        <div><span>Estimate confidence</span><strong><?= h($trustEstimate['confidence']) ?></strong><small><?= h((string) $directCheckPercent) ?>% directly checked (<?= h((string) $directCheckedClaims) ?>/<?= h((string) $claimCount) ?>)</small></div>
        <div><span>Evidence coverage</span><strong><?= h((string) $coveragePercent) ?>%</strong><small><?= h((string) ($trustEstimate['covered_claims'] ?? 0)) ?> of <?= h((string) $claimCount) ?> claims have leads</small></div>
        <div><span>Review-signal rate</span><strong><?= h((string) $flagPercent) ?>%</strong><small><?= h((string) ($summary['sentences_with_flags'] ?? 0)) ?> of <?= h((string) $scanCount) ?> scanned sentences</small></div>
    </div>

    <details class="quick-score-reasons">
        <summary>Why this score and confidence?</summary>
        <p><?= h($confidenceReason) ?></p>
        <div class="quick-check-breakdown" aria-label="Selected claim check breakdown">
            <span><strong><?= h((string) ($trustEstimate['direct_supported_claims'] ?? 0)) ?></strong> with direct support</span>
            <span><strong><?= h((string) ($trustEstimate['direct_contradicted_claims'] ?? 0)) ?></strong> with a direct conflict</span>
            <span><strong><?= h((string) $uncheckedClaims) ?></strong> without a direct check</span>
        </div>
        <p>The estimate combines source transparency, lead coverage, source type, independent sources, and writing signals. Direct checks can change it; coverage limits can cap it.</p>
        <button class="quick-show-all" type="button" data-open-detailed-target="evidence-confidence">Show all score components</button>
    </details>

    <?php if ($quickClaims): ?>
        <div class="quick-claims">
            <div class="quick-section-head">
                <div><span class="eyebrow">Start here</span><h3>Claims that need review</h3></div>
                <button class="quick-show-all" type="button" data-open-detailed-target="selected-factual-claims">Show all <?= h((string) count($claims)) ?> claims</button>
            </div>
            <div class="quick-claim-list">
                <?php foreach ($quickClaims as $index => $claim): ?>
                    <?php $quickClaimEvidence = $evidenceByClaim[(int) $claim['id']] ?? []; $quickClaimSignal = claim_evidence_signal($quickClaimEvidence); ?>
                    <article>
                        <span class="quick-claim-number"><?= h((string) ($index + 1)) ?></span>
                        <div><strong><?= h($claim['claim_text']) ?></strong><small><?= h($claim['claim_type']) ?> &middot; <?= h($quickClaimEvidence ? count($quickClaimEvidence) . ' source' . (count($quickClaimEvidence) === 1 ? '' : 's') . ' to inspect' : 'No source saved yet') ?></small></div>
                        <span class="quick-claim-state quick-claim-state-<?= h($quickClaimSignal['class']) ?>"><?= h($quickClaimSignal['label']) ?></span>
                    </article>
                <?php endforeach; ?>
            </div>
        </div>
    <?php else: ?>
        <div class="quick-empty-state"><strong>No factual claims were selected.</strong><span>Review the scan and source details below, or analyze a new article.</span></div>
    <?php endif; ?>

    <div class="quick-report-actions">
        <?php if ($claims): ?>
            <?php if ($evidenceCount): ?>
                <button class="btn btn-primary" type="button" data-open-detailed-target="selected-factual-claims">Review claim evidence</button>
            <?php else: ?>
                <button class="btn btn-primary" type="submit" form="evidence-retrieval-form">Retrieve evidence</button>
            <?php endif; ?>
        <?php endif; ?>
        <a class="btn btn-secondary" href="#report-details">Explore report sections</a>
    </div>
    <p class="quick-report-note">A flag is a reason to inspect a source, not a final truth verdict. Open only the detailed sections you need below.</p>
</section>

<div class="full-detailed-analysis" id="report-details">
<div class="report-detail-intro"><span class="eyebrow">Explore the full analysis</span><h2>Choose what to inspect</h2><p>All original report details are here, organized by question. Each section opens independently.</p></div>
<details class="review-disclosure report-disclosure" id="evidence-confidence">
    <summary class="card"><span class="review-summary-copy"><span class="eyebrow">Evidence interpretation</span><span class="review-summary-title" role="heading" aria-level="2">What supports this assessment?</span><span class="review-summary-description">Language coverage, trust-estimate components, and direct review impact</span></span><span class="review-summary-action"><span class="review-toggle-show">Show details</span><span class="review-toggle-hide">Hide details</span><i aria-hidden="true"></i></span></summary>
<?php if ($languageAnalysis): ?>
<section class="card language-coverage-panel coverage-<?= h(strtolower((string) ($languageAnalysis['coverage'] ?? 'limited'))) ?>">
    <div class="language-coverage-main">
        <div class="language-code-badge" aria-hidden="true"><?= h(strtoupper((string) ($languageAnalysis['language_code'] ?? 'und'))) ?></div>
        <div>
            <span class="eyebrow">Language-aware scan</span>
            <h2><?= h($languageAnalysis['language_name'] ?? 'Undetermined') ?></h2>
            <p><?= h((string) round(((float) ($languageAnalysis['confidence'] ?? 0)) * 100)) ?>% detection confidence &middot; <strong><?= h($languageAnalysis['coverage'] ?? 'Limited') ?> analysis coverage</strong></p>
        </div>
        <span class="coverage-badge"><?= h($languageAnalysis['coverage'] ?? 'Limited') ?> coverage</span>
    </div>
    <div class="language-coverage-details">
        <div><strong>Included in this scan</strong><ul><?php foreach (($languageAnalysis['capabilities'] ?? []) as $item): ?><li><?= h($item) ?></li><?php endforeach; ?></ul></div>
        <div><strong>Language limitations</strong><ul><?php foreach (($languageAnalysis['limitations'] ?? []) as $item): ?><li><?= h($item) ?></li><?php endforeach; ?></ul></div>
    </div>
</section>
<?php endif; ?>

<section class="card trust-score-panel trust-status-<?= h($trustEstimate['status']) ?>">
    <div class="trust-score-main">
        <div class="trust-score-ring" style="--trust-score: <?= h((string) $trustEstimate['score']) ?>" role="img" aria-label="Evidence-based trust estimate <?= h((string) $trustEstimate['score']) ?> out of 100">
            <div><strong><?= h((string) $trustEstimate['score']) ?></strong><span>/100</span></div>
        </div>
        <div class="trust-score-copy">
            <span class="eyebrow">Evidence-based trust estimate · <?= h($trustEstimate['confidence']) ?> confidence</span>
            <h2><?= h($trustEstimate['label']) ?></h2>
            <p><?= h($trustEstimate['explanation']) ?></p>
            <div class="domain-tags"><?php foreach ($contentDomains as $domain): ?><span><?= h($domain) ?></span><?php endforeach; ?></div>
        </div>
    </div>
    <div class="trust-components">
        <?php foreach ($trustEstimate['components'] as $component): ?>
            <?php $componentPercent = $component['maximum'] > 0 ? ($component['value'] / $component['maximum']) * 100 : 0; ?>
            <div class="trust-component">
                <div><span><?= h($component['label']) ?></span><strong><?= h((string) $component['value']) ?>/<?= h((string) $component['maximum']) ?></strong></div>
                <div class="trust-component-track"><i style="width: <?= h(number_format($componentPercent, 1, '.', '')) ?>%"></i></div>
            </div>
        <?php endforeach; ?>
    </div>
    <div class="score-method-note">
        <strong><?= ($trustEstimate['calibration_source'] ?? 'rules') === 'calibrated_model' ? 'Validation-gated score calibration applied' : 'Transparent rule score applied' ?></strong>
        <span>
            <?= ($trustEstimate['calibration_source'] ?? 'rules') === 'calibrated_model'
                ? 'Model version ' . h((string) ($trustEstimate['calibration_version'] ?? 'unknown')) . ' adjusted the same visible evidence components; safety caps and direct-conflict rules still apply.'
                : 'No approved local score artifact was loaded, so the visible weighted components and safety caps produced this estimate.' ?>
        </span>
        <?php if (!empty($trustEstimate['calibration_contributions'])): ?>
            <details><summary>Show calibrated component contributions</summary><div class="score-contribution-list">
                <?php foreach ($trustEstimate['calibration_contributions'] as $feature => $contribution): ?>
                    <span><code><?= h(str_replace('_', ' ', (string) $feature)) ?></code><strong><?= (float) $contribution >= 0 ? '+' : '' ?><?= h(number_format((float) $contribution, 2)) ?></strong></span>
                <?php endforeach; ?>
            </div></details>
        <?php endif; ?>
    </div>
    <?php $googleChecks = $trustEstimate['google_fact_checks'] ?? []; $googleAdjustment = (int) ($trustEstimate['google_adjustment'] ?? 0); ?>
    <div class="google-score-impact impact-<?= $googleAdjustment < 0 ? 'negative' : ($googleAdjustment > 0 ? 'positive' : 'neutral') ?>">
        <div class="google-score-impact-head">
            <div><span class="eyebrow">Google-indexed published fact-checks</span><strong>Fact-check impact on trust score</strong></div>
            <span class="google-impact-points"><?= $googleAdjustment > 0 ? '+' : '' ?><?= h((string) $googleAdjustment) ?> points</span>
        </div>
        <?php if ($googleChecks): ?>
            <div class="google-match-list">
                <?php foreach ($googleChecks as $check): ?>
                    <article>
                        <div><strong><?= h($check['publisher'] ?? 'Fact-check publisher') ?></strong><span class="relationship-badge relationship-<?= h($check['relationship'] ?? 'context') ?>"><?= h(($check['relationship'] ?? '') === 'contradicts' ? 'Contradicting rating' : 'Supporting rating') ?></span></div>
                        <p>Published rating: <strong><?= h($check['rating'] ?? 'Not provided') ?></strong> &middot; Match relevance <?= h((string) ($check['relevance'] ?? 0)) ?>/100</p>
                        <?php if (!empty($check['url'])): ?><a href="<?= h($check['url']) ?>" target="_blank" rel="noopener noreferrer"><?= h($check['title'] ?? 'Open published fact-check') ?></a><?php endif; ?>
                    </article>
                <?php endforeach; ?>
            </div>
        <?php else: ?>
            <p class="google-no-impact">No sufficiently direct Google Fact Check match changed this score. Weak or topic-only matches remain visible as evidence leads but receive zero verdict points.</p>
        <?php endif; ?>
        <small>Google indexes reviews published by independent fact-checking organizations; Google is not issuing the rating. A review qualifies only when it has a published rating, directness, relevance of at least 65/100, and source-type quality of at least 75/100. Duplicate results from the same publisher for the same claim count once.</small>
    </div>
    <?php $registryChecks = $trustEstimate['registry_checks'] ?? []; $registryAdjustment = (int) ($trustEstimate['registry_adjustment'] ?? 0); ?>
    <?php if ($registryChecks): ?>
    <div class="google-score-impact registry-score-impact impact-<?= $registryAdjustment < 0 ? 'negative' : ($registryAdjustment > 0 ? 'positive' : 'neutral') ?>">
        <div class="google-score-impact-head">
            <div><span class="eyebrow">Official ClinicalTrials.gov cross-check</span><strong>Trial-record impact on trust score</strong></div>
            <span class="google-impact-points"><?= $registryAdjustment > 0 ? '+' : '' ?><?= h((string) $registryAdjustment) ?> points</span>
        </div>
        <div class="google-match-list">
            <?php foreach ($registryChecks as $check): ?>
                <article>
                    <div><strong><?= h($check['rating'] ?? 'Registry check') ?></strong><span class="relationship-badge relationship-<?= h($check['relationship'] ?? 'context') ?>"><?= h(($check['relationship'] ?? '') === 'contradicts' ? 'Registry mismatch' : 'Registry record found') ?></span></div>
                    <p><?= h($check['claim'] ?? '') ?></p>
                    <?php if (!empty($check['url'])): ?><a href="<?= h($check['url']) ?>" target="_blank" rel="noopener noreferrer"><?= h($check['title'] ?? 'Open ClinicalTrials.gov') ?></a><?php endif; ?>
                </article>
            <?php endforeach; ?>
        </div>
        <small>A found record confirms identifier and sponsor metadata only. It does not prove efficacy, safety, completion, publication, or accurate reporting. A missing result applies only to ClinicalTrials.gov and should be checked against other registries.</small>
    </div>
    <?php endif; ?>
    <div class="trust-score-foot">
        <span><?= h((string) $trustEstimate['covered_claims']) ?> of <?= h((string) $trustEstimate['claim_count']) ?> selected claims have relevant leads</span>
        <span><?= h((string) $trustEstimate['supporting_reviews']) ?> supporting · <?= h((string) $trustEstimate['contradicting_reviews']) ?> contradicting direct reviews</span>
        <strong>Not a guarantee of truth</strong>
    </div>
</section>
</details>

<details class="review-disclosure report-disclosure" id="source-and-scan">
    <summary class="card"><span class="review-summary-copy"><span class="eyebrow">Article context</span><span class="review-summary-title" role="heading" aria-level="2">What did the scanner notice?</span><span class="review-summary-description">Source information, extracted text quality, metrics, and review signals</span></span><span class="review-summary-action"><span class="review-toggle-show">Show details</span><span class="review-toggle-hide">Hide details</span><i aria-hidden="true"></i></span></summary>

<section class="card report-summary priority-<?= h(priority_class($summary['overall_review_priority'] ?? 'Low')) ?>">
    <div class="claim-meta">
        <span class="badge priority-badge priority-<?= h(priority_class($summary['overall_review_priority'] ?? 'Low')) ?>"><?= h($summary['overall_review_priority'] ?? 'Low') ?> review priority</span>
        <span class="muted"><?= h((string) ($summary['sentences_with_flags'] ?? 0)) ?> of <?= h((string) ($summary['sentences_scanned'] ?? 0)) ?> sentences contain configured review signals</span>
    </div>
    <h2>Detailed scan complete</h2>
    <p><?= h($summary['explanation'] ?? 'Review priority is not a truth score.') ?></p>
</section>

<?php if ($contentAssessment): ?>
<section class="content-warning warning-<?= h(strtolower($contentAssessment['warning_level'] ?? 'low')) ?>" role="status">
    <div class="content-warning-head">
        <div><span class="eyebrow"><?= h($contentAssessment['content_format'] ?? 'Content') ?> assessment</span><h2><?= h($contentAssessment['warning_title'] ?? 'Verification recommended') ?></h2></div>
        <span class="factual-status"><?= h($contentAssessment['factual_status'] ?? 'Not factually verified') ?></span>
    </div>
    <p><?= h($contentAssessment['warning_message'] ?? '') ?></p>
    <?php if (!empty($contentAssessment['detected_tactics'])): ?>
        <div class="tactic-list"><strong>Detected review signals:</strong><?php foreach ($contentAssessment['detected_tactics'] as $tactic): ?><span><?= h($tactic) ?></span><?php endforeach; ?></div>
    <?php endif; ?>
    <div class="recommended-action"><strong>Recommended:</strong> <?= h($contentAssessment['recommended_action'] ?? '') ?></div>
</section>
<?php endif; ?>

<div class="notice warning"><strong>Important:</strong> Highlighted wording deserves closer review, but it is not automatically false. Factual claims still require evidence from relevant original sources.</div>

<?php if ($extraction): ?>
<section class="card extraction-report">
    <div><span class="eyebrow">Extraction details</span><h2><?= h($extraction['filename'] ?? 'Uploaded file') ?></h2><p><?= h($extraction['extraction_method'] ?? '') ?><?php if (!empty($extraction['page_count'])): ?> · <?= h((string) $extraction['page_count']) ?> pages<?php endif; ?></p></div>
    <?php if (isset($extraction['ocr_confidence'])): ?><div class="ocr-score"><strong><?= h((string) $extraction['ocr_confidence']) ?>%</strong><span>OCR confidence</span></div><?php endif; ?>
</section>
<?php if (!empty($extraction['source_url'])): ?>
<section class="card article-source-card">
    <div class="article-source-grid">
        <div><span>Publisher</span><strong><?= h($extraction['publisher'] ?? 'Not identified') ?></strong></div>
        <div><span>Author</span><strong><?= h($extraction['author'] ?? 'Not identified') ?></strong></div>
        <div><span>Publication date</span><strong><?= h($extraction['publication_date'] ?? 'Not identified') ?></strong></div>
        <div><span>Original domain</span><strong><?= h((string) parse_url($extraction['source_url'], PHP_URL_HOST)) ?></strong></div>
    </div>
    <a class="btn btn-secondary" href="<?= h($extraction['source_url']) ?>" target="_blank" rel="noopener noreferrer">Open Original Article</a>
    <?php if (!empty($extraction['archive_url'])): ?>
        <div class="source-archive-note"><strong>Archived copy</strong><span>Captured <?= h($extraction['archive_timestamp'] ?? 'at an unknown date') ?>. A snapshot helps check source history; it does not verify the article's claims.</span><a href="<?= h($extraction['archive_url']) ?>" target="_blank" rel="noopener noreferrer">Open Wayback copy</a></div>
    <?php endif; ?>
</section>
<?php endif; ?>
<?php endif; ?>

<section class="metric-grid">
    <div class="card metric-card"><strong><?= h((string) ($metrics['word_count'] ?? 0)) ?></strong><span>Words</span></div>
    <div class="card metric-card"><strong><?= h((string) ($metrics['sentence_count'] ?? 0)) ?></strong><span>Sentences</span></div>
    <div class="card metric-card"><strong><?= h((string) ($metrics['average_sentence_words'] ?? 0)) ?></strong><span>Words per sentence</span></div>
    <div class="card metric-card"><strong><?= h((string) ($metrics['estimated_grade_level'] ?? 0)) ?></strong><span>Estimated grade</span></div>
    <div class="card metric-card"><strong><?= h((string) ($metrics['numeric_expression_count'] ?? 0)) ?></strong><span>Numeric expressions</span></div>
    <div class="card metric-card"><strong><?= h((string) ($metrics['attribution_count'] ?? 0)) ?></strong><span>Explicit attributions</span></div>
</section>

<?php if ($categories): ?>
<section class="card panel report-section">
    <div class="panel-head"><div><span class="eyebrow">Signal distribution</span><h2>What the scanner found</h2></div></div>
    <div class="category-grid">
        <?php foreach ($categories as $category => $count): ?>
            <div class="category-item"><span><?= h($category) ?></span><strong><?= h((string) $count) ?></strong></div>
        <?php endforeach; ?>
    </div>
</section>
<?php endif; ?>
</details>

<section class="report-section">
    <details class="review-disclosure">
        <summary class="card">
            <span class="review-summary-copy">
                <span class="eyebrow">Complete sentence scan</span>
                <span class="review-summary-title" role="heading" aria-level="2">Highlighted content review</span>
                <span class="review-summary-description"><?= h((string) count($sentences)) ?> substantive sentences analyzed &middot; <?= h((string) ($summary['sentences_with_flags'] ?? 0)) ?> contain review signals<?php if (!empty($analysis['skipped_sentences'])): ?> &middot; <?= h((string) count($analysis['skipped_sentences'])) ?> boilerplate skipped<?php endif; ?></span>
            </span>
            <span class="review-summary-action">
                <span class="review-toggle-show">Show all <?= h((string) count($sentences)) ?> sentences</span>
                <span class="review-toggle-hide">Hide sentence review</span>
                <i aria-hidden="true"></i>
            </span>
        </summary>
        <p class="muted review-disclosure-note">Every substantive sentence is shown, even when no concern was detected. Only unmistakable greetings, navigation text, and boilerplate are excluded. Highlighted wording is not proof of falsehood.</p>
        <?php if (!empty($analysis['skipped_sentences'])): ?>
            <details class="skipped-sentences"><summary>Show <?= h((string) count($analysis['skipped_sentences'])) ?> excluded boilerplate lines</summary><ul><?php foreach ($analysis['skipped_sentences'] as $skipped): ?><li><?= h($skipped) ?></li><?php endforeach; ?></ul></details>
        <?php endif; ?>
        <div class="sentence-list">
        <?php foreach ($sentences as $sentence): ?>
            <?php $priority = priority_class($sentence['review_priority'] ?? 'Low'); ?>
            <article class="card sentence-card sentence-<?= h($priority) ?>">
                <div class="sentence-head">
                    <div><span class="eyebrow">Sentence <?= h((string) (($sentence['index'] ?? 0) + 1)) ?></span><span class="badge badge-<?= h(strtolower(str_replace(' ', '-', $sentence['claim_type'] ?? 'general statement'))) ?>"><?= h($sentence['claim_type'] ?? 'General statement') ?></span></div>
                    <div class="sentence-scores"><span>Checkworthiness <strong><?= h((string) ($sentence['checkworthiness'] ?? 0)) ?></strong></span><span class="priority-text-<?= h($priority) ?>"><?= h($sentence['review_priority'] ?? 'Low') ?> priority</span></div>
                </div>
                <p class="highlighted-sentence"><?= render_highlighted_sentence($sentence) ?></p>

                <?php $sentenceEmotion = $sentence['emotional_analysis'] ?? null; ?>
                <?php if (!empty($sentenceEmotion['detected'])): ?>
                    <div class="emotion-context">
                        <div class="emotion-context-head"><strong>Contextual emotion analysis</strong><span><?= h($sentenceEmotion['dominant_emotion'] ?? 'Detected') ?> &middot; <?= h((string) ($sentenceEmotion['intensity_score'] ?? 0)) ?>/100 intensity</span></div>
                        <div class="emotion-context-tags">
                            <span>Voice: <strong><?= h($sentenceEmotion['voice'] ?? 'Unclear') ?></strong></span>
                            <?php if (!empty($sentenceEmotion['target'])): ?><span>Likely target: <strong><?= h($sentenceEmotion['target']) ?></strong></span><?php endif; ?>
                        </div>
                        <p><?= h($sentenceEmotion['explanation'] ?? '') ?></p>
                    </div>
                <?php endif; ?>

                <?php if (!empty($sentence['flags'])): ?>
                    <div class="flag-list">
                        <?php foreach ($sentence['flags'] as $flag): ?>
                            <div class="flag-item flag-<?= h($flag['severity'] ?? 'low') ?>">
                                <div class="flag-title"><span class="severity-dot"></span><strong><?= h($flag['label'] ?? 'Review signal') ?></strong><span><?= h($flag['category'] ?? '') ?></span></div>
                                <p><?= h($flag['explanation'] ?? '') ?></p>
                                <div class="review-question"><strong>Ask:</strong> <?= h($flag['review_question'] ?? '') ?></div>
                                <?php if (!empty($flag['spans'])): ?><div class="matched-phrases"><strong>Matched wording:</strong> <?= h(implode(', ', array_map(static fn(array $span): string => '“' . ($span['text'] ?? '') . '”', $flag['spans']))) ?></div><?php endif; ?>
                            </div>
                        <?php endforeach; ?>
                    </div>
                <?php else: ?>
                    <div class="no-flags">No configured reliability or rhetoric concern was detected in this sentence. This is not proof that the sentence is accurate.</div>
                <?php endif; ?>

                <?php if (!empty($sentence['missing_context'])): ?>
                    <div class="context-questions"><strong>Missing-context questions</strong><ul><?php foreach ($sentence['missing_context'] as $question): ?><li><?= h($question) ?></li><?php endforeach; ?></ul></div>
                <?php endif; ?>
                <?php if (!empty($sentence['positive_signals'])): ?>
                    <div class="positive-signals"><strong>Helpful transparency signals</strong><ul><?php foreach ($sentence['positive_signals'] as $signal): ?><li><?= h($signal) ?></li><?php endforeach; ?></ul></div>
                <?php endif; ?>

                <div class="verification-blueprint">
                    <div class="verification-blueprint-head"><strong>How this sentence should be checked</strong><span>Structured verification plan</span></div>
                    <?php $elements = array_filter($sentence['claim_elements'] ?? [], static fn(array $values): bool => !empty($values)); ?>
                    <?php if ($elements): ?>
                        <div class="claim-element-grid">
                            <?php foreach ($elements as $elementLabel => $values): ?>
                                <div><span><?= h(ucwords(str_replace('_', ' ', $elementLabel))) ?></span><strong><?= h(implode(' · ', $values)) ?></strong></div>
                            <?php endforeach; ?>
                        </div>
                    <?php endif; ?>
                    <div class="verification-columns">
                        <div><strong>Verification steps</strong><ol><?php foreach (($sentence['verification_steps'] ?? []) as $step): ?><li><?= h($step) ?></li><?php endforeach; ?></ol></div>
                        <div><strong>Evidence needed</strong><ul><?php foreach (($sentence['evidence_needed'] ?? []) as $need): ?><li><?= h($need) ?></li><?php endforeach; ?></ul></div>
                        <?php if (!empty($sentence['reasoning_checks'])): ?><div><strong>Reasoning checks</strong><ul><?php foreach ($sentence['reasoning_checks'] as $check): ?><li><?= h($check) ?></li><?php endforeach; ?></ul></div><?php endif; ?>
                    </div>
                </div>
            </article>
        <?php endforeach; ?>
        </div>
    </details>
</section>

<section class="report-section">
    <details class="review-disclosure report-disclosure" id="evidence-workspace">
        <summary class="card"><span class="review-summary-copy"><span class="eyebrow">Claim verification</span><span class="review-summary-title" role="heading" aria-level="2">Which claims have source leads?</span><span class="review-summary-description"><?= h((string) count($claims)) ?> selected claims · <?= h((string) $evidenceCount) ?> saved leads</span></span><span class="review-summary-action"><span class="review-toggle-show">Show details</span><span class="review-toggle-hide">Hide details</span><i aria-hidden="true"></i></span></summary>
    <?php if ($claims): ?>
        <div class="card evidence-retrieval-panel">
            <div><span class="eyebrow">Multi-source evidence workspace</span><h2>Retrieve possible source evidence</h2><p>Searches Wikipedia, Crossref, Europe PMC, and ClinicalTrials.gov when relevant. Google ClaimReview and OpenAlex are searched when configured. GDELT public-web discovery can add recent news context only after both model relevance and existing-API corroboration gates pass.</p><small>Registry checks verify identifiers and listed organizations—not treatment effectiveness. Scraped pages are always context, never automatic proof.</small>
                <div class="public-web-status public-web-status-<?= h($publicWebState) ?>">
                    <span class="public-web-status-icon" aria-hidden="true"><?= $publicWebState === 'ready' ? '&#10003;' : ($publicWebState === 'locked' ? '&#128274;' : '&#9432;') ?></span>
                    <div>
                        <strong><?= match ($publicWebState) {
                            'ready' => 'Gated public-web discovery is ready',
                            'locked' => 'Public-web discovery is locked',
                            'disabled' => 'Public-web discovery is disabled',
                            default => 'Public-web discovery status unavailable',
                        } ?></strong>
                        <span><?= match ($publicWebState) {
                            'ready' => 'Up to ' . h((string) ($publicWebStatus['maximum_pages_per_claim'] ?? 2)) . ' pages may be screened per claim; ' . h((string) $publicWebEvidenceCount) . ' gated web lead' . ($publicWebEvidenceCount === 1 ? '' : 's') . ' currently saved.',
                            'locked' => 'Train and promote a validation-gated evidence model to enable scraping. Existing APIs continue to work normally.',
                            'disabled' => 'Set ENABLE_PUBLIC_WEB_DISCOVERY=true to allow gated discovery after a model is promoted.',
                            default => 'The analysis service did not return model status. Scraping will not be represented as active.',
                        } ?></span>
                    </div>
                </div>
            </div>
            <form method="post" action="/app/evidence.php" id="evidence-retrieval-form">
                <input type="hidden" name="csrf_token" value="<?= h(csrf_token()) ?>">
                <input type="hidden" name="submission_id" value="<?= h((string) $id) ?>">
                <button class="btn btn-primary" type="submit"><?= $evidenceCount ? 'Refresh evidence' : 'Retrieve evidence' ?></button>
                <?php if ($evidenceCount): ?><a class="btn btn-secondary view-evidence-link" href="#selected-factual-claims">View saved evidence</a><?php endif; ?>
                <?php if ($evidenceCount): ?><span><?= h((string) $evidenceCount) ?> saved leads</span><?php endif; ?>
            </form>
        </div>
        <details class="review-disclosure claim-disclosure" id="selected-factual-claims">
            <summary class="card">
                <span class="review-summary-copy">
                    <span class="eyebrow">Verification queue</span>
                    <span class="review-summary-title" role="heading" aria-level="2">Selected factual claims</span>
                    <span class="review-summary-description"><?= h((string) count($claims)) ?> claims selected &middot; <?= h((string) $evidenceCount) ?> evidence leads saved</span>
                </span>
                <span class="review-summary-action">
                    <span class="review-toggle-show">Show all <?= h((string) count($claims)) ?> claims</span>
                    <span class="review-toggle-hide">Hide factual claims</span>
                    <i aria-hidden="true"></i>
                </span>
            </summary>
            <p class="muted review-disclosure-note">These candidate claims are queued for external verification. Their presence here does not mean they are true or false.</p>
            <div class="claim-disclosure-list">
                <?php foreach ($claims as $index => $claim): ?>
                    <?php
                        $claimEvidence = $evidenceByClaim[(int) $claim['id']] ?? [];
                        $publicWebEvidence = array_values(array_filter($claimEvidence, static fn(array $item): bool => ($item['source_type'] ?? '') === 'Public web article'));
                        $structuredEvidence = array_values(array_filter($claimEvidence, static fn(array $item): bool => ($item['source_type'] ?? '') !== 'Public web article'));
                    ?>
                    <article class="card claim-report">
                        <div class="claim-meta"><span class="eyebrow">Claim <?= $index + 1 ?></span><span class="badge badge-insufficient"><?= h($claim['assessment']) ?></span></div>
                        <h3><?= h($claim['claim_text']) ?></h3>
                        <p class="muted"><strong>Claim type:</strong> <?= h($claim['claim_type']) ?></p>
                        <?php if (!$claimEvidence): ?>
                            <div class="empty-evidence"><strong>No evidence leads saved yet.</strong><br><?= h($claim['explanation']) ?></div>
                        <?php else: ?>
                            <?php if ($structuredEvidence): ?>
                                <div class="evidence-group-label"><span>Structured and indexed providers</span><strong><?= h((string) count($structuredEvidence)) ?> lead<?= count($structuredEvidence) === 1 ? '' : 's' ?></strong></div>
                                <div class="evidence-result-list"><?php foreach ($structuredEvidence as $evidence) $renderEvidenceResult($evidence); ?></div>
                            <?php endif; ?>
                            <?php if ($publicWebEvidence): ?>
                                <details class="public-web-disclosure">
                                    <summary><span><small>Gated public-web context</small><strong><?= h((string) count($publicWebEvidence)) ?> scraped page<?= count($publicWebEvidence) === 1 ? '' : 's' ?></strong></span><span class="public-web-toggle"><i aria-hidden="true"></i> Show verification details</span></summary>
                                    <div class="public-web-context-warning"><strong>Context only—not proof.</strong> Each page passed model relevance and independent API corroboration gates. Those checks do not prove the page is accurate or independent.</div>
                                    <div class="evidence-result-list"><?php foreach ($publicWebEvidence as $evidence) $renderEvidenceResult($evidence, true); ?></div>
                                </details>
                            <?php endif; ?>
                        <?php endif; ?>
                    </article>
                <?php endforeach; ?>
            </div>
        </details>
    <?php else: ?>
        <div class="card panel empty-claim-queue"><span class="eyebrow">Verification queue</span><h2>Selected factual claims</h2><p class="muted">No claims were selected for external verification.</p></div>
    <?php endif; ?>
    </details>
</section>

<div class="analysis-loading-screen" id="evidence-loading-screen" hidden aria-hidden="true">
    <div class="analysis-loading-backdrop"></div>
    <section class="analysis-loading-card" role="dialog" aria-modal="true" aria-labelledby="evidence-loading-title" aria-describedby="evidence-loading-description" tabindex="-1">
        <div class="analysis-loader-mark" aria-hidden="true"><span class="analysis-loader-orbit orbit-one"></span><span class="analysis-loader-orbit orbit-two"></span><strong>V</strong></div>
        <div class="analysis-loading-copy">
            <span class="eyebrow" id="evidence-loading-kicker">Evidence retrieval in progress</span>
            <h2 id="evidence-loading-title" aria-live="polite" aria-atomic="true">Preparing factual claims</h2>
            <p id="evidence-loading-description">Keep this page open while VeriLens searches and screens possible evidence leads.</p>
        </div>
        <div class="analysis-progress" role="progressbar" aria-label="Evidence retrieval progress"><span id="evidence-progress-bar"></span></div>
        <ol class="analysis-stage-list" aria-label="Evidence retrieval stages">
            <li class="active" data-evidence-stage="0"><i></i><span><strong>Prepare search queries</strong><small>Resolve article subjects, entities, and context</small></span></li>
            <li data-evidence-stage="1"><i></i><span><strong>Search available providers</strong><small>Check fact-check, reference, and research indexes</small></span></li>
            <li data-evidence-stage="2"><i></i><span><strong>Screen relevance</strong><small>Reject unrelated people, products, topics, and generic matches</small></span></li>
            <li data-evidence-stage="3"><i></i><span><strong>Save evidence leads</strong><small>Store relevant context with source limitations</small></span></li>
        </ol>
        <div class="analysis-loading-foot">
            <button class="analysis-sound-toggle" id="evidence-sound-toggle" type="button" aria-pressed="true"><span aria-hidden="true">&#9835;</span><strong>Completion sound on</strong></button>
            <small>Free providers can respond slowly. No result is better than an unrelated result.</small>
        </div>
        <button class="btn btn-secondary analysis-retry" id="evidence-retry" type="button" hidden>Return to report</button>
    </section>
</div>

<details class="review-disclosure report-disclosure" id="communication-profile">
    <summary class="card"><span class="review-summary-copy"><span class="eyebrow">Writing signals</span><span class="review-summary-title" role="heading" aria-level="2">How is the message presented?</span><span class="review-summary-description">Tone, persuasion, certainty, and sensationalism — separate from truth</span></span><span class="review-summary-action"><span class="review-toggle-show">Show details</span><span class="review-toggle-hide">Hide details</span><i aria-hidden="true"></i></span></summary>
<section class="card panel report-section">
    <div class="panel-head"><div><span class="eyebrow">Separate from factual verification</span><h2>Communication profile</h2></div></div>
    <div class="notice warning">Communication characteristics describe how the content is written. They do not determine whether its factual claims are true.</div>
    <div class="communication-dashboard">
        <article class="communication-card message-card">
            <span class="chart-kicker">Content summary</span>
            <h3>Main message</h3>
            <p><?= h($communication['main_message'] ?? 'Unavailable') ?></p>
            <?php if ($understanding): ?>
                <div class="understanding-strip">
                    <div><span>Likely purpose</span><strong><?= h($understanding['likely_purpose'] ?? 'Unclear') ?></strong><small><?= h($understanding['purpose_confidence'] ?? 'Low') ?> confidence</small></div>
                    <div><span>Author stance</span><strong><?= h($understanding['author_stance'] ?? 'Unclear') ?></strong><small><?= h($understanding['stance_target'] ?? 'Target not identified') ?></small></div>
                    <div><span>Topic keywords</span><strong><?= h(implode(' · ', array_slice($understanding['topic_keywords'] ?? [], 0, 5)) ?: 'Not identified') ?></strong><small>Repeated prominent terms</small></div>
                </div>
                <p class="understanding-note"><?= h($understanding['explanation'] ?? '') ?></p>
            <?php endif; ?>
        </article>

        <article class="communication-card style-card">
            <div class="chart-heading"><div><span class="chart-kicker">Classification</span><h3>Estimated writing style</h3></div><strong><?= h($writingStyle) ?></strong></div>
            <div class="style-track" role="img" aria-label="Estimated writing style: <?= h($writingStyle) ?>">
                <?php foreach ($styleOptions as $styleOption): ?>
                    <div class="style-stop<?= $writingStyle === $styleOption ? ' active' : '' ?>">
                        <span class="style-dot" aria-hidden="true"></span>
                        <small><?= h(str_replace([' or expository', '-oriented', ' or argumentative'], '', $styleOption)) ?></small>
                    </div>
                <?php endforeach; ?>
            </div>
            <p class="chart-caption">A categorical estimate, not a quality or accuracy score.</p>
        </article>

        <article class="communication-card tone-card">
            <div class="chart-heading"><div><span class="chart-kicker">Detected markers</span><h3>Estimated tone</h3></div><strong><?= h((string) count($tones)) ?> detected</strong></div>
            <div class="tone-track" role="img" aria-label="Estimated tones: <?= h(implode(', ', $tones) ?: 'None detected') ?>">
                <?php foreach ($toneOptions as $toneOption): ?>
                    <?php $toneActive = in_array($toneOption, $tones, true); ?>
                    <div class="tone-marker<?= $toneActive ? ' active' : '' ?>">
                        <span aria-hidden="true"><?= $toneActive ? '&#10003;' : '&ndash;' ?></span>
                        <small><?= h(str_replace(' or informational', '', $toneOption)) ?></small>
                    </div>
                <?php endforeach; ?>
            </div>
            <p class="chart-caption">Filled markers are detected labels; they are not percentages.</p>
        </article>

        <?php if ($stanceAudit): ?>
        <article class="communication-card stance-audit-card risk-<?= h(strtolower((string) ($stanceAudit['risk_level'] ?? 'low'))) ?>">
            <div class="chart-heading"><div><span class="chart-kicker">All-topic stance auditor</span><h3>Journalistic-neutrality risk</h3></div><strong><?= h((string) ($stanceAudit['neutrality_risk_score'] ?? 0)) ?>/100 · <?= h($stanceAudit['risk_level'] ?? 'Low') ?></strong></div>
            <div class="audit-meter" style="--audit-score: <?= h((string) ($stanceAudit['neutrality_risk_score'] ?? 0)) ?>"><i></i></div>
            <strong class="audit-presentation"><?= h($stanceAudit['presentation'] ?? 'No strong neutrality concern detected') ?></strong>
            <p><?= h($stanceAudit['explanation'] ?? '') ?></p>
            <?php if (!empty($stanceAudit['signals'])): ?><ul class="audit-signal-list"><?php foreach ($stanceAudit['signals'] as $signal): ?><li><?= h($signal) ?></li><?php endforeach; ?></ul><?php endif; ?>
            <p class="chart-caption">Formal formatting and restrained language are never counted as factual proof.</p>
        </article>
        <?php endif; ?>

        <article class="communication-card sensationalism-card risk-<?= h(strtolower($sensationalismLevel)) ?>">
            <div class="chart-heading"><div><span class="chart-kicker">Viral and marketing language</span><h3>Sensationalism score</h3></div><strong><?= h((string) $sensationalismScore) ?>/100 · <?= h($sensationalismLevel) ?></strong></div>
            <div class="sensationalism-gauge" style="--sensationalism-score: <?= h((string) $sensationalismScore) ?>" role="img" aria-label="Sensationalism score <?= h((string) $sensationalismScore) ?> out of 100"><i></i><span></span></div>
            <?php $sensationalSignals = $communication['sensationalism_signals'] ?? []; ?>
            <p><?= h($sensationalSignals ? implode(' · ', $sensationalSignals) : 'No configured viral, hyperbolic, pseudo-scientific, or supply-panic cue was detected.') ?></p>
            <p class="chart-caption">This measures presentation pressure, not whether the underlying statement is true.</p>
        </article>

        <article class="communication-card signal-card">
            <div class="chart-heading"><div><span class="chart-kicker">Distribution</span><h3>Signal categories</h3></div><strong><?= h((string) $signalTotal) ?> total</strong></div>
            <div class="signal-visual">
                <div class="donut-chart" style="<?= h($signalChartStyle) ?>" role="img" aria-label="<?= h($signalTotal > 0 ? 'Distribution of ' . $signalTotal . ' detected communication signals' : 'No communication signals detected') ?>">
                    <div><strong><?= h((string) $signalTotal) ?></strong><span>signals</span></div>
                </div>
                <div class="signal-legend">
                    <?php if (!$categories): ?><p class="chart-caption">No configured communication signals detected.</p><?php endif; ?>
                    <?php foreach ($categories as $category => $count): ?>
                        <?php $signalIndex = array_search($category, array_keys($categories), true); ?>
                        <div class="legend-row">
                            <span class="legend-color" style="background: <?= h($signalPalette[$signalIndex % count($signalPalette)]) ?>"></span>
                            <span><?= h($category) ?></span>
                            <strong><?= h((string) $count) ?></strong>
                            <div class="legend-bar"><i style="width: <?= h($signalTotal > 0 ? number_format(((int) $count / $signalTotal) * 100, 2, '.', '') : '0') ?>%; background: <?= h($signalPalette[$signalIndex % count($signalPalette)]) ?>"></i></div>
                        </div>
                    <?php endforeach; ?>
                </div>
            </div>
        </article>

        <article class="communication-card language-card">
            <div class="chart-heading"><div><span class="chart-kicker">Word balance</span><h3>Certainty and uncertainty language</h3></div><strong><?= h((string) $languageTotal) ?> terms</strong></div>
            <div class="language-balance" role="img" aria-label="<?= h(count($certaintyTerms) . ' certainty terms and ' . count($uncertaintyTerms) . ' uncertainty terms') ?>">
                <?php if ($languageTotal > 0): ?>
                    <span class="certainty-segment" style="width: <?= h(number_format($certaintyShare, 2, '.', '')) ?>%"></span>
                    <span class="uncertainty-segment" style="width: <?= h(number_format(100 - $certaintyShare, 2, '.', '')) ?>%"></span>
                <?php else: ?>
                    <span class="neutral-segment"></span>
                <?php endif; ?>
            </div>
            <div class="language-columns">
                <div><span><i class="language-key certainty-key"></i>Certainty <strong><?= h((string) count($certaintyTerms)) ?></strong></span><p><?= h(implode(', ', $certaintyTerms) ?: 'None detected') ?></p></div>
                <div><span><i class="language-key uncertainty-key"></i>Uncertainty <strong><?= h((string) count($uncertaintyTerms)) ?></strong></span><p><?= h(implode(', ', $uncertaintyTerms) ?: 'None detected') ?></p></div>
            </div>
        </article>
    </div>
</section>
</details>

<details class="review-disclosure report-disclosure" id="submitted-content">
    <summary class="card"><span class="review-summary-copy"><span class="eyebrow">Original input</span><span class="review-summary-title" role="heading" aria-level="2">What content was analyzed?</span><span class="review-summary-description">Read the complete submitted text</span></span><span class="review-summary-action"><span class="review-toggle-show">Show details</span><span class="review-toggle-hide">Hide details</span><i aria-hidden="true"></i></span></summary>
<section class="card panel report-section">
    <div class="panel-head"><div><span class="eyebrow">Approved extraction</span><h2>Submitted content</h2></div></div>
    <p class="submitted-text"><?= h($submission['approved_text']) ?></p>
</section>
</details>

<details class="review-disclosure report-disclosure" id="report-methodology">
    <summary class="card"><span class="review-summary-copy"><span class="eyebrow">Limits and method</span><span class="review-summary-title" role="heading" aria-level="2">How should I interpret this?</span><span class="review-summary-description">What the scanner can and cannot establish</span></span><span class="review-summary-action"><span class="review-toggle-show">Show details</span><span class="review-toggle-hide">Hide details</span><i aria-hidden="true"></i></span></summary>
<section class="methodology-note">
    <strong>How to interpret this report</strong>
    <p>The scanner first detects the document language, then applies the available analysis layers, including an all-topic journalistic-neutrality audit, specialized health-claim checks, and sensationalism checks. It uses transparent pattern rules, document measurements, claim decomposition, and retrieved-source metadata. Clinical registry records verify identifiers and organizations only. The trust estimate is a review aid, not a probability or guarantee, and a human should inspect original evidence before drawing a conclusion.</p>
</section>
</details>
</div>
<script>
(() => {
    const form = document.getElementById('evidence-retrieval-form');
    if (!form) return;
    const screen = document.getElementById('evidence-loading-screen');
    const card = screen.querySelector('.analysis-loading-card');
    const kicker = document.getElementById('evidence-loading-kicker');
    const title = document.getElementById('evidence-loading-title');
    const description = document.getElementById('evidence-loading-description');
    const progress = document.getElementById('evidence-progress-bar');
    const stages = Array.from(screen.querySelectorAll('[data-evidence-stage]'));
    const soundToggle = document.getElementById('evidence-sound-toggle');
    const retry = document.getElementById('evidence-retry');
    // Form-associated controls include the overview action outside this form.
    const submitButtons = Array.from(form.elements).filter(element => element.type === 'submit');
    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    let audioContext = null;
    let soundEnabled = true;
    try { soundEnabled = localStorage.getItem('verilens_completion_sound') !== 'off'; } catch (_) {}
    let running = false;
    let returnFocus = null;

    const updateSound = () => {
        soundToggle.setAttribute('aria-pressed', soundEnabled ? 'true' : 'false');
        soundToggle.querySelector('strong').textContent = soundEnabled ? 'Completion sound on' : 'Completion sound off';
    };
    updateSound();
    soundToggle.addEventListener('click', () => {
        soundEnabled = !soundEnabled;
        try { localStorage.setItem('verilens_completion_sound', soundEnabled ? 'on' : 'off'); } catch (_) {}
        if (soundEnabled && !audioContext && AudioContextClass) {
            audioContext = new AudioContextClass();
            audioContext.resume().catch(() => {});
        }
        updateSound();
    });

    const setStage = index => {
        const titles = ['Preparing factual claims', 'Searching available providers', 'Screening evidence relevance', 'Saving relevant leads'];
        stages.forEach((item, itemIndex) => {
            item.classList.toggle('active', itemIndex === index);
            item.classList.toggle('complete', itemIndex < index);
        });
        title.textContent = titles[index] || titles[0];
        progress.style.width = `${Math.min(88, 12 + index * 24)}%`;
    };

    // Keep keyboard navigation in the dialog while a request is pending.
    screen.addEventListener('keydown', event => {
        if (event.key !== 'Tab') return;
        const controls = Array.from(card.querySelectorAll('button:not([disabled])')).filter(button => !button.hidden);
        const first = controls[0];
        const last = controls[controls.length - 1];
        if (event.shiftKey && (document.activeElement === first || document.activeElement === card)) {
            event.preventDefault();
            last?.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
            event.preventDefault();
            first?.focus();
        }
    });

    const chime = () => {
        if (!soundEnabled || !audioContext) return;
        const start = audioContext.currentTime;
        [[523.25, 0], [659.25, .12], [783.99, .24]].forEach(([frequency, delay], index) => {
            const oscillator = audioContext.createOscillator();
            const gain = audioContext.createGain();
            oscillator.type = 'sine';
            oscillator.frequency.setValueAtTime(frequency, start + delay);
            gain.gain.setValueAtTime(.0001, start + delay);
            gain.gain.exponentialRampToValueAtTime(index === 2 ? .12 : .08, start + delay + .025);
            gain.gain.exponentialRampToValueAtTime(.0001, start + delay + .28);
            oscillator.connect(gain).connect(audioContext.destination);
            oscillator.start(start + delay);
            oscillator.stop(start + delay + .3);
        });
    };

    retry.addEventListener('click', () => {
        screen.hidden = true;
        screen.setAttribute('aria-hidden', 'true');
        document.body.classList.remove('analysis-is-loading');
        card.classList.remove('error');
        retry.hidden = true;
        submitButtons.forEach(button => { button.disabled = false; });
        running = false;
        returnFocus?.focus();
    });

    form.addEventListener('submit', async event => {
        event.preventDefault();
        if (running) return;
        running = true;
        returnFocus = event.submitter || document.activeElement;
        if (soundEnabled && AudioContextClass) {
            try {
                audioContext ||= new AudioContextClass();
                audioContext.resume().catch(() => {});
            } catch (_) { audioContext = null; }
        }
        card.classList.remove('error', 'complete');
        kicker.textContent = 'Evidence retrieval in progress';
        description.textContent = 'Searching and screening sources for the selected claims. This can take a few minutes; results are saved when the search finishes.';
        retry.hidden = true;
        screen.hidden = false;
        screen.setAttribute('aria-hidden', 'false');
        document.body.classList.add('analysis-is-loading');
        submitButtons.forEach(button => { button.disabled = true; });
        // The endpoint returns once the whole batch finishes. Do not present
        // elapsed-time guesses as completed backend stages or a real percentage.
        setStage(1);
        progress.parentElement.classList.add('is-indeterminate');
        progress.parentElement.removeAttribute('aria-valuenow');
        card.focus();
        try {
            const response = await fetch(form.action, {
                method: 'POST',
                body: new FormData(form),
                credentials: 'same-origin',
                headers: { 'X-VeriLens-Async': '1', 'Accept': 'application/json' },
            });
            const contentType = response.headers.get('content-type') || '';
            if (!contentType.includes('application/json')) throw new Error('The server returned an unexpected response. Return to the report and check whether results were saved before retrying.');
            const payload = await response.json();
            if (!response.ok || !payload || payload.ok !== true) throw new Error(payload?.message || 'Evidence retrieval could not finish.');
            const destination = new URL(payload.redirect || window.location.href, window.location.href);
            if (destination.origin !== window.location.origin) throw new Error('The search finished, but the report link was invalid. Return to the report and refresh it.');
            stages.forEach(item => {
                item.classList.remove('active');
                item.classList.add('complete');
            });
            card.classList.add('complete');
            kicker.textContent = 'Evidence search complete';
            title.textContent = 'Evidence results are ready';
            description.textContent = 'Opening the updated evidence workspace now.';
            progress.parentElement.classList.remove('is-indeterminate');
            progress.parentElement.setAttribute('aria-valuenow', '100');
            progress.style.width = '100%';
            chime();
            window.setTimeout(() => window.location.assign(destination.href), 950);
        } catch (error) {
            card.classList.add('error');
            kicker.textContent = 'Evidence retrieval stopped';
            title.textContent = 'We could not finish the search';
            description.textContent = error instanceof Error ? error.message : 'Return to the report and try again.';
            progress.parentElement.classList.remove('is-indeterminate');
            progress.parentElement.removeAttribute('aria-valuenow');
            progress.style.width = '0%';
            retry.hidden = false;
            retry.focus();
        }
    });
})();
</script>
<?php if ($evidenceCount): ?>
<script>
document.querySelector('.view-evidence-link')?.addEventListener('click', () => {
    const claims = document.getElementById('selected-factual-claims');
    document.getElementById('evidence-workspace').open = true;
    if (claims) claims.open = true;
});
</script>
<?php endif; ?>
<script>
(() => {
    document.querySelectorAll('[data-open-detailed-target]').forEach(button => {
        button.addEventListener('click', () => {
            const target = document.getElementById(button.dataset.openDetailedTarget || '');
            if (!target) return;
            let ancestor = target.parentElement?.closest('details');
            while (ancestor) {
                ancestor.open = true;
                ancestor = ancestor.parentElement?.closest('details');
            }
            if (target instanceof HTMLDetailsElement) target.open = true;
            const focusTarget = target instanceof HTMLDetailsElement ? target.querySelector('summary') : target;
            focusTarget?.focus({ preventScroll: true });
            window.requestAnimationFrame(() => target.scrollIntoView({ behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'start' }));
        });
    });
})();
</script>
<?php app_footer(); ?>
