<?php
declare(strict_types=1);

/** Load only a validation-gated transparent score artifact. */
function trust_calibrator(): ?array
{
    static $cachedPath = null;
    static $cachedMtime = null;
    static $cached = null;
    $directory = rtrim(env_value('MODEL_BUNDLE_DIR', '/models/current'), '/\\');
    $path = $directory . DIRECTORY_SEPARATOR . 'trust_calibrator.json';
    $mtime = is_file($path) ? filemtime($path) : false;
    if ($cachedPath === $path && $cachedMtime === $mtime) {
        return $cached;
    }
    $cachedPath = $path;
    $cachedMtime = $mtime;
    $cached = null;
    if ($mtime === false) {
        return null;
    }
    try {
        $payload = json_decode((string) file_get_contents($path), true, 64, JSON_THROW_ON_ERROR);
    } catch (Throwable) {
        return null;
    }
    $expected = [
        'source_transparency', 'evidence_coverage', 'source_quality',
        'independent_leads', 'sourcing_discipline', 'direct_support_rate',
        'direct_conflict_rate',
    ];
    if (($payload['schema_version'] ?? null) !== 1
        || ($payload['model_type'] ?? null) !== 'transparent_linear_trust_calibrator'
        || ($payload['deployment_gate']['passed'] ?? false) !== true
        || ($payload['feature_order'] ?? null) !== $expected) {
        return null;
    }
    foreach ($expected as $feature) {
        if (!is_numeric($payload['means'][$feature] ?? null)
            || !is_numeric($payload['scales'][$feature] ?? null)
            || (float) $payload['scales'][$feature] <= 0
            || !is_numeric($payload['weights'][$feature] ?? null)) {
            return null;
        }
    }
    if (!is_numeric($payload['intercept'] ?? null)) {
        return null;
    }
    $cached = $payload;
    return $cached;
}

/** Return a calibrated score plus auditable per-feature contributions. */
function apply_trust_calibrator(array $features, int $fallbackScore): array
{
    $artifact = trust_calibrator();
    if ($artifact === null) {
        return [
            'score' => max(1, min(100, $fallbackScore)),
            'source' => 'transparent_rules',
            'version' => null,
            'contributions' => [],
        ];
    }
    $value = (float) $artifact['intercept'];
    $contributions = [];
    foreach ($artifact['feature_order'] as $feature) {
        $raw = max(0.0, min(1.0, (float) ($features[$feature] ?? 0.0)));
        $normalized = ($raw - (float) $artifact['means'][$feature]) / (float) $artifact['scales'][$feature];
        $contribution = (float) $artifact['weights'][$feature] * $normalized;
        $value += $contribution;
        $contributions[$feature] = round($contribution, 2);
    }
    return [
        'score' => max(1, min(100, (int) round($value))),
        'source' => 'calibrated_model',
        'version' => (string) ($artifact['version'] ?? 'unknown'),
        'contributions' => $contributions,
    ];
}
