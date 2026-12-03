<?php
require_once __DIR__ . '/../../src/bootstrap.php';

$asyncRequest = ($_SERVER['HTTP_X_VERILENS_ASYNC'] ?? '') === '1';
$responseError = null;

function evidence_request_error(string $message, int $status): never
{
    http_response_code($status);
    if (($_SERVER['HTTP_X_VERILENS_ASYNC'] ?? '') === '1') {
        header('Content-Type: application/json; charset=utf-8');
        echo json_encode(['ok' => false, 'message' => $message]);
    } else {
        echo h($message);
    }
    exit;
}

if ($_SERVER['REQUEST_METHOD'] !== 'POST') {
    header('Location: /app/history.php');
    exit;
}

$providedToken = $_POST['csrf_token'] ?? '';
if (!is_string($providedToken) || !hash_equals(csrf_token(), $providedToken)) {
    evidence_request_error('The form expired. Refresh the report and try again.', 419);
}
set_time_limit(190);
$submissionId = filter_input(INPUT_POST, 'submission_id', FILTER_VALIDATE_INT);
if (!$submissionId) {
    evidence_request_error('A valid report is required.', 422);
}

$submissionStatement = db()->prepare('SELECT title, approved_text FROM submissions WHERE id = ?');
$submissionStatement->execute([$submissionId]);
$submission = $submissionStatement->fetch();
if (!$submission) {
    evidence_request_error('Report not found.', 404);
}
$evidenceContext = trim((string) $submission['title']) . ".\n" . mb_substr((string) $submission['approved_text'], 0, 3500);

$claimStatement = db()->prepare('SELECT * FROM claims WHERE submission_id = ? ORDER BY position_index');
$claimStatement->execute([$submissionId]);
$claims = $claimStatement->fetchAll();
if (!$claims) {
    if ($asyncRequest) {
        evidence_request_error('This report has no selected factual claims to search.', 422);
    }
    $_SESSION['evidence_error'] = 'This report has no selected factual claims to search.';
    header('Location: /app/report.php?id=' . $submissionId);
    exit;
}

