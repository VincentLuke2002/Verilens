<?php
declare(strict_types=1);

require_once __DIR__ . '/../src/bootstrap.php';

function expect_true(bool $condition, string $message): void
{
    if (!$condition) {
        fwrite(STDERR, "FAIL: $message\n");
        exit(1);
    }
}

$analysis = [
    'document_metrics' => ['attribution_count' => 1, 'url_count' => 0],
    'sentences' => [],
];
$claims = [['id' => 1, 'claim_text' => 'COVID-19 vaccines contain tracking microchips.']];
$baseItem = [
    'provider' => 'Google Fact Check Tools',
    'source_type' => 'Fact-check review',
    'source_title' => 'Published review',
    'source_url' => 'https://example.com/fact-check',
    'publisher' => 'Example Fact Checker',
    'external_rating' => 'False',
    'relationship' => 'contradicts',
    'source_quality' => 88,
    'directness' => 'Direct fact-check',
];

$weak = calculate_trust_estimate($analysis, $claims, [1 => [[...$baseItem, 'relevance_score' => 45]]], null);
expect_true($weak['google_adjustment'] === 0, 'A weak Google match must receive zero score adjustment.');
expect_true($weak['contradicting_reviews'] === 0, 'A weak Google match must not count as a direct contradiction.');

$direct = calculate_trust_estimate($analysis, $claims, [1 => [[...$baseItem, 'relevance_score' => 78]]], null);
expect_true($direct['google_adjustment'] === -25, 'One qualifying false rating should subtract 25 points.');
expect_true($direct['contradicting_reviews'] === 1, 'One qualifying false rating should count once.');
expect_true($direct['score'] < $weak['score'], 'A qualifying contradiction should lower the final trust score.');

$duplicate = calculate_trust_estimate($analysis, $claims, [1 => [
    [...$baseItem, 'relevance_score' => 78],
    [...$baseItem, 'source_url' => 'https://example.com/second-result', 'relevance_score' => 74],
]], null);
expect_true($duplicate['google_adjustment'] === -25, 'Duplicate results from one publisher must not stack.');
expect_true($duplicate['google_match_count'] === 1, 'Duplicate publisher results should be disclosed once.');

$supporting = calculate_trust_estimate($analysis, $claims, [1 => [[
    ...$baseItem,
    'external_rating' => 'True',
    'relationship' => 'supports',
    'relevance_score' => 82,
]]], null);
expect_true($supporting['google_adjustment'] === 6, 'One qualifying supporting rating should add six points.');

$twoClaims = [...$claims, ['id' => 2, 'claim_text' => 'An unrelated second claim.']];
$partialSupport = calculate_trust_estimate($analysis, $twoClaims, [1 => [[
    ...$baseItem,
    'external_rating' => 'True',
    'relationship' => 'supports',
    'relevance_score' => 82,
]]], null);
expect_true($partialSupport['status'] !== 'supported', 'Support for one claim must not verify a multi-claim report.');
expect_true($partialSupport['score'] <= 69, 'Partially supported reports must not show a high trust estimate.');
expect_true($partialSupport['confidence'] !== 'High', 'One directly checked claim must not confer high confidence on a multi-claim report.');
$contextOnly = calculate_trust_estimate($analysis, $claims, [1 => [
    [...$baseItem, 'provider' => 'Crossref', 'publisher' => 'Publisher A', 'source_type' => 'Scholarly work', 'directness' => 'Research lead', 'relationship' => 'context'],
    [...$baseItem, 'provider' => 'Europe PMC', 'publisher' => 'Publisher B', 'source_type' => 'Research article', 'directness' => 'Research lead', 'relationship' => 'context'],
]], null);
expect_true($contextOnly['confidence'] === 'Low', 'Multiple contextual leads without a direct claim check must retain low confidence.');
expect_true($contextOnly['status'] === 'unverified', 'Source discovery alone must not verify a claim.');
expect_true($contextOnly['direct_supported_claims'] === 0 && $contextOnly['direct_contradicted_claims'] === 0, 'Research leads must not inflate the directly checked percentage.');
$mixedReviews = calculate_trust_estimate($analysis, $claims, [1 => [
    [...$baseItem, 'external_rating' => 'True', 'relationship' => 'supports', 'relevance_score' => 82],
    [...$baseItem, 'publisher' => 'Another checker', 'relevance_score' => 82],
]], null);
expect_true($mixedReviews['status'] === 'contradicted', 'A direct conflict must remain visible even if another review supports the claim.');
expect_true($mixedReviews['direct_supported_claims'] + $mixedReviews['direct_contradicted_claims'] === 1, 'A claim with conflicting reviews must count once in coverage metrics.');
expect_true(claim_evidence_signal([['source_type' => 'Scholarly work']])['class'] === 'unverified', 'A research lead is not direct support.');
expect_true(claim_evidence_signal([[...$baseItem, 'relevance_score' => 78]])['class'] === 'contradicted', 'A qualified direct conflict must be flagged per claim.');

$registryBase = [
    'provider' => 'ClinicalTrials.gov',
    'source_type' => 'Clinical trial registry',
    'source_title' => 'NCT99999999 registry lookup',
    'source_url' => 'https://clinicaltrials.gov/search?term=NCT99999999',
    'publisher' => 'U.S. National Library of Medicine',
    'external_rating' => 'Registry record not found',
    'relationship' => 'contradicts',
    'source_quality' => 96,
    'directness' => 'Direct fact-check',
    'relevance_score' => 100,
];
$registryMismatch = calculate_trust_estimate($analysis, $claims, [1 => [$registryBase]], null);
expect_true($registryMismatch['registry_adjustment'] === -20, 'A missing exact clinical-trial record should subtract 20 points.');
expect_true($registryMismatch['status'] === 'contradicted', 'A registry identifier mismatch should be visibly contradicted.');

$registryFound = calculate_trust_estimate($analysis, $claims, [1 => [[
    ...$registryBase,
    'source_title' => 'NCT04280705 registered trial',
    'source_url' => 'https://clinicaltrials.gov/study/NCT04280705',
    'external_rating' => 'Registered record: Completed',
    'relationship' => 'supports',
]]], null);
expect_true($registryFound['registry_adjustment'] === 2, 'A found registry record should add only two metadata points.');

$validBatch = ['results' => [[
    'claim' => "A  claim\nwith spacing.",
    'items' => [['url' => 'https://example.org/evidence', 'title' => 'Evidence source']],
    'warnings' => [],
    'status' => 'complete',
]]];
validate_evidence_results(['A claim with spacing.'], $validBatch);
$invalidBatch = $validBatch;
$invalidBatch['results'][0]['claim'] = 'A different claim.';
$validationFailed = false;
try {
    validate_evidence_results(['A claim with spacing.'], $invalidBatch);
} catch (RuntimeException) {
    $validationFailed = true;
}
expect_true($validationFailed, 'Evidence responses must match the requested claim before database changes begin.');

$registryResearchLead = calculate_trust_estimate($analysis, $claims, [1 => [[
    ...$registryBase,
    'source_title' => 'NCT04280705 outcome research lead',
    'source_url' => 'https://clinicaltrials.gov/study/NCT04280705',
    'external_rating' => 'Registered record found; results posted',
    'relationship' => 'context',
    'directness' => 'Research lead',
]]], null);
expect_true($registryResearchLead['registry_adjustment'] === 0, 'A registry outcome research lead must not alter trust.');

echo "Trust score tests passed.\n";
