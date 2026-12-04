<?php
require_once __DIR__ . '/../../src/bootstrap.php';

$error = '';
if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    verify_csrf();
    $title = trim((string) ($_POST['title'] ?? ''));
    $inputType = (string) ($_POST['input_type'] ?? 'text');
    $text = trim((string) ($_POST['text'] ?? ''));
    $submittedUrl = trim((string) ($_POST['article_url'] ?? ''));
    $nextAction = (string) ($_POST['next_action'] ?? 'review');
    $extraction = null;
    $originalUrl = null;

    // Infer the intended input when a user fills a field without changing the radio option.
    if (in_array($inputType, ['text', 'social', 'url'], true) && filter_var($text, FILTER_VALIDATE_URL) && preg_match('~^https?://~i', $text)) {
        $submittedUrl = $text;
        $text = '';
        $inputType = 'url';
    }
    if ($text === '' && $submittedUrl !== '') {
        $inputType = 'url';
    } elseif ($text === '' && $submittedUrl === '' && (int) ($_FILES['content_file']['error'] ?? UPLOAD_ERR_NO_FILE) === UPLOAD_ERR_OK) {
        $extension = strtolower(pathinfo((string) ($_FILES['content_file']['name'] ?? ''), PATHINFO_EXTENSION));
        // TXT must enter the file-extraction branch too; it becomes text after extraction.
        $inputType = in_array($extension, ['png', 'jpg', 'jpeg', 'webp'], true) ? 'screenshot' : 'pdf';
    }

    try {
        if ($inputType === 'url') {
            $originalUrl = $submittedUrl;
            $extraction = extract_article_url($originalUrl);
            $text = trim((string) ($extraction['text'] ?? ''));
            $originalUrl = (string) ($extraction['source_url'] ?? $originalUrl);
            if (($extraction['content_kind'] ?? '') === 'social') {
                $inputType = 'social';
            }
        } elseif (!in_array($inputType, ['text', 'social'], true)) {
            $extraction = extract_uploaded_content($_FILES['content_file'] ?? []);
            $text = trim((string) ($extraction['text'] ?? ''));
            $inputType = str_starts_with((string) ($extraction['content_type'] ?? ''), 'image/') ? 'screenshot' : (($extraction['content_type'] ?? '') === 'application/pdf' ? 'pdf' : 'text');
        }

        if (mb_strlen($text) < 20) {
            $error = 'Please provide at least 20 readable characters so the detailed scan can run.';
        } elseif (mb_strlen($text) > 50000) {
            $error = 'The detailed scanner accepts up to 50,000 extracted characters per analysis.';
        } else {
            $analysisContentType = $inputType === 'social' ? 'social' : ($inputType === 'url' ? 'article' : 'generic');
            $analysis = analyze_text($text, $analysisContentType);
            $defaultTitle = $extraction ? pathinfo((string) ($extraction['filename'] ?? 'Uploaded content'), PATHINFO_FILENAME) : 'Untitled text analysis';
            $_SESSION['pending_analysis'] = [
                'title' => $title !== '' ? $title : $defaultTitle,
                'original_text' => $text,
                'input_type' => $inputType,
                'original_url' => $originalUrl,
                'extraction' => $extraction,
                'analysis' => $analysis,
            ];
            if ($nextAction === 'report') {
                $submissionId = create_report_from_pending($_SESSION['pending_analysis'], $text);
                unset($_SESSION['pending_analysis']);
                header('Location: /app/report.php?id=' . $submissionId);
                exit;
            }
            header('Location: /app/review.php');
            exit;
        }
    } catch (Throwable $exception) {
        $error = $exception->getMessage();
    }
}

app_header('New Analysis', 'new');
?>
<div class="page-head"><div><span class="eyebrow">Step 1 of 4</span><h1>Submit content</h1><p>Paste text, enter a public article link, or upload a screenshot, text file, or PDF for the same detailed sentence-by-sentence scan.</p></div></div>
<div class="stepper" aria-label="Analysis progress"><span class="active">1. Submit</span><span>2. Review text <small>(optional)</small></span><span>3. Review claims <small>(optional)</small></span><span>4. Report</span></div>

