import unittest

import httpx

from fastapi import HTTPException
from main import is_non_substantive_sentence

from main import ARTICLE_RESPONSE_TIMEOUT_SECONDS, AnalyzeRequest, ClaimEvidenceResult, EvidenceItem, analyze, article_http_error_detail, build_evidence_query, clean_evidence_text, clinical_trial_item, deduplicate_batch_evidence, detect_language, evidence_fingerprint, evidence_item_relevant, evidence_matches_specific_claim, evidence_subject, lookup_wayback_snapshot, missing_clinical_trial_item, organization_matches, parse_article_html, rating_relationship, search_clinical_trials, split_sentences, validate_url_structure


class WaybackLookupTests(unittest.IsolatedAsyncioTestCase):
    async def test_public_snapshot_is_provenance_only(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.url.host, "archive.org")
            self.assertEqual(request.url.params["url"], "https://example.org/article")
            return httpx.Response(200, json={"archived_snapshots": {"closest": {
                "available": True,
                "url": "http://web.archive.org/web/20240102123456/https://example.org/article",
                "timestamp": "20240102123456",
            }}})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            self.assertEqual(await lookup_wayback_snapshot(client, "https://example.org/article"), (
                "https://web.archive.org/web/20240102123456/https://example.org/article", "2024-01-02",
            ))

    async def test_unavailable_or_untrusted_snapshot_is_ignored(self) -> None:
        for snapshot in ({}, [], {"closest": {"available": True, "url": "https://evil.test/", "timestamp": "20240102123456"}}):
            async with httpx.AsyncClient(transport=httpx.MockTransport(
                lambda request: httpx.Response(200, json={"archived_snapshots": snapshot})
            )) as client:
                self.assertEqual(await lookup_wayback_snapshot(client, "https://example.org/article"), (None, None))


class SentencePreprocessingTests(unittest.TestCase):
    def test_named_subjects_and_decimal_values_survive_segmentation(self) -> None:
        self.assertEqual(split_sentences(
            "Dr. Smith said U.S. inflation was 3.2 percent. The study had 42 participants."
        ), ["Dr. Smith said U.S. inflation was 3.2 percent.", "The study had 42 participants."])
        self.assertEqual(split_sentences("J. Smith lives in the U.S. It has 50 states."),
                         ["J. Smith lives in the U.S.", "It has 50 states."])

    def test_only_standalone_boilerplate_is_filtered(self) -> None:
        for text in (
            "Hello, everyone!", "With that said:", "Sign up for our newsletter.",
            "Skip to main content", "Accept all cookies", "Related articles",
        ):
            with self.subTest(text=text):
                self.assertTrue(is_non_substantive_sentence(text))
        for text in (
            "Hello, everyone, the bridge is closed.",
            "In conclusion, the treatment reduced deaths by 20%.",
            "The privacy policy changed in 2025.",
            "Share this now before they hide the truth!",
            "Earth is round.", "Mars has moons.",
        ):
            with self.subTest(text=text):
                self.assertFalse(is_non_substantive_sentence(text))

    def test_filter_preserves_original_text_indexes_and_short_claims(self) -> None:
        text = "Hello!\nEarth is round.\nIn conclusion:\nMars has moons.\nThanks for reading!"
        result = analyze(AnalyzeRequest(text=text))
        self.assertEqual(result.normalized_text, text)
        self.assertEqual([sentence.index for sentence in result.sentences], [1, 3])
        self.assertEqual([claim.text for claim in result.claims if claim.selected], ["Earth is round.", "Mars has moons."])
        self.assertEqual(result.skipped_sentences, ["Hello!", "In conclusion:", "Thanks for reading!"])
        self.assertEqual(result.scan_summary.sentences_scanned, 2)
        self.assertEqual(result.scan_summary.sentences_skipped, 3)
        self.assertEqual(result.document_metrics.sentence_count, 5)

    def test_filtered_filler_cannot_raise_aggregate_rhetoric_scores(self) -> None:
        claim = "The council approved the measure after a recorded public vote."
        plain = analyze(AnalyzeRequest(text=claim))
        padded = analyze(AnalyzeRequest(text="Hello!!!\nWelcome back!!!\n" + claim + "\nThank you!!!"))
        self.assertEqual(padded.communication.model_dump(), plain.communication.model_dump())
        self.assertEqual(padded.stance_tone_audit.model_dump(), plain.stance_tone_audit.model_dump())
        self.assertEqual(padded.article_understanding.model_dump(), plain.article_understanding.model_dump())

    def test_boilerplate_only_input_has_explicit_empty_assessment(self) -> None:
        result = analyze(AnalyzeRequest(text="Hello, everyone! Thanks for reading! Subscribe!"))
        self.assertEqual(result.sentences, [])
        self.assertEqual(result.claims, [])
        self.assertEqual(result.scan_summary.sentences_scanned, 0)
        self.assertEqual(result.scan_summary.sentences_skipped, 3)
        self.assertIn("No substantive", result.content_assessment.warning_title)
        self.assertEqual(result.content_assessment.factual_status, "Not factually verified")
        self.assertEqual(result.communication.sensationalism_score, 0)


