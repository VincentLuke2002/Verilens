<?php
declare(strict_types=1);

require_once __DIR__ . '/../../src/bootstrap.php';

if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    verify_csrf();
}
$pdo = db();
$claimLabels = ['factual', 'opinion', 'prediction', 'interpretation', 'non_claim'];
$languages = ['en' => 'English', 'tl' => 'Filipino', 'tl-en' => 'Taglish', 'und' => 'Unspecified'];
$notice = $_SESSION['model_lab_notice'] ?? null;
$error = $_SESSION['model_lab_error'] ?? null;
unset($_SESSION['model_lab_notice'], $_SESSION['model_lab_error']);

if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    $action = (string) ($_POST['action'] ?? '');
    try {
        if ($action === 'label_claim') {
            $submissionId = filter_var($_POST['submission_id'] ?? null, FILTER_VALIDATE_INT);
            $sentenceIndex = filter_var($_POST['sentence_index'] ?? null, FILTER_VALIDATE_INT);
            $label = (string) ($_POST['label'] ?? '');
            $language = (string) ($_POST['language'] ?? 'und');
            if (!$submissionId || $sentenceIndex === false || !in_array($label, $claimLabels, true) || !isset($languages[$language])) {
                throw new InvalidArgumentException('Choose a valid sentence label and language.');
            }
            $statement = $pdo->prepare('SELECT analysis_json FROM detailed_analyses WHERE submission_id = ?');
            $statement->execute([$submissionId]);
            $row = $statement->fetch();
            $analysis = $row ? json_decode((string) $row['analysis_json'], true) : null;
            $sentences = is_array($analysis) ? ($analysis['sentences'] ?? []) : [];
            $sentence = null;
            foreach ($sentences as $candidate) {
                if ((int) ($candidate['index'] ?? -1) === (int) $sentenceIndex) {
                    $sentence = trim((string) ($candidate['text'] ?? ''));
                    break;
                }
            }
            if (!$sentence) {
                throw new InvalidArgumentException('The selected sentence no longer exists in that report.');
            }
            $save = $pdo->prepare(<<<'SQL'
                INSERT INTO claim_annotations (submission_id, sentence_index, sentence_text, label, language, reviewer_notes)
                VALUES (?, ?, ?, ?, ?, ?)
                ON DUPLICATE KEY UPDATE sentence_text = VALUES(sentence_text), label = VALUES(label),
                    language = VALUES(language), reviewer_notes = VALUES(reviewer_notes)
            SQL);
            $save->execute([$submissionId, $sentenceIndex, $sentence, $label, $language, trim((string) ($_POST['reviewer_notes'] ?? '')) ?: null]);
            $_SESSION['model_lab_notice'] = 'Sentence annotation saved.';
        } elseif ($action === 'label_evidence') {
            $evidenceId = filter_var($_POST['evidence_id'] ?? null, FILTER_VALIDATE_INT);
            $relevantRaw = (string) ($_POST['relevant'] ?? '');
            $language = (string) ($_POST['language'] ?? 'und');
            if (!$evidenceId || !in_array($relevantRaw, ['0', '1'], true) || !isset($languages[$language])) {
                throw new InvalidArgumentException('Choose a valid evidence decision and language.');
            }
            $exists = $pdo->prepare('SELECT id FROM evidence WHERE id = ?');
            $exists->execute([$evidenceId]);
            if (!$exists->fetchColumn()) {
                throw new InvalidArgumentException('The selected evidence item no longer exists.');
            }
            $save = $pdo->prepare(<<<'SQL'
                INSERT INTO evidence_annotations (evidence_id, relevant, language, reviewer_notes)
                VALUES (?, ?, ?, ?)
                ON DUPLICATE KEY UPDATE relevant = VALUES(relevant), language = VALUES(language),
                    reviewer_notes = VALUES(reviewer_notes)
            SQL);
            $save->execute([$evidenceId, (int) $relevantRaw, $language, trim((string) ($_POST['reviewer_notes'] ?? '')) ?: null]);
            $_SESSION['model_lab_notice'] = 'Evidence annotation saved.';
        } elseif ($action === 'review_trust') {
            $submissionId = filter_var($_POST['submission_id'] ?? null, FILTER_VALIDATE_INT);
            $score = filter_var($_POST['target_score'] ?? null, FILTER_VALIDATE_INT);
            $featureNames = ['source_transparency', 'evidence_coverage', 'source_quality', 'independent_leads', 'sourcing_discipline', 'direct_support_rate', 'direct_conflict_rate'];
            $features = [];
            foreach ($featureNames as $name) {
                $value = filter_var($_POST[$name] ?? null, FILTER_VALIDATE_FLOAT);
                if ($value === false || $value < 0 || $value > 100) {
                    throw new InvalidArgumentException('Every trust component must be between 0 and 100.');
                }
                $features[] = round($value / 100, 4);
            }
            if (!$submissionId || $score === false || $score < 1 || $score > 100) {
                throw new InvalidArgumentException('The reviewed evidence estimate must be between 1 and 100.');
            }
            $exists = $pdo->prepare('SELECT id FROM submissions WHERE id = ?');
            $exists->execute([$submissionId]);
            if (!$exists->fetchColumn()) {
                throw new InvalidArgumentException('The selected report no longer exists.');
            }
            $save = $pdo->prepare(<<<'SQL'
                INSERT INTO trust_reviews
                    (submission_id, target_score, source_transparency, evidence_coverage, source_quality,
                     independent_leads, sourcing_discipline, direct_support_rate, direct_conflict_rate, reviewer_notes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON DUPLICATE KEY UPDATE target_score = VALUES(target_score), source_transparency = VALUES(source_transparency),
                    evidence_coverage = VALUES(evidence_coverage), source_quality = VALUES(source_quality),
                    independent_leads = VALUES(independent_leads), sourcing_discipline = VALUES(sourcing_discipline),
                    direct_support_rate = VALUES(direct_support_rate), direct_conflict_rate = VALUES(direct_conflict_rate),
                    reviewer_notes = VALUES(reviewer_notes)
            SQL);
            $save->execute(array_merge([$submissionId, $score], $features, [trim((string) ($_POST['reviewer_notes'] ?? '')) ?: null]));
            $_SESSION['model_lab_notice'] = 'Trust-score review saved.';
        } elseif ($action === 'export_files') {
            $target = '/training/data';
            if (!is_dir($target) || !is_writable($target)) {
                throw new RuntimeException('The training data directory is not writable. Recreate the web container so the training/data volume is mounted.');
            }
            $written = [];
            foreach (['claim' => 'claim_raw.jsonl', 'evidence' => 'evidence_raw.jsonl', 'trust' => 'trust_reviews.jsonl'] as $dataset => $filename) {
                $rows = training_dataset_rows($pdo, $dataset);
                if ($rows) {
                    $temporary = $target . '/.' . $filename . '.tmp';
                    if (file_put_contents($temporary, training_jsonl($rows), LOCK_EX) === false || !rename($temporary, $target . '/' . $filename)) {
                        @unlink($temporary);
                        throw new RuntimeException('Could not write ' . $filename . '.');
                    }
                    $written[] = $filename;
                }
            }
            if (!$written) {
                throw new RuntimeException('Review at least one item before exporting datasets.');
            }
            $_SESSION['model_lab_notice'] = 'Exported ' . implode(', ', $written) . ' to training/data.';
        } else {
            throw new InvalidArgumentException('Unknown Model Lab action.');
        }
    } catch (Throwable $exception) {
        $_SESSION['model_lab_error'] = $exception->getMessage();
    }
    header('Location: /app/model-lab.php');
    exit;
}

