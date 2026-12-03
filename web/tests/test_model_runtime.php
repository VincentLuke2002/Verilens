<?php
declare(strict_types=1);

require_once __DIR__ . '/../src/bootstrap.php';

function runtime_expect(bool $condition, string $message): void
{
    if (!$condition) {
        fwrite(STDERR, "FAIL: $message\n");
        exit(1);
    }
}

$directory = sys_get_temp_dir() . DIRECTORY_SEPARATOR . 'verilens-model-' . bin2hex(random_bytes(6));
mkdir($directory, 0700, true);
putenv('MODEL_BUNDLE_DIR=' . $directory);

$features = array_fill_keys([
    'source_transparency', 'evidence_coverage', 'source_quality', 'independent_leads',
    'sourcing_discipline', 'direct_support_rate', 'direct_conflict_rate',
], 0.5);

$fallback = apply_trust_calibrator($features, 42);
runtime_expect($fallback['score'] === 42, 'Missing artifacts must preserve the rule score.');
runtime_expect($fallback['source'] === 'transparent_rules', 'Fallback provenance must be explicit.');

$artifact = [
    'schema_version' => 1,
    'model_type' => 'transparent_linear_trust_calibrator',
    'version' => 'test-1',
    'feature_order' => array_keys($features),
    'means' => array_fill_keys(array_keys($features), 0.5),
    'scales' => array_fill_keys(array_keys($features), 0.25),
    'weights' => array_fill_keys(array_keys($features), 1.0),
    'intercept' => 73.0,
    'deployment_gate' => ['passed' => true],
];
file_put_contents($directory . DIRECTORY_SEPARATOR . 'trust_calibrator.json', json_encode($artifact, JSON_THROW_ON_ERROR));
clearstatcache(true);
$calibrated = apply_trust_calibrator($features, 42);
runtime_expect($calibrated['score'] === 73, 'A valid artifact must determine the pre-cap score.');
runtime_expect($calibrated['source'] === 'calibrated_model', 'Calibrated provenance must be explicit.');
runtime_expect($calibrated['version'] === 'test-1', 'Artifact version must be exposed.');
runtime_expect(count($calibrated['contributions']) === 7, 'Every visible feature must have a contribution.');

$artifact['deployment_gate']['passed'] = false;
file_put_contents($directory . DIRECTORY_SEPARATOR . 'trust_calibrator.json', json_encode($artifact, JSON_THROW_ON_ERROR));
touch($directory . DIRECTORY_SEPARATOR . 'trust_calibrator.json', time() + 2);
clearstatcache(true);
$rejected = apply_trust_calibrator($features, 39);
runtime_expect($rejected['score'] === 39, 'A failed deployment gate must fall back safely.');

unlink($directory . DIRECTORY_SEPARATOR . 'trust_calibrator.json');
rmdir($directory);
echo "model runtime tests passed\n";