class DetailedScannerTests(unittest.TestCase):
    def test_english_language_scan_has_full_coverage(self) -> None:
        language = detect_language("The public health department published a detailed report about vaccination rates across the country.")
        self.assertEqual(language.language_code, "en")
        self.assertEqual(language.coverage, "Full")

    def test_filipino_language_scan_has_targeted_rules(self) -> None:
        result = analyze(AnalyzeRequest(content_type="social", text=(
            "Ayon sa mga eksperto, tiyak na mapanganib ito para sa lahat ng pamilya. "
            "Kung may malasakit ka, ibahagi ito ngayon na bago mahuli ang lahat."
        )))
        self.assertIn(result.language_analysis.language_code, {"tl", "tl-en"})
        self.assertEqual(result.language_analysis.coverage, "Targeted")
        codes = {flag.code for sentence in result.sentences for flag in sentence.flags}
        self.assertIn("vague_attribution", codes)
        self.assertIn("absolute_certainty", codes)
        self.assertIn("appeal_to_pity", codes)
        self.assertIn("share_pressure", codes)

    def test_unsupported_language_is_not_silently_treated_as_english(self) -> None:
        language = detect_language(
            "El ministerio publicó un informe detallado sobre la salud pública y las tasas registradas en todo el país."
        )
        self.assertEqual(language.language_code, "es")
        self.assertEqual(language.coverage, "Limited")
        self.assertTrue(any("missing flags" in note.lower() for note in language.limitations))

    def test_high_risk_language_is_explained(self) -> None:
        result = analyze(AnalyzeRequest(text=(
            "BREAKING! Experts say this miracle treatment cures everyone and is 100% guaranteed. "
            "Share this now before they hide the truth!"
        )))
        codes = {flag.code for sentence in result.sentences for flag in sentence.flags}
        self.assertIn("vague_attribution", codes)
        self.assertIn("promotional_claim", codes)
        self.assertIn("share_pressure", codes)
        self.assertEqual(result.scan_summary.overall_review_priority, "High")

    def test_attributed_number_gets_positive_context_signal(self) -> None:
        result = analyze(AnalyzeRequest(text=(
            "According to the City Transport Office report published in 2025, "
            "weekday ridership increased from 120,000 to 138,000 passenger trips."
        )))
        first = result.sentences[0]
        codes = {flag.code for flag in first.flags}
        self.assertNotIn("unsupported_numeric", codes)
        self.assertIn("Contains an explicit attribution phrase", first.positive_signals)
        self.assertIn("States a date or time reference", first.positive_signals)

    def test_flags_do_not_become_truth_verdicts(self) -> None:
        result = analyze(AnalyzeRequest(text="Officials say the policy always works for every citizen in the country."))
        self.assertIn("not proof", result.limitation.lower())
        self.assertNotIn("false", result.scan_summary.overall_review_priority.lower())

    def test_emotion_in_quote_is_not_assigned_to_author(self) -> None:
        result = analyze(AnalyzeRequest(text=(
            'The mayor said, "This outrageous decision puts families at risk." '
            "The council approved the measure after a recorded public vote."
        )))
        self.assertEqual(result.communication.author_emotional_signals, 0)
        self.assertEqual(result.communication.quoted_emotional_signals, 2)
        self.assertEqual(result.sentences[0].emotional_analysis.voice, "Quoted speaker")
        self.assertEqual(result.sentences[0].emotional_analysis.target, "decision")
        self.assertEqual(result.communication.tones, ["Neutral or informational"])

    def test_author_emotion_and_purpose_are_explained(self) -> None:
        result = analyze(AnalyzeRequest(text=(
            "This corrupt and outrageous policy is a betrayal of working families. "
            "Lawmakers must reject it immediately before it causes more harm."
        )))
        self.assertEqual(result.article_understanding.likely_purpose, "To criticize or challenge")
        self.assertEqual(result.article_understanding.author_stance, "Generally critical")
        self.assertGreaterEqual(result.communication.author_emotional_signals, 3)
        self.assertEqual(result.communication.dominant_emotion, "Anger or condemnation")
        self.assertIn("Critical", result.communication.tones)

    def test_sentence_split_keeps_closing_quote(self) -> None:
        sentences = split_sentences('One person said, "This is terrible." A neutral sentence follows.')
        self.assertEqual(len(sentences), 2)
        self.assertTrue(sentences[0].endswith('terrible."'))

    def test_social_post_warns_without_claiming_factual_incorrectness(self) -> None:
        result = analyze(AnalyzeRequest(content_type="social", text=(
            "PLEASE SHARE THIS NOW! If you care, think of the children. "
            "Experts say this deadly threat will harm every family. "
            "If you don't share, you should be ashamed."
        )))
        codes = {flag.code for sentence in result.sentences for flag in sentence.flags}
        self.assertIn("appeal_to_pity", codes)
        self.assertIn("guilt_pressure", codes)
        self.assertIn("share_pressure", codes)
        self.assertEqual(result.content_assessment.content_format, "Social media post")
        self.assertEqual(result.content_assessment.warning_level, "High")
        self.assertEqual(result.content_assessment.factual_status, "Not factually verified")
        self.assertNotIn("factually incorrect", result.content_assessment.warning_message.lower())

    def test_product_claim_gets_conflict_and_verification_blueprint(self) -> None:
        result = analyze(AnalyzeRequest(text=(
            "Our supplement is the most effective treatment and produces results for 92% of customers [1]."
        )))
        sentence = result.sentences[0]
        codes = {flag.code for flag in sentence.flags}
        self.assertIn("commercial_self_claim", codes)
        self.assertIn("unsupported_superlative", codes)
        self.assertIn("citation_marker_only", codes)
        self.assertIn("92%", sentence.claim_elements["numbers"])
        self.assertTrue(sentence.verification_steps)
        self.assertTrue(sentence.evidence_needed)
        self.assertIn("Health and medicine", result.article_understanding.content_domains)
        self.assertIn("Consumer products and advertising", result.article_understanding.content_domains)

    def test_financial_claim_receives_domain_specific_evidence_guidance(self) -> None:
        result = analyze(AnalyzeRequest(text=(
            "The investment fund guaranteed a 20% annual return in 2025 and is currently the safest option."
        )))
        sentence = result.sentences[0]
        self.assertIn("Finance and business", result.article_understanding.content_domains)
        self.assertTrue(any("audited filings" in item for item in sentence.evidence_needed))
        self.assertTrue(any(flag.code == "time_sensitive_claim" for flag in sentence.flags))

    def test_science_claim_is_not_treated_as_political_only(self) -> None:
        result = analyze(AnalyzeRequest(text=(
            "Researchers say global temperatures increased by 1.2 degrees because of one single cause."
        )))
        self.assertIn("Science and environment", result.article_understanding.content_domains)
        self.assertTrue(any(flag.code == "vague_attribution" for flag in result.sentences[0].flags))
        self.assertTrue(any("peer-reviewed research" in item for item in result.sentences[0].evidence_needed))

    def test_formal_health_claim_does_not_receive_unearned_objectivity(self) -> None:
        result = analyze(AnalyzeRequest(text=(
            "A clinical study reported that the treatment cures cancer in every patient. "
            "The institute described the result as proven."
        )))
        codes = {flag.code for sentence in result.sentences for flag in sentence.flags}
        self.assertIn("mimicked_journalistic_neutrality", codes)
        self.assertTrue(result.stance_tone_audit.mimicked_neutrality_detected)
        self.assertGreaterEqual(result.stance_tone_audit.neutrality_risk_score, 45)

    def test_cautious_linked_health_report_is_not_flagged_as_mimicked_neutrality(self) -> None:
        result = analyze(AnalyzeRequest(text=(
            "According to the WHO report at https://www.who.int/example, the treatment may reduce symptoms "
            "for some patients, but the report says further trials are needed."
        )))
        codes = {flag.code for sentence in result.sentences for flag in sentence.flags}
        self.assertNotIn("mimicked_journalistic_neutrality", codes)
        self.assertFalse(result.stance_tone_audit.mimicked_neutrality_detected)

    def test_non_health_political_overclaim_is_audited(self) -> None:
        result = analyze(AnalyzeRequest(text=(
            "A government report conclusively proves that the election was stolen."
        )))
        codes = {flag.code for sentence in result.sentences for flag in sentence.flags}
        self.assertIn("mimicked_journalistic_neutrality", codes)
        self.assertTrue(result.stance_tone_audit.mimicked_neutrality_detected)
        self.assertGreaterEqual(result.stance_tone_audit.claims_audited, 1)
        self.assertIn("Government and public affairs", result.stance_tone_audit.domains_audited)

    def test_non_health_financial_overclaim_is_audited(self) -> None:
        result = analyze(AnalyzeRequest(text=(
            "An independent analysis confirmed that the investment is guaranteed risk-free."
        )))
        codes = {flag.code for sentence in result.sentences for flag in sentence.flags}
        self.assertIn("mimicked_journalistic_neutrality", codes)
        self.assertEqual(result.stance_tone_audit.health_claims_detected, 0)
        self.assertGreaterEqual(result.stance_tone_audit.formally_framed_claims, 1)

    def test_sourced_non_health_report_is_not_flagged_as_mimicked_neutrality(self) -> None:
        result = analyze(AnalyzeRequest(text=(
            "According to https://www.bls.gov/example, unemployment was 4 percent in 2025."
        )))
        codes = {flag.code for sentence in result.sentences for flag in sentence.flags}
        self.assertNotIn("mimicked_journalistic_neutrality", codes)
        self.assertFalse(result.stance_tone_audit.mimicked_neutrality_detected)
        self.assertGreaterEqual(result.stance_tone_audit.claims_audited, 1)

    def test_negated_health_conclusion_is_not_marketing_or_mimicked_neutrality(self) -> None:
        result = analyze(AnalyzeRequest(text=(
            "The randomized study did not prove that the treatment cures cancer, and further trials are needed."
        )))
        codes = {flag.code for sentence in result.sentences for flag in sentence.flags}
        self.assertNotIn("promotional_claim", codes)
        self.assertNotIn("mimicked_journalistic_neutrality", codes)

    def test_quoted_viral_claim_is_highlighted_but_not_scored_as_author_sensationalism(self) -> None:
        result = analyze(AnalyzeRequest(text=(
            'The regulator warned that the advertisement said, "This miracle cure is #CuresCancer." '
            "Officials said the advertisement was unsupported."
        )))
        codes = {flag.code for sentence in result.sentences for flag in sentence.flags}
        self.assertIn("viral_health_hashtag", codes)
        self.assertEqual(result.communication.sensationalism_score, 0)

    def test_sourced_shortage_report_is_not_supply_panic(self) -> None:
        result = analyze(AnalyzeRequest(text=(
            "According to the FDA, supplies are running out after a factory inspection, but replacement shipments are expected next week."
        )))
        codes = {flag.code for sentence in result.sentences for flag in sentence.flags}
        self.assertNotIn("supply_panic", codes)

    def test_viral_health_and_supply_panic_language_is_scored(self) -> None:
        result = analyze(AnalyzeRequest(content_type="social", text=(
            "This revolutionary breakthrough is #CuresCancer! Stock up now before the shelves are empty!"
        )))
        codes = {flag.code for sentence in result.sentences for flag in sentence.flags}
        self.assertIn("viral_health_hashtag", codes)
        self.assertIn("hyperbolic_health_marketing", codes)
        self.assertIn("supply_panic", codes)
        self.assertEqual(result.communication.sensationalism_level, "High")
        self.assertGreaterEqual(result.communication.sensationalism_score, 65)

    def test_health_cure_sentence_is_selected_as_a_factual_claim(self) -> None:
        result = analyze(AnalyzeRequest(text="This herbal drink cures diabetes without any prescription medicine."))
        self.assertEqual(result.sentences[0].claim_type, "Factual claim")
        self.assertTrue(result.claims[0].selected)

    def test_explicit_opinion_phrase_is_an_opinion(self) -> None:
        result = analyze(AnalyzeRequest(text="In my opinion, this public health policy is unfair to rural patients."))
        self.assertEqual(result.sentences[0].claim_type, "Opinion")


