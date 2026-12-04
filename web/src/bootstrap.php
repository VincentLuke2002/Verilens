<?php
declare(strict_types=1);

session_start();

function env_value(string $key, string $default = ''): string
{
    $value = getenv($key);
    return $value === false ? $default : $value;
}

require_once __DIR__ . '/model_runtime.php';

function db(): PDO
{
    static $pdo = null;
    if ($pdo instanceof PDO) {
        return $pdo;
    }

    $dsn = sprintf(
        'mysql:host=%s;port=%s;dbname=%s;charset=utf8mb4',
        env_value('DB_HOST', 'db'),
        env_value('DB_PORT', '3306'),
        env_value('DB_NAME', 'verilens')
    );

    try {
        $pdo = new PDO($dsn, env_value('DB_USER'), env_value('DB_PASSWORD'), [
            PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION,
            PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC,
            PDO::ATTR_EMULATE_PREPARES => false,
        ]);
        ensure_runtime_schema($pdo);
    } catch (PDOException) {
        error_log('VeriLens database connection or schema initialization failed.');
        http_response_code(503);
        header('Content-Type: text/plain; charset=utf-8');
        header('Retry-After: 10');
        exit('The report database is temporarily unavailable. Check the database container and retry shortly.');
    }

    return $pdo;
}

function ensure_runtime_schema(PDO $pdo): void
{
    $inputTypeColumn = $pdo->query("SHOW COLUMNS FROM submissions LIKE 'input_type'")->fetch();
    if (!$inputTypeColumn || !str_contains((string) ($inputTypeColumn['Type'] ?? ''), "'social'")) {
        $pdo->exec("ALTER TABLE submissions MODIFY input_type ENUM('text', 'social', 'url', 'screenshot', 'pdf') NOT NULL DEFAULT 'text'");
    }
    $urlColumn = $pdo->query("SHOW COLUMNS FROM submissions LIKE 'original_url'")->fetch();
    if (!$urlColumn) {
        $pdo->exec('ALTER TABLE submissions ADD COLUMN original_url TEXT NULL AFTER input_type');
    }

    $pdo->exec(<<<'SQL'
        CREATE TABLE IF NOT EXISTS detailed_analyses (
            id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
            submission_id BIGINT UNSIGNED NOT NULL UNIQUE,
            scanner_version VARCHAR(30) NOT NULL,
            analysis_json JSON NOT NULL,
            extraction_json JSON NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT fk_detailed_submission FOREIGN KEY (submission_id)
                REFERENCES submissions(id) ON DELETE CASCADE
        ) ENGINE=InnoDB
    SQL);

    $pdo->exec(<<<'SQL'
        CREATE TABLE IF NOT EXISTS claim_annotations (
            id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
            submission_id BIGINT UNSIGNED NOT NULL,
            sentence_index INT UNSIGNED NOT NULL,
            sentence_text TEXT NOT NULL,
            label ENUM('factual', 'opinion', 'prediction', 'interpretation', 'non_claim') NOT NULL,
            language VARCHAR(20) NOT NULL DEFAULT 'und',
            reviewer_notes TEXT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            UNIQUE KEY uq_claim_annotation_sentence (submission_id, sentence_index),
            CONSTRAINT fk_claim_annotation_submission FOREIGN KEY (submission_id)
                REFERENCES submissions(id) ON DELETE CASCADE
        ) ENGINE=InnoDB
    SQL);
    $pdo->exec(<<<'SQL'
        CREATE TABLE IF NOT EXISTS evidence_annotations (
            id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
            evidence_id BIGINT UNSIGNED NOT NULL UNIQUE,
            relevant BOOLEAN NOT NULL,
            language VARCHAR(20) NOT NULL DEFAULT 'und',
            reviewer_notes TEXT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            CONSTRAINT fk_evidence_annotation_evidence FOREIGN KEY (evidence_id)
                REFERENCES evidence(id) ON DELETE CASCADE
        ) ENGINE=InnoDB
    SQL);
    $pdo->exec(<<<'SQL'
        CREATE TABLE IF NOT EXISTS trust_reviews (
            id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
            submission_id BIGINT UNSIGNED NOT NULL UNIQUE,
            target_score TINYINT UNSIGNED NOT NULL,
            source_transparency DECIMAL(5,4) NOT NULL,
            evidence_coverage DECIMAL(5,4) NOT NULL,
            source_quality DECIMAL(5,4) NOT NULL,
            independent_leads DECIMAL(5,4) NOT NULL,
            sourcing_discipline DECIMAL(5,4) NOT NULL,
            direct_support_rate DECIMAL(5,4) NOT NULL,
            direct_conflict_rate DECIMAL(5,4) NOT NULL,
            reviewer_notes TEXT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            CONSTRAINT fk_trust_review_submission FOREIGN KEY (submission_id)
                REFERENCES submissions(id) ON DELETE CASCADE
        ) ENGINE=InnoDB
    SQL);

    $evidenceColumns = [
        'provider' => "VARCHAR(120) NOT NULL DEFAULT 'Unknown' AFTER claim_id",
        'source_type' => "VARCHAR(80) NOT NULL DEFAULT 'Context' AFTER provider",
        'external_rating' => 'VARCHAR(160) NULL AFTER relationship',
        'published_at' => 'VARCHAR(40) NULL AFTER external_rating',
        'caveat' => 'TEXT NULL AFTER published_at',
        'source_quality' => "TINYINT UNSIGNED NOT NULL DEFAULT 50 AFTER caveat",
        'directness' => "VARCHAR(40) NOT NULL DEFAULT 'Background context' AFTER source_quality",
        'relevance_score' => 'TINYINT UNSIGNED NOT NULL DEFAULT 0 AFTER directness',
        'relevance_method' => "VARCHAR(120) NOT NULL DEFAULT 'Transparent rules' AFTER relevance_score",
        'relevance_model_version' => 'VARCHAR(120) NULL AFTER relevance_method',
        'verification_gate' => 'VARCHAR(255) NULL AFTER relevance_model_version',
        'corroborated_by_json' => 'JSON NULL AFTER verification_gate',
        'retrieved_at' => 'TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP AFTER corroborated_by_json',
    ];
    foreach ($evidenceColumns as $column => $definition) {
        if (!$pdo->query("SHOW COLUMNS FROM evidence LIKE " . $pdo->quote($column))->fetch()) {
            $pdo->exec("ALTER TABLE evidence ADD COLUMN $column $definition");
        }
    }
}

