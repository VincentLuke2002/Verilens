<?php
$stylesheetVersion = (string) (filemtime(__DIR__ . '/assets/app.css') ?: '0.12.0');
$themeScriptVersion = (string) (filemtime(__DIR__ . '/assets/theme.js') ?: '0.12.0');
?>
<!doctype html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="description" content="VeriLens helps users examine factual claims, evidence, and communication characteristics.">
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
    <title>VeriLens — Understand the claim. Examine the evidence.</title>
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=Newsreader:opsz,wght@6..72,500;6..72,600&family=Inter:wght@400;500;600;700&family=IBM+Plex+Mono:wght@500&display=swap" rel="stylesheet">
    <link rel="stylesheet" href="/assets/app.css?v=<?= htmlspecialchars($stylesheetVersion, ENT_QUOTES, 'UTF-8') ?>">
    <script src="/assets/theme.js?v=<?= htmlspecialchars($themeScriptVersion, ENT_QUOTES, 'UTF-8') ?>" defer></script>
</head>
<body>
<a class="skip-link" href="#main">Skip to main content</a>
<header class="landing-header">
    <div class="wrap landing-nav">
        <a class="brand" href="/" aria-label="VeriLens home"><span class="brand-mark">V</span><span>VeriLens</span></a>
        <nav class="landing-links" aria-label="Main navigation">
            <a href="#capabilities">What It Does</a>
            <a href="#process">How It Works</a>
            <a href="#report">About</a>
            <a href="#limitations">Limitations</a>
        </nav>
        <div class="landing-actions">
            <button class="theme-toggle" type="button" data-theme-toggle aria-pressed="false" aria-label="Switch to midnight mode">
                <span class="theme-toggle-icon" aria-hidden="true"><i></i></span>
                <span data-theme-label>Midnight</span>
            </button>
            <a class="btn btn-secondary" href="/app/">Dashboard</a>
            <a class="btn btn-primary" href="/app/new.php">Try VeriLens</a>
        </div>
    </div>