class ArticleExtractionTests(unittest.TestCase):
    def test_slow_article_timeout_allows_a_reasonable_publisher_response(self) -> None:
        self.assertEqual(ARTICLE_RESPONSE_TIMEOUT_SECONDS, 25.0)

    def test_forbidden_article_error_has_actionable_fallback(self) -> None:
        message = article_http_error_detail(403)
        self.assertIn("refused automated article extraction", message)
        self.assertIn("Paste Text", message)
        self.assertIn("does not bypass paywalls", message)

    def test_localhost_and_credentials_are_rejected(self) -> None:
        for url in ("http://localhost/article", "http://user:pass@example.com/article"):
            with self.subTest(url=url), self.assertRaises(HTTPException):
                validate_url_structure(url)

    def test_nonstandard_ports_are_rejected(self) -> None:
        with self.assertRaises(HTTPException):
            validate_url_structure("https://example.com:8443/article")

    def test_article_body_and_metadata_are_extracted(self) -> None:
        html = """
        <html><head>
          <title>Transit Report</title>
          <meta name="author" content="Alex Rivera">
          <meta property="og:site_name" content="Example News">
          <meta property="article:published_time" content="2026-08-08">
        </head><body><main><article>
          <h1>Transit Report</h1>
          <p>The city transport office published its annual ridership report on Friday.</p>
          <p>The report states that weekday passenger trips increased during 2025 after two years of stable usage. Officials attributed the change to additional routes and more frequent peak-hour service.</p>
          <p>The article also notes that the figures cover weekdays only and should not be interpreted as a measure of total regional travel.</p>
        </article></main></body></html>
        """
        article = parse_article_html(html, "https://example.com/transit-report")
        self.assertIn("weekday passenger trips", article["text"])
        self.assertEqual(article["title"], "Transit Report")
        self.assertEqual(article["author"], "Alex Rivera")