<?php if ($error): ?>
    <div class="error-box" role="alert"><strong>We could not process this content.</strong><p><?= h($error) ?></p></div>
    <?php if (
        str_contains($error, 'HTTP 403')
        || str_contains($error, 'authentication or paid access')
        || str_contains($error, 'did not respond within')
        || str_contains($error, 'took too long')
        || str_contains($error, 'Paste the')
        || str_contains($error, 'post text')
    ): ?>
        <div class="extraction-fallback">
            <div><span class="eyebrow">Available fallback</span><strong>Paste the content or upload a screenshot</strong><p>The source may be slow, require login, or expose only a preview. Paste the article or post text below, or upload a readable screenshot, then choose Review text first or Analyze immediately.</p></div>
            <a class="btn btn-secondary" href="#text">Use Paste Text</a>
        </div>
    <?php endif; ?>
<?php endif; ?>

<form class="card analysis-form" id="analysis-form" method="post" enctype="multipart/form-data">
    <input type="hidden" name="csrf_token" value="<?= h(csrf_token()) ?>">
    <div class="field"><label for="title">Analysis title <span class="muted">(optional)</span></label><input class="input" id="title" name="title" maxlength="180" value="<?= h($_POST['title'] ?? '') ?>" placeholder="Example: Public transport funding claim"></div>
    <fieldset class="mode-picker">
        <legend>Choose an input</legend>
        <label class="mode-option"><input type="radio" name="input_type" value="text" <?= ($_POST['input_type'] ?? 'text') === 'text' ? 'checked' : '' ?>><span><strong>Paste Text</strong><small>Article, post, statement, or transcript</small></span></label>
        <label class="mode-option"><input type="radio" name="input_type" value="social" <?= ($_POST['input_type'] ?? '') === 'social' ? 'checked' : '' ?>><span><strong>Social Post</strong><small>Facebook or another social-media post</small></span></label>
        <label class="mode-option"><input type="radio" name="input_type" value="url" <?= ($_POST['input_type'] ?? '') === 'url' ? 'checked' : '' ?>><span><strong>Article URL</strong><small>Public HTTP or HTTPS article page</small></span></label>
        <label class="mode-option"><input type="radio" name="input_type" value="screenshot" <?= ($_POST['input_type'] ?? '') === 'screenshot' ? 'checked' : '' ?>><span><strong>Screenshot</strong><small>PNG, JPG, JPEG, or WEBP with OCR</small></span></label>
        <label class="mode-option"><input type="radio" name="input_type" value="pdf" <?= ($_POST['input_type'] ?? '') === 'pdf' ? 'checked' : '' ?>><span><strong>PDF or TXT</strong><small>Native or scanned PDF, or UTF-8 text file</small></span></label>
    </fieldset>
    <div class="field"><label for="article_url">Public article or social post URL</label><input class="input" id="article_url" name="article_url" type="url" maxlength="2048" value="<?= h($_POST['article_url'] ?? '') ?>" placeholder="https://example.com/news/article"><small>Public post previews are supported when available. For login-only posts, paste the text or upload a screenshot.</small></div>
    <div class="field"><label for="text">Pasted content</label><textarea class="textarea" id="text" name="text" maxlength="50000" placeholder="Paste an article, Facebook post, statement, or other content here…"><?= h($_POST['text'] ?? '') ?></textarea><small>Used for Paste Text or Social Post.</small></div>
    <div class="field"><label for="content_file">Uploaded content</label><input class="input file-input" id="content_file" type="file" name="content_file" accept=".pdf,.png,.jpg,.jpeg,.webp,.txt,application/pdf,image/png,image/jpeg,image/webp,text/plain"><small>Used for Screenshot or PDF/TXT. Maximum 10 MB and 30 PDF pages.</small></div>
    <div class="notice">The scanner highlights sourcing, missing-context, reasoning, and writing signals. These signals identify what deserves review; they do not prove that a statement is false.</div>
    <div class="processing-choice" id="processing-choice">
        <div class="processing-choice-head"><span class="eyebrow">Choose your next step</span><h2>How would you like to continue?</h2><p>Reviewing is useful for correcting extraction errors. If the content already looks reliable, you can create the detailed report immediately.</p></div>
        <div class="processing-choice-actions">
            <button class="choice-button" type="submit" name="next_action" value="review">
                <span class="choice-icon" aria-hidden="true">1</span>
                <span><strong>Review text first</strong><small>Edit extracted text and choose candidate claims before creating the report.</small></span>
                <b>Review</b>
            </button>
            <button class="choice-button recommended" type="submit" name="next_action" value="report">
                <span class="choice-icon" aria-hidden="true">2</span>
                <span><strong>Analyze immediately</strong><small>Use the extracted text as-is and automatically include recommended factual claims.</small></span>
                <b>Create report</b>
            </button>
        </div>
    </div>
    <div class="form-actions"><a class="btn btn-secondary" href="/app/">Cancel</a></div>
