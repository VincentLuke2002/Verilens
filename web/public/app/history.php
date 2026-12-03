<?php
require_once __DIR__ . '/../../src/bootstrap.php';
$reports = db()->query('SELECT s.*, COUNT(c.id) AS claim_count FROM submissions s LEFT JOIN claims c ON c.submission_id = s.id GROUP BY s.id ORDER BY s.created_at DESC')->fetchAll();
app_header('My Reports', 'reports');
?>
<div class="page-head"><div><span class="eyebrow">Saved analyses</span><h1>My Reports</h1><p>Reports stored in the local Docker database.</p></div><a class="btn btn-primary" href="/app/new.php">New Analysis</a></div>
<section class="card panel">
    <?php if (!$reports): ?><div class="notice">Completed analyses will appear here.</div><?php else: ?>
        <div class="report-list">
            <?php foreach ($reports as $report): ?>
                <article class="report-row"><div><h3><?= h($report['title']) ?></h3><p><?= (int) $report['claim_count'] ?> claims · <?= h(date('M j, Y, g:i a', strtotime($report['created_at']))) ?></p></div><span class="badge badge-insufficient"><?= h($report['report_state']) ?></span><a class="btn btn-secondary" href="/app/report.php?id=<?= (int) $report['id'] ?>">View Report</a></article>
            <?php endforeach; ?>
        </div>
    <?php endif; ?>
</section>
<?php app_footer(); ?>