$modelStatus = analysis_model_status();
$claimCounts = array_fill_keys($claimLabels, 0);
foreach ($pdo->query('SELECT label, COUNT(*) AS total FROM claim_annotations GROUP BY label')->fetchAll() as $row) {
    $claimCounts[(string) $row['label']] = (int) $row['total'];
}
$evidenceCounts = ['relevant' => 0, 'irrelevant' => 0];
foreach ($pdo->query('SELECT relevant, COUNT(*) AS total FROM evidence_annotations GROUP BY relevant')->fetchAll() as $row) {
    $evidenceCounts[(int) $row['relevant'] === 1 ? 'relevant' : 'irrelevant'] = (int) $row['total'];
}
$trustCount = (int) $pdo->query('SELECT COUNT(*) FROM trust_reviews')->fetchColumn();

$existingClaims = [];
foreach ($pdo->query('SELECT submission_id, sentence_index FROM claim_annotations')->fetchAll() as $row) {
    $existingClaims[(int) $row['submission_id'] . ':' . (int) $row['sentence_index']] = true;
}
$claimCandidates = [];
$analysisRows = $pdo->query('SELECT d.submission_id, s.title FROM detailed_analyses d INNER JOIN submissions s ON s.id = d.submission_id ORDER BY d.id')->fetchAll();
$analysisQuery = $pdo->prepare('SELECT analysis_json FROM detailed_analyses WHERE submission_id = ?');
foreach ($analysisRows as $row) {
    $analysisQuery->execute([$row['submission_id']]);
    $analysis = json_decode((string) $analysisQuery->fetchColumn(), true);
    if (!is_array($analysis)) {
        continue;
    }
    $defaultLanguage = (string) ($analysis['language_analysis']['language_code'] ?? 'und');
    if (!isset($languages[$defaultLanguage])) {
        $defaultLanguage = 'und';
    }
    foreach (($analysis['sentences'] ?? []) as $sentence) {
        $index = (int) ($sentence['index'] ?? -1);
        $text = trim((string) ($sentence['text'] ?? ''));
        if ($index < 0 || $text === '' || isset($existingClaims[(int) $row['submission_id'] . ':' . $index])) {
            continue;
        }
        $claimCandidates[] = [
            'submission_id' => (int) $row['submission_id'], 'sentence_index' => $index,
            'title' => (string) $row['title'], 'text' => $text,
            'suggested' => (string) ($sentence['claim_type'] ?? 'Unclassified'), 'language' => $defaultLanguage,
        ];
        if (count($claimCandidates) >= 8) {
            break 2;
        }
    }
}

