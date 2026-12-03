<?php
declare(strict_types=1);

require_once __DIR__ . '/../../src/bootstrap.php';

$dataset = (string) ($_GET['dataset'] ?? '');
$filenames = [
    'claim' => 'claim_raw.jsonl',
    'evidence' => 'evidence_raw.jsonl',
    'trust' => 'trust_reviews.jsonl',
];
if (!isset($filenames[$dataset])) {
    http_response_code(404);
    exit('Unknown dataset.');
}

$rows = training_dataset_rows(db(), $dataset);
if (!$rows) {
    http_response_code(409);
    exit('No reviewed annotations are available for this dataset yet.');
}

header('Content-Type: application/x-ndjson; charset=utf-8');
header('Content-Disposition: attachment; filename="' . $filenames[$dataset] . '"');
header('X-Content-Type-Options: nosniff');
echo training_jsonl($rows);