try {
    $pdo = db();
    $lockName = 'verilens-evidence-' . $submissionId;
    $lock = $pdo->prepare('SELECT GET_LOCK(?, 0)');
    $lock->execute([$lockName]);
    $lockAcquired = (int) $lock->fetchColumn() === 1;
    if (!$lockAcquired) {
        throw new RuntimeException('Evidence retrieval is already running for this report. Wait for it to finish, then refresh the report.');
    }
    $searchableClaims = array_values(array_filter($claims, static function (array $claim): bool {
        $length = mb_strlen(trim((string) ($claim['claim_text'] ?? '')));
        return $length >= 15 && $length <= 1500;
    }));
    if (!$searchableClaims) {
        throw new RuntimeException('The selected claims are too short or too long to use as meaningful evidence searches.');
    }
    $resultByClaimId = [];
    $retrieval = retrieve_evidence_batch(array_column($searchableClaims, 'claim_text'), $evidenceContext);
    $results = $retrieval['results'] ?? [];
    foreach ($searchableClaims as $index => $searchableClaim) {
        $resultByClaimId[(int) $searchableClaim['id']] = $results[$index];
    }
    if (!array_filter($results, static fn(array $result): bool => $result['status'] !== 'failed')) {
        throw new RuntimeException('The evidence providers could not complete these searches. Existing evidence was preserved; please retry.');
    }
    $pdo->beginTransaction();
    $lockSubmission = $pdo->prepare('SELECT id FROM submissions WHERE id = ? FOR UPDATE');
    $lockSubmission->execute([$submissionId]);
    $insert = $pdo->prepare(
        'INSERT INTO evidence (claim_id, provider, source_type, source_title, source_url, publisher, evidence_passage, relationship, external_rating, published_at, caveat, source_quality, directness, relevance_score, relevance_method, relevance_model_version, verification_gate, corroborated_by_json) '
        . 'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)'
    );
    $clear = $pdo->prepare('DELETE FROM evidence WHERE claim_id = ?');
    $updateClaim = $pdo->prepare('UPDATE claims SET assessment = ?, explanation = ? WHERE id = ?');
    $saved = 0;
    $incomplete = count($claims) - count($searchableClaims);
    $serviceWarnings = [];
    $existingSources = $pdo->prepare('SELECT source_url FROM evidence WHERE claim_id = ?');

    foreach ($claims as $index => $claim) {
        $result = $resultByClaimId[(int) $claim['id']] ?? null;
        if ($result === null) {
            continue; // Unsearchable fragments must never erase prior evidence.
        }
        $complete = $result['status'] === 'complete';
        $seenUrls = [];
        if ($complete) {
            $clear->execute([(int) $claim['id']]);
        } else {
            $incomplete++;
            $existingSources->execute([(int) $claim['id']]);
            $seenUrls = array_fill_keys($existingSources->fetchAll(PDO::FETCH_COLUMN), true);
        }
        $itemsSaved = 0;
        foreach (($result['items'] ?? []) as $item) {
            $url = trim((string) ($item['url'] ?? ''));
            if (!str_starts_with($url, 'https://') || isset($seenUrls[$url])) {
                continue;
            }
            $seenUrls[$url] = true;
            $relationship = (string) ($item['relationship'] ?? 'context');
            if (!in_array($relationship, ['supports', 'contradicts', 'context'], true)) {
                $relationship = 'context';
            }
            $caveatParts = [(string) ($item['caveat'] ?? 'Confirm that this source addresses the same claim before relying on it.')];
            foreach (($item['provenance_notes'] ?? []) as $note) {
                if (is_string($note)) $caveatParts[] = $note;
            }
            if (!empty($item['integrity_status'])) $caveatParts[] = 'Publication status: ' . $item['integrity_status'] . '.';
            if (str_starts_with((string) ($item['open_access_url'] ?? ''), 'https://')) $caveatParts[] = 'Open access: ' . $item['open_access_url'];
            $relevanceMethod = trim((string) ($item['relevance_method'] ?? 'Transparent rules'));
            $relevanceVersion = trim((string) ($item['relevance_model_version'] ?? ''));
            $caveatParts[] = 'Relevance ranking: ' . $relevanceMethod
                . ($relevanceVersion !== '' ? ' (model ' . $relevanceVersion . ')' : '') . '.';
            if (!empty($item['verification_gate'])) {
                $caveatParts[] = 'Verification gate: ' . trim((string) $item['verification_gate']) . '.';
            }
            $corroboratedBy = array_values(array_filter(array_map(
                static fn(mixed $provider): string => trim((string) $provider),
                is_array($item['corroborated_by'] ?? null) ? $item['corroborated_by'] : []
            )));
            if ($corroboratedBy) {
                $caveatParts[] = 'Corroborating API leads: ' . implode(', ', $corroboratedBy) . '.';
            }
            $insert->execute([
                (int) $claim['id'],
                mb_substr((string) ($item['provider'] ?? 'Unknown'), 0, 120),
                mb_substr((string) ($item['source_type'] ?? 'Context'), 0, 80),
                mb_substr((string) ($item['title'] ?? 'Untitled source'), 0, 255),
                $url,
                ($item['publisher'] ?? null) !== null ? mb_substr((string) $item['publisher'], 0, 180) : null,
                (string) ($item['snippet'] ?? 'Open the source to review its relevance.'),
                $relationship,
                ($item['external_rating'] ?? null) !== null ? mb_substr((string) $item['external_rating'], 0, 160) : null,
                ($item['published_at'] ?? null) !== null ? mb_substr((string) $item['published_at'], 0, 40) : null,
                mb_substr(implode(' ', $caveatParts), 0, 12000),
                max(0, min(100, (int) ($item['source_quality'] ?? 50))),
                mb_substr((string) ($item['directness'] ?? 'Background context'), 0, 40),
                max(0, min(100, (int) ($item['relevance_score'] ?? 0))),
                mb_substr($relevanceMethod, 0, 120),
                $relevanceVersion !== '' ? mb_substr($relevanceVersion, 0, 120) : null,
                !empty($item['verification_gate']) ? mb_substr(trim((string) $item['verification_gate']), 0, 255) : null,
                $corroboratedBy ? json_encode($corroboratedBy, JSON_THROW_ON_ERROR | JSON_UNESCAPED_UNICODE) : null,
            ]);
            $itemsSaved++;
            $saved++;
        }
        foreach (($result['warnings'] ?? []) as $warning) {
            $warningText = (string) $warning;
            if (str_contains($warningText, 'could not be searched') || str_contains($warningText, 'is not enabled')) {
                $serviceWarnings[] = $warningText;
            }
        }
        if (!$complete) {
            $updateClaim->execute([
                'Evidence Search Incomplete',
                'Some providers could not complete this search. Existing leads were retained and any new leads added; retry to improve coverage.',
                (int) $claim['id'],
            ]);
        } elseif ($itemsSaved) {
            $updateClaim->execute([
                'Evidence Leads Retrieved',
                "$itemsSaved possible source" . ($itemsSaved === 1 ? '' : 's') . ' retrieved. Search relevance is not a factual verdict; review every source.',
                (int) $claim['id'],
            ]);
        } else {
            $updateClaim->execute([
                'No Evidence Leads Found',
                'The configured providers returned no matching source leads. This does not make the claim true or false.',
                (int) $claim['id'],
            ]);
        }
    }

    $pdo->commit();
    $_SESSION['evidence_notice'] = "$saved evidence lead" . ($saved === 1 ? '' : 's') . ' saved locally for review.';
    unset($_SESSION['evidence_warning']);
    if ($incomplete) {
        $serviceWarnings[] = "$incomplete claim search" . ($incomplete === 1 ? ' was' : 'es were') . ' incomplete or skipped. Previous evidence for these claims was retained.';
    }
    if ($serviceWarnings) {
        $_SESSION['evidence_warning'] = implode(' ', array_values(array_unique($serviceWarnings)));
    }
} catch (Throwable $exception) {
    if (isset($pdo) && $pdo instanceof PDO && $pdo->inTransaction()) {
        $pdo->rollBack();
    }
    $responseError = $exception instanceof RuntimeException
        ? $exception->getMessage()
        : 'Evidence retrieval could not finish because the results could not be saved. Please try again.';
    if (!$asyncRequest) {
        $_SESSION['evidence_error'] = $responseError;
    }
} finally {
    if (!empty($lockAcquired)) {
        $release = $pdo->prepare('SELECT RELEASE_LOCK(?)');
        $release->execute([$lockName]);
    }
}

$redirectUrl = '/app/report.php?id=' . $submissionId;
if ($asyncRequest) {
    header('Content-Type: application/json; charset=utf-8');
    if ($responseError !== null) {
        http_response_code(422);
        echo json_encode(['ok' => false, 'message' => $responseError]);
    } else {
        echo json_encode(['ok' => true, 'redirect' => $redirectUrl]);
    }
    exit;
}

header('Location: ' . $redirectUrl);
exit;