$evidenceCandidates = $pdo->query(<<<'SQL'
    SELECT e.id, e.source_title, e.evidence_passage, e.provider, e.relevance_score,
           c.claim_text, s.title AS report_title
    FROM evidence e
    INNER JOIN claims c ON c.id = e.claim_id
    INNER JOIN submissions s ON s.id = c.submission_id
    LEFT JOIN evidence_annotations a ON a.evidence_id = e.id
    WHERE a.id IS NULL
    ORDER BY e.id DESC LIMIT 8
SQL)->fetchAll();
$reports = $pdo->query('SELECT s.id, s.title FROM submissions s LEFT JOIN trust_reviews t ON t.submission_id = s.id WHERE t.id IS NULL ORDER BY s.id DESC LIMIT 12')->fetchAll();

$claimReady = min($claimCounts) >= 20;
$evidenceReady = $evidenceCounts['relevant'] >= 20 && $evidenceCounts['irrelevant'] >= 20;
$trustReady = $trustCount >= 50;

app_header('Model Lab', 'models');
?>
<div class="page-head"><div><span class="eyebrow">Human-reviewed training workflow</span><h1>Training &amp; Model Lab</h1><p>Label real report content, export auditable datasets, and promote only models that pass validation.</p></div></div>
<?php if ($notice): ?><p class="notice evidence-success" role="status"><?= h($notice) ?></p><?php endif; ?>
<?php if ($error): ?><p class="error-box" role="alert"><?= h($error) ?></p><?php endif; ?>
<?php if (empty($modelStatus['available'])): ?><p class="notice warning" role="status">The analysis API is unavailable. Model status cannot be checked; this does not mean a model needs retraining. Start or check the API container, then refresh.</p><?php endif; ?>

