<?php
require_once __DIR__ . '/../../src/bootstrap.php';

$pdo = db();
$total = (int) $pdo->query('SELECT COUNT(*) FROM submissions')->fetchColumn();
$claimCount = (int) $pdo->query('SELECT COUNT(*) FROM claims')->fetchColumn();
$insufficient = (int) $pdo->query("SELECT COUNT(*) FROM claims WHERE assessment = 'Insufficient Evidence'")->fetchColumn();
$reports = $pdo->query('SELECT s.*, COUNT(c.id) AS claim_count FROM submissions s LEFT JOIN claims c ON c.submission_id = s.id GROUP BY s.id ORDER BY s.created_at DESC LIMIT 6')->fetchAll();

app_header('Dashboard', 'dashboard');
?>
<div class="page-head">
    <div><span class="eyebrow">Workspace</span><h1>Dashboard</h1><p>Review recent analyses or begin with new content.</p></div>
    <a class="btn btn-primary" href="/app/new.php">New Analysis</a>
</div>

<div class="stats">
    <div class="card stat"><strong><?= $total ?></strong><span>Total analyses</span></div>
    <div class="card stat"><strong><?= $claimCount ?></strong><span>Claims reviewed</span></div>
    <div class="card stat"><strong><?= $insufficient ?></strong><span>Need external evidence</span></div>
</div>

<section class="card panel">
    <div class="panel-head"><h2>Recent analyses</h2><a class="btn btn-secondary" href="/app/history.php">View all</a></div>
    <?php if (!$reports): ?>
        <div class="notice">No reports yet. Submit text to create your first explainable analysis.</div>
    <?php else: ?>
        <div class="report-list">
            <?php foreach ($reports as $report): ?>
                <article class="report-row">
                    <div><h3><?= h($report['title']) ?></h3><p><?= h((string) $report['claim_count']) ?> claims · <?= h(date('M j, Y', strtotime($report['created_at']))) ?></p></div>
                    <span class="badge badge-insufficient"><?= h($report['report_state']) ?></span>
                    <a class="btn btn-secondary" href="/app/report.php?id=<?= (int) $report['id'] ?>">View Report</a>
                </article>
            <?php endforeach; ?>
        </div>
    <?php endif; ?>
</section>
<?php app_footer(); ?>