</form>

<div class="analysis-loading-screen" id="analysis-loading-screen" hidden aria-hidden="true">
    <div class="analysis-loading-backdrop"></div>
    <section class="analysis-loading-card" role="dialog" aria-modal="true" aria-labelledby="analysis-loading-title" aria-describedby="analysis-loading-description" tabindex="-1">
        <div class="analysis-loader-mark" aria-hidden="true">
            <span class="analysis-loader-orbit orbit-one"></span>
            <span class="analysis-loader-orbit orbit-two"></span>
            <strong>V</strong>
        </div>
        <div class="analysis-loading-copy">
            <span class="eyebrow" id="analysis-loading-kicker">VeriLens analysis in progress</span>
            <h2 id="analysis-loading-title">Preparing your content</h2>
            <p id="analysis-loading-description">Keep this page open while the scanner examines the text and prepares the next screen.</p>
        </div>
        <div class="analysis-progress" role="progressbar" aria-label="Analysis progress"><span id="analysis-progress-bar"></span></div>
        <ol class="analysis-stage-list" aria-label="Analysis stages">
            <li class="active" data-stage="0"><i></i><span><strong>Prepare content</strong><small>Validate and extract readable text</small></span></li>
            <li data-stage="1"><i></i><span><strong>Understand language and context</strong><small>Detect language, topic, purpose, and entities</small></span></li>
            <li data-stage="2"><i></i><span><strong>Review claims and signals</strong><small>Examine sourcing, wording, emotion, and reasoning</small></span></li>
            <li data-stage="3"><i></i><span><strong>Prepare your results</strong><small>Build the review screen or detailed report</small></span></li>
        </ol>
        <div class="analysis-loading-foot">
            <button class="analysis-sound-toggle" id="analysis-sound-toggle" type="button" aria-pressed="true"><span aria-hidden="true">&#9835;</span><strong>Completion sound on</strong></button>
            <small>Long articles, PDFs, screenshots, and some links may take longer.</small>
        </div>
        <button class="btn btn-secondary analysis-retry" id="analysis-retry" type="button" hidden>Return to form</button>
    </section>