<section class="model-status-grid" aria-label="Model runtime status">
    <?php foreach (['claim_model' => 'Claim model', 'evidence_model' => 'Evidence model'] as $key => $label): $loaded = !empty($modelStatus[$key]['loaded']); ?>
        <article class="card model-status-card <?= $loaded ? 'is-ready' : 'is-locked' ?>"><span><?= h($label) ?></span><strong><?= $loaded ? 'Loaded' : 'Not loaded' ?></strong><small><?= h($loaded ? (($modelStatus[$key]['version'] ?? 'Version available')) : 'Needs a passing promoted artifact') ?></small></article>
    <?php endforeach; ?>
    <?php
    $webActive = !empty($modelStatus['public_web_discovery']['active']);
    $webLabel = empty($modelStatus['available']) ? 'Unavailable' : ($webActive ? 'Active' : (!empty($modelStatus['public_web_discovery']['configured']) ? 'Locked' : 'Disabled'));
    ?>
    <article class="card model-status-card <?= $webActive ? 'is-ready' : 'is-locked' ?>"><span>Public-web discovery</span><strong><?= h($webLabel) ?></strong><small><?= h((string) ($modelStatus['public_web_discovery']['reason_inactive'] ?? ($webActive ? 'GDELT gate is ready.' : 'Check the API connection and discovery configuration.'))) ?></small></article>
</section>

<section class="card panel model-progress-panel">
    <div class="panel-head"><div><span class="eyebrow">Release prerequisites</span><h2>Annotation coverage</h2></div><form method="post"><input type="hidden" name="csrf_token" value="<?= h(csrf_token()) ?>"><input type="hidden" name="action" value="export_files"><button class="btn btn-primary" type="submit">Export reviewed datasets</button></form></div>
    <div class="model-progress-grid">
        <article><strong><?= array_sum($claimCounts) ?>/100+</strong><span>Claim labels</span><small><?= $claimReady ? 'Minimum distribution reached' : 'Need 20 per label' ?></small></article>
        <article><strong><?= $evidenceCounts['relevant'] ?> / <?= $evidenceCounts['irrelevant'] ?></strong><span>Relevant / irrelevant</span><small><?= $evidenceReady ? 'Minimum balance reached' : 'Need at least 20 of each' ?></small></article>
        <article><strong><?= $trustCount ?>/50</strong><span>Trust reviews</span><small><?= $trustReady ? 'Minimum reached' : 'Independent review still required' ?></small></article>
    </div>
    <div class="label-distribution"><?php foreach ($claimCounts as $label => $count): ?><span><strong><?= h(ucfirst(str_replace('_', ' ', $label))) ?></strong><?= $count ?>/20</span><?php endforeach; ?></div>
    <p class="muted">Minimum counts do not guarantee promotion. Group-safe validation metrics must still pass.</p>
    <div class="dataset-actions"><a class="btn btn-secondary" href="/app/model-export.php?dataset=claim">Download claim JSONL</a><a class="btn btn-secondary" href="/app/model-export.php?dataset=evidence">Download evidence JSONL</a><a class="btn btn-secondary" href="/app/model-export.php?dataset=trust">Download trust JSONL</a></div>
</section>

<section class="card panel">
    <div class="panel-head"><div><span class="eyebrow">Queue 1</span><h2>Classify report sentences</h2><p class="muted">The scanner suggestion is context only. Choose the meaning you would defend during adjudication.</p></div></div>
    <?php if (!$claimCandidates): ?><p class="notice">No unlabeled report sentences remain in the current queue.</p><?php endif; ?>
    <div class="annotation-list">
        <?php foreach ($claimCandidates as $candidate): ?>
            <form class="annotation-row" method="post"><input type="hidden" name="csrf_token" value="<?= h(csrf_token()) ?>"><input type="hidden" name="action" value="label_claim"><input type="hidden" name="submission_id" value="<?= $candidate['submission_id'] ?>"><input type="hidden" name="sentence_index" value="<?= $candidate['sentence_index'] ?>">
                <div class="annotation-copy"><span><?= h($candidate['title']) ?> · Scanner: <?= h($candidate['suggested']) ?></span><strong><?= h($candidate['text']) ?></strong></div>
                <label>Human label<select class="input" name="label" required><option value="">Choose…</option><?php foreach ($claimLabels as $label): ?><option value="<?= h($label) ?>"><?= h(ucfirst(str_replace('_', ' ', $label))) ?></option><?php endforeach; ?></select></label>
                <label>Language<select class="input" name="language"><?php foreach ($languages as $code => $name): ?><option value="<?= h($code) ?>" <?= $candidate['language'] === $code ? 'selected' : '' ?>><?= h($name) ?></option><?php endforeach; ?></select></label>
                <button class="btn btn-secondary" type="submit">Save label</button>
            </form>
        <?php endforeach; ?>
    </div>