class EvidenceRetrievalTests(unittest.TestCase):
    @staticmethod
    def evidence_item(title: str, url: str, source_type: str, relevance: int) -> EvidenceItem:
        directness = "Direct fact-check" if source_type == "Fact-check review" else (
            "Research lead" if source_type == "Scholarly work" else "Background context"
        )
        return EvidenceItem(
            provider="Test", source_type=source_type, title=title, url=url,
            publisher="Test publisher", snippet="Relevant source passage.", relationship="context",
            caveat="Review the source.", source_quality=80, directness=directness,
            relevance_score=relevance,
        )

    def test_batch_preserves_a_source_that_is_relevant_to_multiple_claims(self) -> None:
        shared_url = "https://example.org/research/article?tracking=one"
        results = [
            ClaimEvidenceResult(claim="A shared transit analysis measured increased ridership", items=[self.evidence_item("Shared transit ridership analysis", shared_url, "Scholarly work", 72)], providers_searched=[], warnings=[]),
            ClaimEvidenceResult(claim="Shared transit ridership increased after new routes", items=[self.evidence_item("Shared transit ridership analysis", "https://example.org/research/article?tracking=two", "Scholarly work", 91)], providers_searched=[], warnings=[]),
        ]
        cleaned = deduplicate_batch_evidence(results)
        self.assertEqual(len(cleaned[0].items), 1)
        self.assertEqual(len(cleaned[1].items), 1)

    def test_public_social_preview_extracts_post_text_and_marks_limit(self) -> None:
        html = '''<html><head>
        <meta property="og:title" content="Public post by Example Account">
        <meta property="og:description" content="The city published its 2025 transit report and recorded 2.4 million weekday trips.">
        <meta property="og:image" content="https://cdn.example.org/post.jpg">
        <meta property="og:image:alt" content="A chart of weekday transit trips">
        </head><body><nav>Log in</nav></body></html>'''
        article = parse_article_html(html, "https://www.facebook.com/example/posts/123")
        self.assertEqual(article["content_kind"], "social")
        self.assertEqual(article["preview_only"], "yes")
        self.assertIn("2.4 million", article["text"])
        self.assertEqual(article["media_alt"], "A chart of weekday transit trips")

    def test_generic_social_login_page_requires_paste_or_screenshot(self) -> None:
        html = '''<html><head><meta property="og:title" content="Log in to Facebook">
        <meta property="og:description" content="Connect with friends and the world around you on Facebook.">
        </head><body>Log in to continue</body></html>'''
        with self.assertRaises(HTTPException) as raised:
            parse_article_html(html, "https://www.facebook.com/example/posts/123")
        self.assertIn("Paste", raised.exception.detail)

    def test_batch_removes_weak_context_and_caps_source_types(self) -> None:
        items = [
            self.evidence_item("Weak paper", "https://example.org/weak", "Scholarly work", 62),
            self.evidence_item("Weak encyclopedia", "https://example.org/weak-wiki", "Encyclopedic context", 53),
            self.evidence_item("Wiki one", "https://example.org/wiki-one", "Encyclopedic context", 80),
            self.evidence_item("Wiki two", "https://example.org/wiki-two", "Encyclopedic context", 75),
            self.evidence_item("Paper one", "https://doi.org/10.1234/one", "Scholarly work", 90),
            self.evidence_item("Paper two", "https://doi.org/10.1234/two", "Scholarly work", 85),
            self.evidence_item("Paper three", "https://doi.org/10.1234/three", "Scholarly work", 80),
        ]
        cleaned = deduplicate_batch_evidence([
            ClaimEvidenceResult(claim="The paper and encyclopedia discuss the relevant source passage", items=items, providers_searched=[], warnings=[]),
        ])[0]
        self.assertEqual(sum(item.source_type == "Encyclopedic context" for item in cleaned.items), 1)
        self.assertEqual(sum(item.source_type == "Scholarly work" for item in cleaned.items), 2)
        self.assertTrue(any("Filtered" in warning for warning in cleaned.warnings))

    def test_batch_collapses_same_doi_from_multiple_providers(self) -> None:
        results = [ClaimEvidenceResult(claim="The paper reports a relevant source passage", items=[
            self.evidence_item("Paper", "https://doi.org/10.5555/ABC", "Scholarly work", 90),
            self.evidence_item("Paper duplicate", "https://dx.doi.org/10.5555/abc?source=openalex", "Scholarly work", 88),
        ], providers_searched=[], warnings=[])]
        self.assertEqual(len(deduplicate_batch_evidence(results)[0].items), 1)

    def test_broad_subject_paper_does_not_qualify_for_a_specific_claim(self) -> None:
        item = self.evidence_item(
            "Public perceptions of the impeachment of Vice President Sara Duterte",
            "https://doi.org/10.1234/broad", "Scholarly work", 88,
        )
        claim = "Sara Duterte threatened to have Ferdinand Marcos Jr assassinated."
        self.assertFalse(evidence_matches_specific_claim(item, claim, "Sara Duterte"))

    def test_context_dependent_drone_claim_rejects_unrelated_manila_page(self) -> None:
        context = (
            "AI drones at 3D mapping, gamit ng Maynila para sa disaster response at digital governance.\n"
            "Ibinida ng Manila City Government ang paggamit ng AI drones at 3D mapping system."
        )
        claim = "Yung drone na ito is not an ordinary drone."
        query, subject = build_evidence_query(claim, context)
        self.assertEqual(subject, "Manila City Government")
        self.assertIn("drone", query)
        self.assertIn("mapping", query)
        unrelated = EvidenceItem(
            provider="Wikipedia", source_type="Encyclopedic context", title="Rey Malonzo",
            url="https://tl.wikipedia.org/wiki/Rey_Malonzo", publisher="Wikipedia contributors",
            snippet="Tondo Manila, kung saan siya ay naging scholar ng Manila City Government.",
            relationship="context", caveat="Context only.",
        )
        relevant = EvidenceItem(
            provider="Wikipedia", source_type="Encyclopedic context", title="Unmanned aerial vehicle",
            url="https://en.wikipedia.org/wiki/Unmanned_aerial_vehicle", publisher="Wikipedia contributors",
            snippet="A drone can carry mapping sensors and support disaster response operations.",
            relationship="context", caveat="Context only.",
        )
        self.assertFalse(evidence_item_relevant(unrelated, claim, subject, context))
        self.assertTrue(evidence_item_relevant(relevant, claim, subject, context))

    def test_article_subject_words_alone_do_not_make_evidence_relevant(self) -> None:
        context = (
            "AI drones at 3D mapping, gamit ng Maynila para sa disaster response at digital governance.\n"
            "Ibinida ng Manila City Government ang AI drones at 3D mapping system."
        )
        claim = (
            "Ibinida ng Manila City Government ang paggamit ng artificial intelligence drones at 3D mapping "
            "para sa disaster response at urban planning."
        )
        _, subject = build_evidence_query(claim, context)
        unrelated = EvidenceItem(
            provider="Wikipedia", source_type="Encyclopedic context", title="Rey Malonzo",
            url="https://tl.wikipedia.org/wiki/Rey_Malonzo", publisher="Wikipedia contributors",
            snippet="Naging scholar siya ng Manila City Government.", relationship="context", caveat="Context only.",
        )
        self.assertFalse(evidence_item_relevant(unrelated, claim, subject, context))

    def test_question_is_not_selected_as_a_factual_claim(self) -> None:
        result = analyze(AnalyzeRequest(text="Why is it very important? The city published a technical report about the project."))
        self.assertEqual(result.sentences[0].claim_type, "General statement")
        self.assertFalse(any(claim.text == "Why is it very important?" and claim.selected for claim in result.claims))

    def test_external_fact_check_ratings_are_attributed_relationships(self) -> None:
        self.assertEqual(rating_relationship("False"), "contradicts")
        self.assertEqual(rating_relationship("Mostly True"), "supports")
        self.assertEqual(rating_relationship("Mixture"), "context")

    def test_evidence_snippets_remove_markup_and_are_limited(self) -> None:
        cleaned = clean_evidence_text("<span>Example &amp; evidence</span> " + "word " * 200, 80)
        self.assertNotIn("<span>", cleaned)
        self.assertIn("Example & evidence", cleaned)
        self.assertLessEqual(len(cleaned), 80)

    def test_ambiguous_claim_uses_article_subject_and_rejects_us_results(self) -> None:
        context = "Highlights: Day 13 of Sara Duterte impeachment trial. The Philippine vice-president faces a Senate trial."
        claim = "She dismissed the case as political harassment and said the trial was intended to block her presidential ambitions."
        query, subject = build_evidence_query(claim, context)
        self.assertEqual(evidence_subject(context), "Sara Duterte")
        self.assertIn("Sara Duterte", query)
        trump_result = EvidenceItem(
            provider="Wikipedia", source_type="Encyclopedic context", title="Prosecution of Donald Trump in New York",
            url="https://en.wikipedia.org/wiki/Prosecution_of_Donald_Trump_in_New_York", publisher="Wikipedia contributors",
            snippet="A presidential immunity argument in a New York trial.", relationship="context", caveat="Context only.",
        )
        duterte_result = EvidenceItem(
            provider="Wikipedia", source_type="Encyclopedic context", title="Sara Duterte",
            url="https://en.wikipedia.org/wiki/Sara_Duterte", publisher="Wikipedia contributors",
            snippet="Sara Duterte is vice president of the Philippines and faced impeachment proceedings.", relationship="context", caveat="Context only.",
        )
        self.assertFalse(evidence_item_relevant(trump_result, claim, subject))
        self.assertTrue(evidence_item_relevant(duterte_result, claim, subject))

    def test_product_title_is_not_mistaken_for_a_person_subject(self) -> None:
        context = (
            "Natural Alternative to Sudocrem for Nappy Rash. "
            "New Dawn Organics offers a Nappy Rash Natural Remedy Cream. "
            + ("Product description. " * 40)
            + "Healing Properties"
        )
        query, subject = build_evidence_query(
            "Our natural Nappy Rash Cream uses certified organic ingredients.", context
        )
        self.assertIsNone(subject)
        self.assertIn("nappy rash cream", query)
        self.assertNotIn("alternative", query)

    def test_nappy_rash_claim_rejects_generic_natural_materials(self) -> None:
        claim = (
            "Our natural Nappy Rash Cream is carefully formulated with certified organic ingredients, "
            "offering a gentle, soothing, and effective solution for your baby's skin."
        )
        unrelated = EvidenceItem(
            provider="Wikipedia", source_type="Encyclopedic context", title="Alternative natural materials",
            url="https://en.wikipedia.org/wiki/Alternative_natural_materials", publisher="Wikipedia contributors",
            snippet="Natural building materials include rock, adobe, and wood.", relationship="context",
            caveat="Context only.",
        )
        wrong_treatment = EvidenceItem(
            provider="Crossref", source_type="Scholarly work", title="Development of a topical cream",
            url="https://doi.org/10.0000/example", publisher="Example Journal",
            snippet="A natural pediculosis agent for treating head lice.", relationship="context",
            caveat="Research lead.",
        )
        relevant = EvidenceItem(
            provider="Wikipedia", source_type="Encyclopedic context", title="Diaper rash",
            url="https://en.wikipedia.org/wiki/Irritant_diaper_dermatitis", publisher="Wikipedia contributors",
            snippet="Diaper rash can be managed with a barrier cream and gentle skin care.", relationship="context",
            caveat="Context only.",
        )
        self.assertFalse(evidence_item_relevant(unrelated, claim, None))
        self.assertFalse(evidence_item_relevant(wrong_treatment, claim, None))
        self.assertTrue(evidence_item_relevant(relevant, claim, None))

    def test_article_domain_protects_short_claims_from_generic_matches(self) -> None:
        claim = "Your baby's skin is delicate and deserves the gentlest care."
        context = "Natural Alternative to Sudocrem for Nappy Rash. Advice about treating nappy rash."
        unrelated = EvidenceItem(
            provider="Wikipedia", source_type="Encyclopedic context", title="Self-healing",
            url="https://en.wikipedia.org/wiki/Self-healing", publisher="Wikipedia contributors",
            snippet="Self-healing materials can recover from damage.", relationship="context", caveat="Context only.",
        )
        relevant = EvidenceItem(
            provider="Wikipedia", source_type="Encyclopedic context", title="Irritant diaper dermatitis",
            url="https://en.wikipedia.org/wiki/Irritant_diaper_dermatitis", publisher="Wikipedia contributors",
            snippet="Diaper rash affects delicate skin in the nappy area.", relationship="context", caveat="Context only.",
        )
        self.assertFalse(evidence_item_relevant(unrelated, claim, None, context))
        self.assertTrue(evidence_item_relevant(relevant, claim, None, context))