function analysis_model_status(): array
{
    static $status = null;
    if (is_array($status)) {
        return $status;
    }
    $url = rtrim(env_value('ANALYSIS_API_URL', 'http://api:8000'), '/') . '/model-status';
    $context = stream_context_create(['http' => [
        'method' => 'GET',
        'header' => "Accept: application/json\r\n",
        'timeout' => 2,
        'ignore_errors' => true,
    ]]);
    $http_response_header = [];
    $response = @file_get_contents($url, false, $context);
    $statusLine = $http_response_header[0] ?? '';
    if ($response === false || !str_contains($statusLine, '200')) {
        return $status = ['available' => false];
    }
    try {
        $decoded = json_decode($response, true, 64, JSON_THROW_ON_ERROR);
    } catch (JsonException) {
        return $status = ['available' => false];
    }
    return $status = (is_array($decoded) ? $decoded : []) + ['available' => true];
}

function training_dataset_rows(PDO $pdo, string $dataset): array
{
    if ($dataset === 'claim') {
        $rows = $pdo->query('SELECT submission_id, sentence_text, label, language FROM claim_annotations ORDER BY submission_id, sentence_index')->fetchAll();
        return array_map(static fn(array $row): array => [
            'group_id' => 'report-' . (int) $row['submission_id'],
            'text' => (string) $row['sentence_text'],
            'label' => (string) $row['label'],
            'language' => (string) $row['language'],
        ], $rows);
    }
    if ($dataset === 'evidence') {
        $rows = $pdo->query(<<<'SQL'
            SELECT a.relevant, a.language, e.claim_id, e.source_title, e.evidence_passage,
                   e.provider, e.source_type, e.directness, c.claim_text
            FROM evidence_annotations a
            INNER JOIN evidence e ON e.id = a.evidence_id
            INNER JOIN claims c ON c.id = e.claim_id
            ORDER BY e.claim_id, e.id
        SQL)->fetchAll();
        return array_map(static fn(array $row): array => [
            'group_id' => 'claim-' . (int) $row['claim_id'],
            'claim' => (string) $row['claim_text'],
            'title' => (string) $row['source_title'],
            'snippet' => (string) $row['evidence_passage'],
            'provider' => (string) $row['provider'],
            'source_type' => (string) $row['source_type'],
            'directness' => (string) $row['directness'],
            'relevant' => (bool) $row['relevant'],
            'language' => (string) $row['language'],
        ], $rows);
    }
    if ($dataset === 'trust') {
        $rows = $pdo->query(<<<'SQL'
            SELECT submission_id, target_score, source_transparency, evidence_coverage,
                   source_quality, independent_leads, sourcing_discipline,
                   direct_support_rate, direct_conflict_rate
            FROM trust_reviews ORDER BY submission_id
        SQL)->fetchAll();
        return array_map(static fn(array $row): array => [
            'group_id' => 'report-' . (int) $row['submission_id'],
            'target_score' => (int) $row['target_score'],
            'source_transparency' => (float) $row['source_transparency'],
            'evidence_coverage' => (float) $row['evidence_coverage'],
            'source_quality' => (float) $row['source_quality'],
            'independent_leads' => (float) $row['independent_leads'],
            'sourcing_discipline' => (float) $row['sourcing_discipline'],
            'direct_support_rate' => (float) $row['direct_support_rate'],
            'direct_conflict_rate' => (float) $row['direct_conflict_rate'],
        ], $rows);
    }
    throw new InvalidArgumentException('Unknown training dataset.');
}