</section>

<section class="card panel">
    <div class="panel-head"><div><span class="eyebrow">Queue 2</span><h2>Judge retrieved evidence</h2><p class="muted">Relevant means the source directly helps evaluate the exact claim—not merely the same topic.</p></div></div>
    <?php if (!$evidenceCandidates): ?><p class="notice">Retrieve evidence in a report to create review candidates.</p><?php endif; ?>
    <div class="annotation-list">
        <?php foreach ($evidenceCandidates as $candidate): ?>
            <form class="annotation-row evidence-annotation-row" method="post"><input type="hidden" name="csrf_token" value="<?= h(csrf_token()) ?>"><input type="hidden" name="action" value="label_evidence"><input type="hidden" name="evidence_id" value="<?= (int) $candidate['id'] ?>">
                <div class="annotation-copy"><span><?= h($candidate['provider']) ?> · Current relevance <?= (int) $candidate['relevance_score'] ?>/100</span><strong><?= h($candidate['claim_text']) ?></strong><p><?= h($candidate['source_title']) ?> — <?= h($candidate['evidence_passage']) ?></p></div>
                <label>Decision<select class="input" name="relevant" required><option value="">Choose…</option><option value="1">Relevant</option><option value="0">Irrelevant / topic-only</option></select></label>
                <label>Language<select class="input" name="language"><?php foreach ($languages as $code => $name): ?><option value="<?= h($code) ?>"><?= h($name) ?></option><?php endforeach; ?></select></label>
                <button class="btn btn-secondary" type="submit">Save decision</button>
            </form>
        <?php endforeach; ?>
    </div>
</section>

<section class="card panel">
    <div class="panel-head"><div><span class="eyebrow">Queue 3</span><h2>Review an evidence estimate</h2><p class="muted">Score evidence adequacy, not whether you personally agree with the article.</p></div></div>
    <?php if (!$reports): ?><p class="notice">All saved reports already have a trust review.</p><?php else: ?>
    <form class="trust-review-form" method="post"><input type="hidden" name="csrf_token" value="<?= h(csrf_token()) ?>"><input type="hidden" name="action" value="review_trust">
        <label class="field"><span>Report</span><select class="input" name="submission_id" required><?php foreach ($reports as $report): ?><option value="<?= (int) $report['id'] ?>"><?= h($report['title']) ?></option><?php endforeach; ?></select></label>
        <label class="field"><span>Reviewed estimate (1–100)</span><input class="input" type="number" name="target_score" min="1" max="100" required></label>
        <div class="trust-feature-grid"><?php foreach (['source_transparency' => 'Source transparency', 'evidence_coverage' => 'Evidence coverage', 'source_quality' => 'Source quality', 'independent_leads' => 'Independent leads', 'sourcing_discipline' => 'Sourcing discipline', 'direct_support_rate' => 'Direct support rate', 'direct_conflict_rate' => 'Direct conflict rate'] as $name => $label): ?><label class="field"><span><?= h($label) ?> (%)</span><input class="input" type="number" name="<?= h($name) ?>" min="0" max="100" required></label><?php endforeach; ?></div>
        <label class="field"><span>Reviewer notes</span><textarea class="input" name="reviewer_notes" rows="3" placeholder="Explain the evidence limits and scoring judgment."></textarea></label>
        <div class="form-actions"><button class="btn btn-primary" type="submit">Save trust review</button></div>
    </form>
    <?php endif; ?>
</section>

<section class="card panel model-command-panel"><span class="eyebrow">After the counters are ready</span><h2>Train and promote</h2><p>Export the datasets, then run the command below from the project directory. Promotion remains blocked unless every artifact passes its validation gate.</p><code>powershell -ExecutionPolicy Bypass -File training/run_training.ps1</code><p><a href="/app/model-lab.php">Refresh runtime status</a> after promotion.</p></section>
<?php app_footer(); ?>