class ClinicalTrialRegistryTests(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    def study_fixture() -> dict:
        return {
            "protocolSection": {
                "identificationModule": {
                    "nctId": "NCT04280705",
                    "briefTitle": "Adaptive COVID-19 Treatment Trial",
                    "organization": {"fullName": "National Institute of Allergy and Infectious Diseases"},
                },
                "statusModule": {
                    "overallStatus": "COMPLETED",
                    "studyFirstPostDateStruct": {"date": "2020-02-21"},
                },
                "sponsorCollaboratorsModule": {
                    "leadSponsor": {"name": "National Institute of Allergy and Infectious Diseases (NIAID)"},
                    "collaborators": [],
                },
                "conditionsModule": {"conditions": ["COVID-19"]},
                "armsInterventionsModule": {"interventions": [{"name": "Remdesivir"}]},
                "contactsLocationsModule": {"locations": []},
            },
            "hasResults": False,
        }

    def test_registry_item_confirms_id_but_not_treatment_effectiveness(self) -> None:
        item = clinical_trial_item(
            self.study_fixture(),
            "The National Institute of Allergy and Infectious Diseases registered trial NCT04280705.",
        )
        self.assertIsNotNone(item)
        self.assertEqual(item.relationship, "supports")
        self.assertEqual(item.source_type, "Clinical trial registry")
        self.assertIn("does not prove", item.caveat.lower())
        self.assertEqual(item.relevance_score, 100)

    def test_registry_item_flags_named_institute_mismatch(self) -> None:
        item = clinical_trial_item(
            self.study_fixture(),
            "The Northstar Wellness Institute ran clinical trial NCT04280705.",
        )
        self.assertIsNotNone(item)
        self.assertEqual(item.relationship, "contradicts")
        self.assertIn("conflicts", item.external_rating.lower())
        self.assertIn("Northstar Wellness Institute", item.snippet)

    def test_registry_outcome_claim_is_context_when_no_results_are_posted(self) -> None:
        item = clinical_trial_item(
            self.study_fixture(),
            "Clinical trial NCT04280705 proves remdesivir safely cures COVID-19.",
        )
        self.assertIsNotNone(item)
        self.assertEqual(item.relationship, "context")
        self.assertEqual(item.directness, "Research lead")
        self.assertIn("no results posted", item.external_rating.lower())

    def test_registry_condition_mismatch_is_a_direct_contradiction(self) -> None:
        item = clinical_trial_item(
            self.study_fixture(),
            "Clinical trial NCT04280705 evaluates remdesivir for cancer.",
        )
        self.assertIsNotNone(item)
        self.assertEqual(item.relationship, "contradicts")
        self.assertIn("cancer", item.snippet.lower())

    def test_registry_intervention_mismatch_is_a_direct_contradiction(self) -> None:
        item = clinical_trial_item(
            self.study_fixture(),
            "Clinical trial NCT04280705 evaluated pembrolizumab in COVID-19 patients.",
        )
        self.assertIsNotNone(item)
        self.assertEqual(item.relationship, "contradicts")
        self.assertIn("pembrolizumab", item.snippet.lower())

    def test_organization_acronym_matches_full_registry_name(self) -> None:
        self.assertTrue(organization_matches("NIAID", "National Institute of Allergy and Infectious Diseases (NIAID)"))

    async def test_nonexistent_well_formed_identifier_becomes_a_cautious_registry_warning(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            self.assertTrue(str(request.url).endswith("/NCT99999999"))
            return httpx.Response(404, request=request)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            items, warnings = await search_clinical_trials(
                client,
                "A clinical trial identified as NCT99999999 proves this supplement cures diabetes.",
            )
        self.assertFalse(warnings)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].relationship, "contradicts")
        self.assertEqual(items[0].external_rating, "Registry record not found")
        self.assertIn("another national or international registry", items[0].caveat)

    async def test_registry_retries_one_transient_provider_failure(self) -> None:
        attempts = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal attempts
            attempts += 1
            return httpx.Response(503 if attempts == 1 else 404, request=request)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            items, warnings = await search_clinical_trials(client, "Trial NCT99999999 is registered.")
        self.assertEqual(attempts, 2)
        self.assertFalse(warnings)
        self.assertEqual(items[0].relationship, "contradicts")

    def test_different_negative_registry_lookups_are_not_deduplicated(self) -> None:
        identifier = missing_clinical_trial_item("NCT99999999", "Trial NCT99999999 exists.", identifier=True)
        institution = missing_clinical_trial_item(
            "Northstar Wellness Institute",
            "Northstar Wellness Institute registered a clinical study.",
            identifier=False,
        )
        self.assertNotEqual(evidence_fingerprint(identifier), evidence_fingerprint(institution))

    def test_generic_missing_sponsor_is_inconclusive_not_a_contradiction(self) -> None:
        item = missing_clinical_trial_item(
            "Northstar Wellness Institute",
            "A clinical study from Northstar Wellness Institute reported a result.",
            identifier=False,
        )
        self.assertEqual(item.relationship, "context")
        self.assertEqual(item.directness, "Research lead")

    def test_explicit_clinicaltrials_sponsor_assertion_can_be_contradicted(self) -> None:
        item = missing_clinical_trial_item(
            "Northstar Wellness Institute",
            "Northstar Wellness Institute says it registered the study on ClinicalTrials.gov.",
            identifier=False,
            explicit_registry_assertion=True,
        )
        self.assertEqual(item.relationship, "contradicts")
        self.assertEqual(item.directness, "Direct fact-check")

    def test_context_identifier_does_not_hide_a_claim_specific_institute_check(self) -> None:
        claim = "A clinical study from the Northstar Wellness Institute reported a cancer cure."
        context = claim + " A later sentence cites NCT99999999."
        item = missing_clinical_trial_item("Northstar Wellness Institute", claim, identifier=False)
        self.assertTrue(evidence_item_relevant(item, claim, "Northstar Wellness Institute", context))


if __name__ == "__main__":
    unittest.main()