function training_jsonl(array $rows): string
{
    if (!$rows) {
        return '';
    }
    return implode("\n", array_map(
        static fn(array $row): string => json_encode($row, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR),
        $rows
    )) . "\n";
}

function h(?string $value): string
{
    return htmlspecialchars($value ?? '', ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8');
}

function csrf_token(): string
{
    if (empty($_SESSION['csrf_token'])) {
        $_SESSION['csrf_token'] = bin2hex(random_bytes(32));
    }
    return $_SESSION['csrf_token'];
}

function verify_csrf(): void
{
    $provided = $_POST['csrf_token'] ?? '';
    if (!is_string($provided) || !hash_equals(csrf_token(), $provided)) {
        http_response_code(403);
        exit('The form expired. Return to the previous page and try again.');
    }
}

function analyze_text(string $text, string $contentType = 'generic'): array
{
    $url = rtrim(env_value('ANALYSIS_API_URL', 'http://api:8000'), '/') . '/analyze';
    $payload = json_encode(['text' => $text, 'content_type' => $contentType], JSON_THROW_ON_ERROR);

    $context = stream_context_create([
        'http' => [
            'method' => 'POST',
            'header' => "Content-Type: application/json\r\nAccept: application/json\r\n",
            'content' => $payload,
            'timeout' => 20,
            'ignore_errors' => true,
        ],
    ]);

    $response = @file_get_contents($url, false, $context);
    if ($response === false) {
        throw new RuntimeException('The analysis service is unavailable. Please try again.');
    }

    $statusLine = $http_response_header[0] ?? '';
    if (!str_contains($statusLine, '200')) {
        throw new RuntimeException('The submitted content could not be analyzed.');
    }

    return json_decode($response, true, 512, JSON_THROW_ON_ERROR);
}

function extract_uploaded_content(array $file): array
{
    if (($file['error'] ?? UPLOAD_ERR_NO_FILE) !== UPLOAD_ERR_OK) {
        throw new RuntimeException('Choose a supported file before continuing.');
    }

    $size = (int) ($file['size'] ?? 0);
    if ($size < 1 || $size > 10 * 1024 * 1024) {
        throw new RuntimeException('Uploads must be between 1 byte and 10 MB.');
    }

    $tmpName = (string) ($file['tmp_name'] ?? '');
    $originalName = basename((string) ($file['name'] ?? 'upload'));
    $mime = (new finfo(FILEINFO_MIME_TYPE))->file($tmpName) ?: 'application/octet-stream';
    $allowed = [
        'application/pdf',
        'image/png',
        'image/jpeg',
        'image/webp',
        'text/plain',
    ];
    if (!in_array($mime, $allowed, true)) {
        throw new RuntimeException('Supported uploads are PDF, PNG, JPG, JPEG, WEBP, and TXT.');
    }

    $url = rtrim(env_value('ANALYSIS_API_URL', 'http://api:8000'), '/') . '/extract';
    $handle = curl_init($url);
    curl_setopt_array($handle, [
        CURLOPT_POST => true,
        CURLOPT_POSTFIELDS => ['file' => new CURLFile($tmpName, $mime, $originalName)],
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_CONNECTTIMEOUT => 5,
        CURLOPT_TIMEOUT => 90,
        CURLOPT_HTTPHEADER => ['Accept: application/json'],
    ]);
    $response = curl_exec($handle);
    $status = (int) curl_getinfo($handle, CURLINFO_RESPONSE_CODE);
    $curlError = curl_error($handle);
    curl_close($handle);

    if ($response === false) {
        throw new RuntimeException('The extraction service is unavailable. ' . $curlError);
    }

    $decoded = json_decode($response, true, 512, JSON_THROW_ON_ERROR);
    if ($status !== 200) {
        throw new RuntimeException((string) ($decoded['detail'] ?? 'The uploaded file could not be extracted.'));
    }

    return $decoded;
}

function extract_article_url(string $articleUrl): array
{
    $articleUrl = trim($articleUrl);
    if ($articleUrl === '' || mb_strlen($articleUrl) > 2048) {
        throw new RuntimeException('Enter a valid public article URL.');
    }

    $url = rtrim(env_value('ANALYSIS_API_URL', 'http://api:8000'), '/') . '/extract-url';
    $payload = json_encode(['url' => $articleUrl], JSON_THROW_ON_ERROR);
    $context = stream_context_create([
        'http' => [
            'method' => 'POST',
            'header' => "Content-Type: application/json\r\nAccept: application/json\r\n",
            'content' => $payload,
            // The extraction API allows a slow publisher response for up to
            // 25 seconds, so leave enough time to receive its useful error.
            'timeout' => 40,
            'ignore_errors' => true,
        ],
    ]);

    $response = @file_get_contents($url, false, $context);
    if ($response === false) {
        throw new RuntimeException('The article extraction service is unavailable.');
    }
    $statusLine = $http_response_header[0] ?? '';
    $decoded = json_decode($response, true, 512, JSON_THROW_ON_ERROR);
    if (!str_contains($statusLine, '200')) {
        throw new RuntimeException((string) ($decoded['detail'] ?? 'The article could not be extracted.'));
    }
    return $decoded;
}

function retrieve_evidence_batch(array $claims, string $contextText = ''): array
{
    $claims = array_values(array_filter(array_map(
        static fn(mixed $claim): string => trim((string) $claim),
        $claims
    )));
    if (!$claims) {
        throw new RuntimeException('Select at least one factual claim before retrieving evidence.');
    }
    // Small batches bound each HTTP request while covering every selected claim.
    // Validate each response before the caller starts its database transaction.
    if (count($claims) > 12) {
        $results = [];
        foreach (array_chunk($claims, 12) as $chunk) {
            set_time_limit(190);
            $batch = retrieve_evidence_batch($chunk, $contextText);
            array_push($results, ...$batch['results']);
        }
        return ['results' => $results];
    }
    $url = rtrim(env_value('ANALYSIS_API_URL', 'http://api:8000'), '/') . '/retrieve-evidence';
    $payload = json_encode([
        'claims' => $claims,
        'context' => mb_substr(trim($contextText), 0, 5000),
    ], JSON_THROW_ON_ERROR | JSON_UNESCAPED_UNICODE);
    $context = stream_context_create([
        'http' => [
            'method' => 'POST',
            'header' => "Content-Type: application/json\r\nAccept: application/json\r\n",
            'content' => $payload,
            'timeout' => 180,
            'ignore_errors' => true,
        ],
    ]);
    $response = @file_get_contents($url, false, $context);
    if ($response === false) {
        throw new RuntimeException('The evidence retrieval service is unavailable.');
    }
    $statusLine = $http_response_header[0] ?? '';
    $decoded = json_decode($response, true, 512, JSON_THROW_ON_ERROR);
    if (!str_contains($statusLine, '200')) {
        throw new RuntimeException((string) ($decoded['detail'] ?? 'Evidence could not be retrieved.'));
    }
    validate_evidence_results($claims, $decoded);
    return $decoded;
}

function validate_evidence_results(array $claims, mixed $decoded): void
{
    $results = is_array($decoded) ? ($decoded['results'] ?? null) : null;
    if (!is_array($results) || !array_is_list($results) || count($results) !== count($claims)) {
        throw new RuntimeException('The evidence service returned an incomplete response. Existing evidence was preserved; please retry.');
    }
    foreach ($claims as $index => $claim) {
        $result = $results[$index];
        $normalize = static fn(string $text): string => trim((string) preg_replace('/\s+/u', ' ', $text));
        if (!is_array($result) || !is_string($result['claim'] ?? null)
            || $normalize($result['claim']) !== $normalize((string) $claim)
            || !is_array($result['items'] ?? null) || !array_is_list($result['items'])
            || !is_array($result['warnings'] ?? null)
            || !in_array($result['status'] ?? null, ['complete', 'partial', 'failed'], true)) {
            throw new RuntimeException('The evidence response did not match the requested claims. Existing evidence was preserved; please retry.');
        }
        foreach ($result['items'] as $item) {
            if (!is_array($item) || !is_string($item['url'] ?? null)
                || !filter_var($item['url'], FILTER_VALIDATE_URL) || parse_url($item['url'], PHP_URL_SCHEME) !== 'https'
                || !is_string($item['title'] ?? null) || trim($item['title']) === '') {
                throw new RuntimeException('The evidence service returned an invalid source. Existing evidence was preserved; please retry.');
            }
        }
    }
}

function create_report_from_pending(array $pending, string $approvedText, ?array $postedClaims = null, ?array $selected = null): int
{
    $analysisContentType = match ($pending['input_type'] ?? 'text') {
        'social' => 'social',
        'url' => 'article',
        default => 'generic',
    };
    $finalAnalysis = trim((string) ($pending['original_text'] ?? '')) === $approvedText
        ? ($pending['analysis'] ?? analyze_text($approvedText, $analysisContentType))
        : analyze_text($approvedText, $analysisContentType);
    $claimSource = $pending['analysis']['claims'] ?? $finalAnalysis['claims'] ?? [];

    if ($postedClaims === null) {
        $postedClaims = [];
        $selected = [];
        foreach (($finalAnalysis['claims'] ?? []) as $index => $claim) {
            $postedClaims[$index] = (string) ($claim['text'] ?? '');
            if (!empty($claim['selected'])) {
                $selected[$index] = '1';
            }
        }
        $claimSource = $finalAnalysis['claims'] ?? [];
    }
    $selected ??= [];

    $pdo = db();
    $pdo->beginTransaction();
    try {
        $submission = $pdo->prepare('INSERT INTO submissions (title, input_type, original_url, original_text, approved_text, report_state) VALUES (?, ?, ?, ?, ?, ?)');
        $submission->execute([
            $pending['title'],
            $pending['input_type'] ?? 'text',
            $pending['original_url'] ?? null,
            $pending['original_text'],
            $approvedText,
            'Detailed Scan Complete',
        ]);
        $submissionId = (int) $pdo->lastInsertId();

        $claimInsert = $pdo->prepare('INSERT INTO claims (submission_id, claim_text, source_sentence, claim_type, assessment, explanation, position_index) VALUES (?, ?, ?, ?, ?, ?, ?)');
        foreach ($postedClaims as $index => $claimText) {
            if (!isset($selected[$index]) || trim((string) $claimText) === '') {
                continue;
            }
            $original = $claimSource[$index] ?? [];
            $claimInsert->execute([
                $submissionId,
                trim((string) $claimText),
                (string) ($original['source_sentence'] ?? $claimText),
                (string) ($original['claim_type'] ?? 'Factual claim'),
                'Evidence Not Retrieved',
                'Run evidence retrieval to search public context, scholarly metadata, and configured published fact-check providers.',
                (int) $index,
            ]);
        }

        $communication = $finalAnalysis['communication'] ?? [];
        $communicationInsert = $pdo->prepare('INSERT INTO communication_analyses (submission_id, main_message, writing_style, tone_json, indicators_json) VALUES (?, ?, ?, ?, ?)');
        $communicationInsert->execute([
            $submissionId,
            (string) ($communication['main_message'] ?? 'Unavailable'),
            (string) ($communication['writing_style'] ?? 'Unavailable'),
            json_encode($communication['tones'] ?? [], JSON_THROW_ON_ERROR),
            json_encode($communication['indicators'] ?? [], JSON_THROW_ON_ERROR),
        ]);

        $detailInsert = $pdo->prepare('INSERT INTO detailed_analyses (submission_id, scanner_version, analysis_json, extraction_json) VALUES (?, ?, ?, ?)');
        $detailInsert->execute([
            $submissionId,
            (string) ($finalAnalysis['scanner_version'] ?? 'unknown'),
            json_encode($finalAnalysis, JSON_THROW_ON_ERROR | JSON_UNESCAPED_UNICODE),
            isset($pending['extraction']) ? json_encode($pending['extraction'], JSON_THROW_ON_ERROR | JSON_UNESCAPED_UNICODE) : null,
        ]);

        $pdo->commit();
        return $submissionId;
    } catch (Throwable $exception) {
        if ($pdo->inTransaction()) {
            $pdo->rollBack();
        }
        throw $exception;
    }
}

function priority_class(string $priority): string
{
    return match (strtolower($priority)) {
        'high' => 'high',
        'moderate', 'medium' => 'moderate',
        default => 'low',
    };
}

function qualifies_for_trust_fact_check(array $item): bool
{
    return ($item['source_type'] ?? '') === 'Fact-check review'
        && ($item['directness'] ?? '') === 'Direct fact-check'
        && in_array(($item['relationship'] ?? ''), ['supports', 'contradicts'], true)
        && trim((string) ($item['external_rating'] ?? '')) !== ''
        && (int) ($item['relevance_score'] ?? 0) >= 65
        && (int) ($item['source_quality'] ?? 0) >= 75;
}

function qualifies_for_registry_check(array $item): bool
{
    return ($item['source_type'] ?? '') === 'Clinical trial registry'
        && ($item['provider'] ?? '') === 'ClinicalTrials.gov'
        && ($item['directness'] ?? '') === 'Direct fact-check'
        && in_array(($item['relationship'] ?? ''), ['supports', 'contradicts'], true)
        && trim((string) ($item['external_rating'] ?? '')) !== ''
        && (int) ($item['relevance_score'] ?? 0) >= 95
        && (int) ($item['source_quality'] ?? 0) >= 90;
}

function claim_evidence_signal(array $items): array
{
    $supporting = false;
    $contradicting = false;
    foreach ($items as $item) {
        if (qualifies_for_trust_fact_check($item)) {
            $supporting = $supporting || ($item['relationship'] ?? '') === 'supports';
            $contradicting = $contradicting || ($item['relationship'] ?? '') === 'contradicts';
        }
        if (qualifies_for_registry_check($item) && ($item['relationship'] ?? '') === 'contradicts') {
            $contradicting = true;
        }
    }
    if ($contradicting) return ['label' => 'Direct conflict found', 'class' => 'contradicted'];
    if ($supporting) return ['label' => 'Published review supports', 'class' => 'supported'];
    if ($items) return ['label' => 'Leads to inspect', 'class' => 'unverified'];
    return ['label' => 'No direct check', 'class' => 'insufficient'];
}

function calculate_trust_estimate(array $analysis, array $claims, array $evidenceByClaim, ?array $extraction): array
{
    $claimCount = count($claims);
    $coveredClaims = 0;
    $corroboratedClaims = 0;
    $qualityValues = [];
    $supportingReviews = 0;
    $contradictingReviews = 0;
    $googleFactChecks = [];
    $registryChecks = [];
    $seenDirectReviews = [];
    $directSupportedClaims = 0;
    $directContradictedClaims = 0;

    foreach ($claims as $claim) {
        $items = $evidenceByClaim[(int) $claim['id']] ?? [];
        $claimSignal = claim_evidence_signal($items);
        if ($claimSignal['class'] === 'supported') $directSupportedClaims++;
        if ($claimSignal['class'] === 'contradicted') $directContradictedClaims++;
        if ($items) {
            $coveredClaims++;
        }
        $independentSources = [];
        foreach ($items as $item) {
            $qualityValues[] = max(0, min(100, (int) ($item['source_quality'] ?? 50)));
            $sourceIdentity = strtolower(trim((string) ($item['publisher'] ?: $item['provider'] ?? '')));
            if ($sourceIdentity !== '') {
                $independentSources[$sourceIdentity] = true;
            }
            if (qualifies_for_trust_fact_check($item)) {
                $publisher = trim((string) ($item['publisher'] ?: $item['provider'] ?? 'Unknown publisher'));
                $reviewKey = (int) $claim['id'] . '|' . strtolower($publisher) . '|' . ($item['relationship'] ?? '');
                if (isset($seenDirectReviews[$reviewKey])) {
                    continue;
                }
                $seenDirectReviews[$reviewKey] = true;
                if (($item['relationship'] ?? '') === 'supports') {
                    $supportingReviews++;
                } elseif (($item['relationship'] ?? '') === 'contradicts') {
                    $contradictingReviews++;
                }
                if (($item['provider'] ?? '') === 'Google Fact Check Tools') {
                    $googleFactChecks[] = [
                        'claim' => (string) ($claim['claim_text'] ?? ''),
                        'publisher' => $publisher,
                        'rating' => (string) ($item['external_rating'] ?? ''),
                        'relationship' => (string) ($item['relationship'] ?? 'context'),
                        'relevance' => (int) ($item['relevance_score'] ?? 0),
                        'title' => (string) ($item['source_title'] ?? 'Published fact-check review'),
                        'url' => (string) ($item['source_url'] ?? ''),
                    ];
                }
            }
            if (qualifies_for_registry_check($item)) {
                $registryChecks[] = [
                    'claim' => (string) ($claim['claim_text'] ?? ''),
                    'rating' => (string) ($item['external_rating'] ?? ''),
                    'relationship' => (string) ($item['relationship'] ?? 'context'),
                    'title' => (string) ($item['source_title'] ?? 'ClinicalTrials.gov registry check'),
                    'url' => (string) ($item['source_url'] ?? ''),
                ];
            }
        }
        if (count($independentSources) >= 2) {
            $corroboratedClaims++;
        }
    }

    $coverageRate = $claimCount > 0 ? $coveredClaims / $claimCount : 0.0;
    $corroborationRate = $claimCount > 0 ? $corroboratedClaims / $claimCount : 0.0;
    $averageQuality = $qualityValues ? array_sum($qualityValues) / count($qualityValues) : 0.0;

    $metrics = $analysis['document_metrics'] ?? [];
    $transparency = 0;
    if (!empty($extraction['publisher'])) $transparency += 5;
    if (!empty($extraction['author'])) $transparency += 5;
    if (!empty($extraction['publication_date'])) $transparency += 5;
    if (!empty($extraction['source_url'])) $transparency += 4;
    if ((int) ($metrics['attribution_count'] ?? 0) > 0) $transparency += 3;
    if ((int) ($metrics['url_count'] ?? 0) > 0) $transparency += 3;
    $transparency = min(25, $transparency);

    $sentences = $analysis['sentences'] ?? [];
    $highFlags = 0;
    $mediumFlags = 0;
    foreach ($sentences as $sentence) {
        foreach (($sentence['flags'] ?? []) as $flag) {
            if (($flag['severity'] ?? '') === 'high') $highFlags++;
            if (($flag['severity'] ?? '') === 'medium') $mediumFlags++;
        }
    }
    $discipline = max(0, 20 - min(20, ($highFlags * 2.5) + ($mediumFlags * 0.75)));
    $coverageComponent = round($coverageRate * 20);
    $qualityComponent = round(($averageQuality / 100) * 20);
    $corroborationComponent = round($corroborationRate * 15);
    $disciplineComponent = (int) round($discipline);
    $baseScore = $transparency + $coverageComponent + $qualityComponent + $corroborationComponent + $disciplineComponent;
    $googleSupporting = count(array_filter($googleFactChecks, static fn(array $review): bool => $review['relationship'] === 'supports'));
    $googleContradicting = count(array_filter($googleFactChecks, static fn(array $review): bool => $review['relationship'] === 'contradicts'));
    // Negative published ratings are stronger warning evidence than a positive
    // rating is proof of the entire article. A publisher counts once per claim,
    // preventing duplicate Google search results from stacking the adjustment.
    $googleAdjustment = min(12, $googleSupporting * 6) - min(50, $googleContradicting * 25);
    $registrySupporting = count(array_filter($registryChecks, static fn(array $check): bool => $check['relationship'] === 'supports'));
    $registryContradicting = count(array_filter($registryChecks, static fn(array $check): bool => $check['relationship'] === 'contradicts'));
    // A found record confirms only registration metadata, so its positive
    // adjustment is intentionally small. A missing/mismatched identifier is a
    // strong sourcing problem for the specific registry assertion.
    $registryAdjustment = min(6, $registrySupporting * 2) - min(40, $registryContradicting * 20);
    $rawScore = $baseScore + $googleAdjustment + $registryAdjustment;
    $calibration = apply_trust_calibrator([
        'source_transparency' => $transparency / 25,
        'evidence_coverage' => $coverageRate,
        'source_quality' => $averageQuality / 100,
        'independent_leads' => $corroborationRate,
        'sourcing_discipline' => $discipline / 20,
        'direct_support_rate' => $claimCount > 0 ? $directSupportedClaims / $claimCount : 0,
        'direct_conflict_rate' => $claimCount > 0 ? $directContradictedClaims / $claimCount : 0,
    ], max(1, min(100, (int) round($rawScore))));
    $score = $calibration['score'];

    if (!$qualityValues) {
        $score = min($score, 45);
    } elseif ($supportingReviews === 0 && $contradictingReviews === 0) {
        // Topic matches and research leads improve verification readiness, but
        // they cannot alone justify a high trust verdict.
        $score = min($score, 64);
    }
    if ($directContradictedClaims > 0) {
        $score = min($score, 49);
    } elseif ($claimCount > 0 && $directSupportedClaims < $claimCount) {
        // One reviewed claim cannot confer a high-trust score on the rest.
        $score = min($score, 69);
    }

    if ($directContradictedClaims > 0) {
        $label = 'Flagged — a selected claim conflicts with a direct check';
        $status = 'contradicted';
    } elseif ($claimCount > 0 && $directSupportedClaims === $claimCount && $score >= 70) {
        $label = 'Direct support found for each selected claim';
        $status = 'supported';
    } elseif ($qualityValues) {
        $label = 'Unverified — relevant leads need human review';
        $status = 'unverified';
    } else {
        $label = 'Insufficient evidence retrieved';
        $status = 'insufficient';
    }

    $confidencePoints = ($coverageRate * 50) + ($corroborationRate * 25) + (min(3, $supportingReviews + $contradictingReviews) / 3 * 25);
    $confidence = $confidencePoints >= 70 ? 'High' : ($confidencePoints >= 35 ? 'Moderate' : 'Low');
    $directCheckedClaims = $directSupportedClaims + $directContradictedClaims;
    if ($directCheckedClaims === 0) {
        $confidence = 'Low';
    } elseif ($claimCount > 0 && $directCheckedClaims < $claimCount && $confidence === 'High') {
        $confidence = 'Moderate';
    }

    return [
        'score' => $score,
        'label' => $label,
        'status' => $status,
        'confidence' => $confidence,
        'calibration_source' => $calibration['source'],
        'calibration_version' => $calibration['version'],
        'calibration_contributions' => $calibration['contributions'],
        'supporting_reviews' => $supportingReviews,
        'contradicting_reviews' => $contradictingReviews,
        'direct_supported_claims' => $directSupportedClaims,
        'direct_contradicted_claims' => $directContradictedClaims,
        'base_score' => max(1, min(100, (int) round($baseScore))),
        'google_adjustment' => $googleAdjustment,
        'google_fact_checks' => $googleFactChecks,
        'google_match_count' => count($googleFactChecks),
        'registry_adjustment' => $registryAdjustment,
        'registry_checks' => $registryChecks,
        'covered_claims' => $coveredClaims,
        'claim_count' => $claimCount,
        'components' => [
            ['label' => 'Source transparency', 'value' => $transparency, 'maximum' => 25],
            ['label' => 'Evidence coverage', 'value' => $coverageComponent, 'maximum' => 20],
            ['label' => 'Source-type quality', 'value' => $qualityComponent, 'maximum' => 20],
            ['label' => 'Independent source leads', 'value' => $corroborationComponent, 'maximum' => 15],
            ['label' => 'Claim and sourcing discipline', 'value' => $disciplineComponent, 'maximum' => 20],
        ],
        'explanation' => 'This 1–100 estimate combines source transparency, claim coverage, source type, independent corroboration, detected sourcing problems, published fact-checks, and exact clinical-trial registry checks. A registered trial confirms metadata only—not treatment effectiveness. Topic matches do not count as proof.',
    ];
}

function render_highlighted_sentence(array $sentence): string
{
    $text = (string) ($sentence['text'] ?? '');
    $ranges = [];
    $weight = ['low' => 1, 'medium' => 2, 'high' => 3];

    foreach (($sentence['flags'] ?? []) as $flag) {
        foreach (($flag['spans'] ?? []) as $span) {
            $start = max(0, (int) ($span['start'] ?? 0));
            $end = min(strlen($text), (int) ($span['end'] ?? 0));
            if ($end <= $start) {
                continue;
            }
            $ranges[] = [
                'start' => $start,
                'end' => $end,
                'severity' => (string) ($flag['severity'] ?? 'low'),
                'label' => (string) ($flag['label'] ?? 'Review signal'),
            ];
        }
    }

    if (!$ranges) {
        return h($text);
    }

    $boundaries = [0, strlen($text)];
    foreach ($ranges as $range) {
        $boundaries[] = $range['start'];
        $boundaries[] = $range['end'];
    }
    $boundaries = array_values(array_unique($boundaries));
    sort($boundaries);

    $html = '';
    for ($i = 0, $count = count($boundaries) - 1; $i < $count; $i++) {
        $start = $boundaries[$i];
        $end = $boundaries[$i + 1];
        $segment = substr($text, $start, $end - $start);
        $active = array_values(array_filter($ranges, static fn(array $range): bool => $range['start'] < $end && $range['end'] > $start));
        if (!$active) {
            $html .= h($segment);
            continue;
        }
        usort($active, static fn(array $a, array $b): int => ($weight[$b['severity']] ?? 0) <=> ($weight[$a['severity']] ?? 0));
        $chosen = $active[0];
        $labels = implode('; ', array_values(array_unique(array_column($active, 'label'))));
        $html .= '<mark class="scan-mark scan-mark-' . h($chosen['severity']) . '" title="' . h($labels) . '">' . h($segment) . '</mark>';
    }

    return $html;
}

function app_header(string $title, string $active = ''): void
{
    $items = [
        'dashboard' => ['/app/', 'Dashboard'],
        'new' => ['/app/new.php', 'New Analysis'],
        'reports' => ['/app/history.php', 'My Reports'],
        'models' => ['/app/model-lab.php', 'Model Lab'],
    ];
    $stylesheetPath = __DIR__ . '/../public/assets/app.css';
    $stylesheetVersion = is_file($stylesheetPath) ? (string) filemtime($stylesheetPath) : '0.12.0';
    $themeScriptPath = __DIR__ . '/../public/assets/theme.js';
    $themeScriptVersion = is_file($themeScriptPath) ? (string) filemtime($themeScriptPath) : '0.12.0';
    ?>
    <!doctype html>
    <html lang="en">
    <head>
        <meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <script>
            (() => {
                try {
                    const saved = localStorage.getItem('verilens-theme');
                    const theme = saved === 'midnight' || saved === 'light'
                        ? saved
                        : (matchMedia('(prefers-color-scheme: dark)').matches ? 'midnight' : 'light');
                    document.documentElement.dataset.theme = theme;
                    document.documentElement.style.colorScheme = theme === 'midnight' ? 'dark' : 'light';
                } catch (_) {}
            })();
        </script>
        <title><?= h($title) ?> — VeriLens</title>
        <link rel="preconnect" href="https://fonts.googleapis.com">
        <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
        <link href="https://fonts.googleapis.com/css2?family=Newsreader:opsz,wght@6..72,500;6..72,600&family=Inter:wght@400;500;600;700&family=IBM+Plex+Mono:wght@500&display=swap" rel="stylesheet">
        <link rel="stylesheet" href="/assets/app.css?v=<?= h($stylesheetVersion) ?>">
        <script src="/assets/theme.js?v=<?= h($themeScriptVersion) ?>" defer></script>
    </head>
    <body class="app-body">
    <a class="skip-link" href="#main-content">Skip to main content</a>
    <div class="app-shell">
        <aside class="sidebar" aria-label="Application navigation">
            <a class="brand" href="/" aria-label="VeriLens home"><span class="brand-mark">V</span><span>VeriLens</span></a>
            <nav class="side-nav">
                <?php foreach ($items as $key => [$href, $label]): ?>
                    <a href="<?= $href ?>" class="<?= $active === $key ? 'active' : '' ?>"><?= h($label) ?></a>
                <?php endforeach; ?>
            </nav>
            <div class="sidebar-note">
                <strong>Local prototype</strong>
                <span>Public evidence search is available.</span>
            </div>
        </aside>
        <div class="app-stage">
            <header class="topbar">
                <a class="mobile-brand" href="/">VeriLens</a>
                <div class="topbar-actions">
                    <button class="theme-toggle" type="button" data-theme-toggle aria-pressed="false" aria-label="Switch to midnight mode">
                        <span class="theme-toggle-icon" aria-hidden="true"><i></i></span>
                        <span data-theme-label>Midnight</span>
                    </button>
                    <span class="prototype-pill">Prototype</span>
                </div>
            </header>
            <main id="main-content" class="main-content">
    <?php
}

function app_footer(): void
{
    ?>
            </main>
        </div>
    </div>
    </body>
    </html>
    <?php
}
