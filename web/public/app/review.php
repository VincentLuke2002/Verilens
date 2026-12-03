<?php
require_once __DIR__ . '/../../src/bootstrap.php';

$pending = $_SESSION['pending_analysis'] ?? null;
if (!is_array($pending)) {
    header('Location: /app/new.php');
    exit;
}

$analysis = $pending['analysis'];
$error = '';

if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    verify_csrf();
    $approvedText = trim((string) ($_POST['approved_text'] ?? ''));
    $postedClaims = $_POST['claims'] ?? [];
    $selected = $_POST['selected'] ?? [];

    if (mb_strlen($approvedText) < 20) {
        $error = 'The approved text must contain at least 20 characters.';
    } else {
        try {
            $submissionId = create_report_from_pending($pending, $approvedText, $postedClaims, $selected);
            unset($_SESSION['pending_analysis']);
            header('Location: /app/report.php?id=' . $submissionId);
            exit;
        } catch (Throwable $exception) {
            $error = 'The report could not be saved. Please try again.';
        }
    }
}

app_header('Review Analysis', 'new');
?>
<div class="page-head"><div><span class="eyebrow">Steps 2 and 3 of 4</span><h1>Review the scan</h1><p>Correct extracted text, inspect the preliminary findings, and choose candidate claims for the report.</p></div></div>
<div class="stepper"><span>1. Submit</span><span class="active">2. Review text</span><span class="active">3. Review claims</span><span>4. Report</span></div>

<?php if ($error): ?><p class="error-box" role="alert"><?= h($error) ?></p><?php endif; ?>

<form method="post">
    <input type="hidden" name="csrf_token" value="<?= h(csrf_token()) ?>">
    <section class="card analysis-form">
        <div class="field"><label for="approved_text">Normalized text</label><textarea class="textarea" id="approved_text" name="approved_text" required><?= h($analysis['normalized_text']) ?></textarea><small>Your corrections are saved with the report.</small></div>
        <?php if (!empty($pending['extraction'])): ?>
            <div class="extraction-summary">
                <div><strong><?= h($pending['extraction']['filename'] ?? 'Uploaded file') ?></strong><span><?= h($pending['extraction']['extraction_method'] ?? 'File extraction') ?></span></div>
                <?php if (isset($pending['extraction']['ocr_confidence'])): ?><span class="badge badge-factual">OCR <?= h((string) $pending['extraction']['ocr_confidence']) ?>%</span><?php endif; ?>
            </div>
            <?php if (!empty($pending['extraction']['source_url'])): ?>
                <div class="article-metadata">
                    <div><span>Publisher</span><strong><?= h($pending['extraction']['publisher'] ?? 'Not identified') ?></strong></div>
                    <div><span>Author</span><strong><?= h($pending['extraction']['author'] ?? 'Not identified') ?></strong></div>
                    <div><span>Published</span><strong><?= h($pending['extraction']['publication_date'] ?? 'Not identified') ?></strong></div>
                    <a href="<?= h($pending['extraction']['source_url']) ?>" target="_blank" rel="noopener noreferrer">Open original article</a>
                </div>
            <?php endif; ?>
            <?php foreach (($pending['extraction']['warnings'] ?? []) as $warning): ?><p class="notice warning"><?= h($warning) ?></p><?php endforeach; ?>
        <?php endif; ?>
    </section>

    <?php $summary = $analysis['scan_summary'] ?? []; $metrics = $analysis['document_metrics'] ?? []; ?>
    <section class="scan-overview">
        <div class="card scan-stat"><strong><?= h((string) ($summary['sentences_scanned'] ?? 0)) ?></strong><span>Sentences scanned</span></div>
        <div class="card scan-stat"><strong><?= h((string) ($summary['total_flags'] ?? 0)) ?></strong><span>Review signals</span></div>
        <div class="card scan-stat"><strong><?= h((string) ($summary['high_priority_sentences'] ?? 0)) ?></strong><span>High-priority sentences</span></div>
        <div class="card scan-stat"><strong><?= h((string) ($metrics['estimated_grade_level'] ?? 0)) ?></strong><span>Estimated grade level</span></div>
    </section>

    <?php $contentAssessment = $analysis['content_assessment'] ?? []; ?>
    <?php if ($contentAssessment): ?>
        <section class="content-warning compact warning-<?= h(strtolower($contentAssessment['warning_level'] ?? 'low')) ?>" role="status">
            <div class="content-warning-head"><div><span class="eyebrow"><?= h($contentAssessment['content_format'] ?? 'Content') ?> assessment</span><h2><?= h($contentAssessment['warning_title'] ?? 'Verification recommended') ?></h2></div><span class="factual-status"><?= h($contentAssessment['factual_status'] ?? 'Not factually verified') ?></span></div>
            <p><?= h($contentAssessment['warning_message'] ?? '') ?></p>
            <?php if (!empty($contentAssessment['detected_tactics'])): ?><div class="tactic-list"><strong>Detected review signals:</strong><?php foreach ($contentAssessment['detected_tactics'] as $tactic): ?><span><?= h($tactic) ?></span><?php endforeach; ?></div><?php endif; ?>
        </section>
    <?php endif; ?>

    <div class="panel-head" style="margin-top:32px"><div><h2>Candidate claims</h2><p class="muted">Select and edit the statements you want to carry into the report.</p></div></div>
    <div class="claim-list">
        <?php foreach ($analysis['claims'] as $index => $claim): ?>
            <?php $typeClass = strtolower(str_replace(' ', '-', $claim['claim_type'])); ?>
            <article class="card claim-card">
                <div class="claim-top">
                    <input type="checkbox" id="selected-<?= $index ?>" name="selected[<?= $index ?>]" value="1" <?= $claim['selected'] ? 'checked' : '' ?>>
                    <div class="claim-fields">
                        <div class="claim-meta"><label for="claim-<?= $index ?>">Claim <?= $index + 1 ?></label><span class="badge badge-<?= h($typeClass) ?>"><?= h($claim['claim_type']) ?></span></div>
                        <textarea class="input" id="claim-<?= $index ?>" name="claims[<?= $index ?>]" rows="3"><?= h($claim['text']) ?></textarea>
                        <div class="source-sentence"><strong>Source sentence:</strong> <?= h($claim['source_sentence']) ?></div>
                        <div class="claim-scan-meta">
                            <span>Checkworthiness: <strong><?= h((string) ($claim['checkworthiness'] ?? 0)) ?>/100</strong></span>
                            <span>Review priority: <strong><?= h($claim['review_priority'] ?? 'Low') ?></strong></span>
                        </div>
                        <?php if (!empty($claim['concerns'])): ?><div class="mini-findings"><strong>Detected concerns</strong><ul><?php foreach ($claim['concerns'] as $concern): ?><li><?= h($concern) ?></li><?php endforeach; ?></ul></div><?php endif; ?>
                        <?php if (!empty($claim['missing_context'])): ?><div class="mini-findings context-findings"><strong>Questions to verify</strong><ul><?php foreach ($claim['missing_context'] as $question): ?><li><?= h($question) ?></li><?php endforeach; ?></ul></div><?php endif; ?>
                    </div>
                </div>
            </article>
        <?php endforeach; ?>
    </div>
    <p class="notice warning" style="margin-top:18px"><?= h($analysis['limitation']) ?></p>
    <div class="form-actions" style="margin-top:24px"><a class="btn btn-secondary" href="/app/new.php">Start Over</a><button class="btn btn-primary" type="submit">Create Report</button></div>
</form>
<?php app_footer(); ?>