</div>
<script>
(() => {
    const form = document.getElementById('analysis-form');
    const radios = Array.from(document.querySelectorAll('input[name="input_type"]'));
    const selectMode = value => {
        const radio = radios.find(item => item.value === value);
        if (radio) radio.checked = true;
    };
    const text = document.getElementById('text');
    const url = document.getElementById('article_url');
    const file = document.getElementById('content_file');
    const choice = document.getElementById('processing-choice');
    const updateChoice = () => {
        choice.classList.toggle('ready', Boolean(url.value.trim() || text.value.trim() || file.files.length));
    };

    url.addEventListener('input', () => {
        if (url.value.trim()) selectMode('url');
        updateChoice();
    });
    text.addEventListener('input', () => {
        const currentMode = radios.find(item => item.checked)?.value;
        if (text.value.trim() && currentMode !== 'social') selectMode('text');
        updateChoice();
    });
    file.addEventListener('change', () => {
        if (!file.files.length) return;
        const extension = file.files[0].name.split('.').pop().toLowerCase();
        selectMode(['png', 'jpg', 'jpeg', 'webp'].includes(extension) ? 'screenshot' : (extension === 'pdf' ? 'pdf' : 'text'));
        updateChoice();
    });
    updateChoice();

    const loadingScreen = document.getElementById('analysis-loading-screen');
    const loadingCard = loadingScreen.querySelector('.analysis-loading-card');
    const loadingKicker = document.getElementById('analysis-loading-kicker');
    const loadingTitle = document.getElementById('analysis-loading-title');
    const loadingDescription = document.getElementById('analysis-loading-description');
    const progressBar = document.getElementById('analysis-progress-bar');
    const stageItems = Array.from(loadingScreen.querySelectorAll('[data-stage]'));
    const soundToggle = document.getElementById('analysis-sound-toggle');
    const retryButton = document.getElementById('analysis-retry');
    const submitButtons = Array.from(form.querySelectorAll('button[type="submit"]'));
    let soundEnabled = localStorage.getItem('verilens_completion_sound') !== 'off';
    let submitting = false;

    const updateSoundToggle = () => {
        soundToggle.setAttribute('aria-pressed', soundEnabled ? 'true' : 'false');
        soundToggle.querySelector('strong').textContent = soundEnabled ? 'Completion sound on' : 'Completion sound off';
    };
    updateSoundToggle();
    soundToggle.addEventListener('click', () => {
        soundEnabled = !soundEnabled;
        localStorage.setItem('verilens_completion_sound', soundEnabled ? 'on' : 'off');
        updateSoundToggle();
    });

    const setStage = index => {
        stageItems.forEach((item, itemIndex) => {
            item.classList.toggle('active', itemIndex === index);
            item.classList.toggle('complete', itemIndex < index);
        });
        const titles = ['Preparing your content', 'Understanding language and context', 'Reviewing claims and reliability signals', 'Preparing your results'];
        loadingTitle.textContent = titles[index] || titles[0];
        progressBar.style.width = `${Math.min(88, 12 + index * 24)}%`;
    };

    const playCompletionChime = audioContext => {
        if (!soundEnabled || !audioContext) return;
        const start = audioContext.currentTime;
        [[523.25, 0], [659.25, .12], [783.99, .24]].forEach(([frequency, delay], index) => {
            const oscillator = audioContext.createOscillator();
            const gain = audioContext.createGain();
            oscillator.type = 'sine';
            oscillator.frequency.setValueAtTime(frequency, start + delay);
            gain.gain.setValueAtTime(0.0001, start + delay);
            gain.gain.exponentialRampToValueAtTime(index === 2 ? 0.12 : 0.08, start + delay + .025);
            gain.gain.exponentialRampToValueAtTime(0.0001, start + delay + .28);
            oscillator.connect(gain).connect(audioContext.destination);
            oscillator.start(start + delay);
            oscillator.stop(start + delay + .3);
        });
    };

    retryButton.addEventListener('click', () => {
        loadingScreen.hidden = true;
        loadingScreen.setAttribute('aria-hidden', 'true');
        document.body.classList.remove('analysis-is-loading');
        loadingCard.classList.remove('error');
        retryButton.hidden = true;
        submitButtons.forEach(button => button.disabled = false);
        submitting = false;
    });

    form.addEventListener('submit', async event => {
        if (submitting) {
            event.preventDefault();
            return;
        }
        event.preventDefault();
        submitting = true;
        const submitter = event.submitter;
        const action = submitter?.value || 'review';
        const AudioContextClass = window.AudioContext || window.webkitAudioContext;
        let audioContext = null;
        if (soundEnabled && AudioContextClass) {
            audioContext = new AudioContextClass();
            audioContext.resume().catch(() => {});
        }

        loadingScreen.hidden = false;
        loadingScreen.setAttribute('aria-hidden', 'false');
        document.body.classList.add('analysis-is-loading');
        submitButtons.forEach(button => button.disabled = true);
        setStage(0);
        loadingCard.focus();
        let stage = 0;
        const stageTimer = window.setInterval(() => {
            if (stage < 3) setStage(++stage);
        }, 1450);

        try {
            const formData = new FormData(form);
            formData.set('next_action', action);
            const response = await fetch(form.action || window.location.href, {
                method: 'POST',
                body: formData,
                credentials: 'same-origin',
                redirect: 'follow',
                headers: { 'X-VeriLens-Async': '1' },
            });
            window.clearInterval(stageTimer);
            if (!response.ok) throw new Error('The server could not finish this analysis.');
            if (!response.redirected || !/\/app\/(?:review|report)\.php/.test(new URL(response.url).pathname)) {
                const errorPage = await response.text();
                document.open();
                document.write(errorPage);
                document.close();
                return;
            }

            stageItems.forEach(item => {
                item.classList.remove('active');
                item.classList.add('complete');
            });
            loadingCard.classList.add('complete');
            loadingKicker.textContent = 'Analysis complete';
            loadingTitle.textContent = action === 'report' ? 'Your report is ready' : 'Your content is ready to review';
            loadingDescription.textContent = action === 'report' ? 'Opening the detailed report now.' : 'Opening the text and claim review now.';
            progressBar.style.width = '100%';
            playCompletionChime(audioContext);
            window.setTimeout(() => window.location.assign(response.url), 950);
        } catch (error) {
            window.clearInterval(stageTimer);
            loadingCard.classList.add('error');
            loadingKicker.textContent = 'Analysis stopped';
            loadingTitle.textContent = 'We could not finish this scan';
            loadingDescription.textContent = error instanceof Error ? error.message : 'Please return to the form and try again.';
            progressBar.style.width = '100%';
            retryButton.hidden = false;
            retryButton.focus();
        }
    });
})();
</script>
<?php app_footer(); ?>