</header>
<main id="main">
    <section class="hero">
        <div class="wrap hero-grid">
            <div>
                <span class="eyebrow">Evidence-first content analysis</span>
                <h1>Understand the claim.<br>Examine the evidence.</h1>
                <p>Analyze articles, social posts, pasted text, screenshots, and PDFs. VeriLens explains what the author is saying, highlights claims and writing signals, searches for relevant evidence, and builds a transparent report you can inspect.</p>
                <div class="hero-actions">
                    <a class="btn btn-primary" href="/app/new.php">Analyze Content</a>
                    <a class="btn btn-secondary" href="#report">View Sample Report</a>
                </div>
                <div class="trust">Designed to support human judgment — not replace it.</div>
            </div>
            <div class="report-preview" aria-label="Example report preview">
                <div class="source-chip one"><strong>Official statistics</strong><span>PRIMARY SOURCE</span></div>
                <div class="source-chip two"><strong>Published fact-check</strong><span>SECONDARY SOURCE</span></div>
                <article class="card sample-card">
                    <span class="eyebrow">Example report preview</span>
                    <h3>“Unemployment dropped to its lowest level in a decade.”</h3>
                    <span class="badge badge-insufficient">Partially Supported</span>
                    <p class="context"><strong>Missing context:</strong> The figure covers one metro area, not the entire region named in the claim.</p>
                </article>
            </div>
        </div>
    </section>

    <section id="capabilities" class="landing-section landing-section-soft">
        <div class="wrap">
            <div class="section-head">
                <span class="eyebrow">What VeriLens can do</span>
                <h2>One review workspace for content, claims, and evidence</h2>
                <p>Every result stays explainable: see what was detected, why it matters, what evidence was found, and where the system is uncertain.</p>
            </div>
            <div class="grid-3 capability-grid">
                <article class="card capability-card">
                    <span class="capability-label">Understand</span>
                    <h3>Read the article&rsquo;s intent first</h3>
                    <p>Summarizes the main message, likely purpose, author stance, writing style, tone, emotional framing, and journalistic-neutrality risk across every topic before checking individual claims.</p>
                    <span class="capability-output">Article understanding</span>
                </article>
                <article class="card capability-card">
                    <span class="capability-label">Inspect</span>
                    <h3>Review every sentence in context</h3>
                    <p>Highlights certainty, vague attribution, unsupported numbers, mimicked neutrality, viral hype, supply panic, emotional appeals, and other signals with clear explanations.</p>
                    <span class="capability-output">Highlighted content review</span>
                </article>
                <article class="card capability-card">
                    <span class="capability-label">Extract</span>
                    <h3>Find check-worthy factual claims</h3>
                    <p>Separates factual claims, opinions, predictions, and general statements, then lets you choose which claims should enter verification.</p>
                    <span class="capability-output">Verification queue</span>
                </article>
                <article class="card capability-card">
                    <span class="capability-label">Cross-reference</span>
                    <h3>Search multiple evidence providers</h3>
                    <p>Looks for relevant fact-check reviews, scholarly work, ClinicalTrials.gov records, structured data, and encyclopedic context while filtering repeated and broad topic matches.</p>
                    <span class="capability-output">Evidence leads</span>
                </article>
                <article class="card capability-card">
                    <span class="capability-label">Measure</span>
                    <h3>Build an evidence-based trust estimate</h3>
                    <p>Combines source transparency, claim coverage, source quality, independent corroboration, and sourcing problems into an explainable 1&ndash;100 review score.</p>
                    <span class="capability-output">Transparent score breakdown</span>
                </article>
                <article class="card capability-card">
                    <span class="capability-label">Language-aware</span>
                    <h3>Recognize English, Filipino, and Taglish</h3>
                    <p>Reports the detected language and analysis coverage so users know which checks ran fully, which used targeted rules, and what may have been missed.</p>
                    <span class="capability-output">Coverage and limitations</span>
                </article>
            </div>
        </div>
    </section>

    <section id="process" class="landing-section">
        <div class="wrap">
            <div class="section-head"><span class="eyebrow">The process</span><h2>Four visible, reviewable steps</h2><p>You remain in control from submission to the final report.</p></div>
            <div class="grid-4">
                <?php foreach ([['1','Submit content','Paste text, enter an article URL, or upload a screenshot or PDF.'],['2','Review extraction','Check and correct the extracted content.'],['3','Examine claims','Approve the factual claims you want to examine.'],['4','Explore findings','See highlighted wording, missing context, and explanations.']] as $step): ?>
                    <article class="card feature-card"><span class="number"><?= $step[0] ?></span><h3><?= $step[1] ?></h3><p><?= $step[2] ?></p></article>
                <?php endforeach; ?>
            </div>
        </div>
    </section>

    <section class="landing-section">
        <div class="wrap">
            <div class="section-head"><span class="eyebrow">Available inputs</span><h2>Start from the content you already have</h2><p>Review online and offline material through the same clean analysis workflow.</p></div>
            <div class="grid-4">
                <article class="card feature-card"><span class="eyebrow">Available now</span><h3>Paste Text or Social Post</h3><p>Submit an article, Facebook-style post, statement, transcript, or message directly.</p></article>
                <article class="card feature-card"><span class="eyebrow">Available now</span><h3>Public Article URL</h3><p>Extract the readable article body and visible publication metadata from a public link.</p></article>
                <article class="card feature-card"><span class="eyebrow">Available now</span><h3>Screenshot or Image</h3><p>Extract text with OCR, then review it before analysis begins.</p></article>
                <article class="card feature-card"><span class="eyebrow">Available now</span><h3>PDF or TXT Document</h3><p>Process native text, scanned documents, and multi-page files within the local prototype limits.</p></article>
            </div>
        </div>
    </section>

    <section id="report" class="landing-section">
        <div class="wrap">
            <div class="section-head"><span class="eyebrow">What the report contains</span><h2>Two separate lenses on the same content</h2><p>Communication style never determines the factual assessment.</p></div>
            <div class="grid-2">
                <article class="card report-lens"><span class="eyebrow">Evidence</span><h3>Claim and Evidence Analysis</h3><ul><li>Factual claims</li><li>Supporting and contradicting evidence</li><li>Missing context</li><li>Evidence sufficiency</li></ul></article>
                <article class="card report-lens"><span class="eyebrow">Communication</span><h3>Communication Analysis</h3><ul><li>Writing style and tone</li><li>Emotional language</li><li>Persuasion indicators</li><li>Main message</li></ul></article>
            </div>
        </div>
    </section>

    <section id="limitations" class="landing-section">
        <div class="wrap">
            <div class="section-head"><span class="eyebrow">Limitations</span><h2>Read before relying on a report</h2></div>
            <div class="card limitations"><ul><li>VeriLens can make extraction and interpretation mistakes.</li><li>Evidence availability does not guarantee truth.</li><li>Some claims cannot be independently verified.</li><li>Users should inspect every original source.</li></ul></div>
        </div>
    </section>

    <section class="landing-section"><div class="wrap"><div class="landing-cta"><h2>Start with the evidence.</h2><a class="btn btn-primary" href="/app/new.php">Analyze Content</a></div></div></section>
</main>
<footer class="landing-footer"><div class="wrap footer-row"><span>© 2026 VeriLens</span><span>Local prototype — not a production verification service</span></div></footer>
</body>
</html>
