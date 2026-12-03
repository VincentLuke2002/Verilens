import io
import asyncio
import ipaddress
import os
import re
import socket
import xml.etree.ElementTree as ET
from collections import Counter
from html import unescape
from html.parser import HTMLParser
from typing import Literal
from urllib import robotparser
from urllib.parse import quote, urljoin, urlparse

import fitz
import httpx
import pytesseract
import spacy
from lingua import LanguageDetectorBuilder
from fastapi import FastAPI, File, HTTPException, UploadFile
from PIL import Image, ImageEnhance, ImageOps
from pydantic import BaseModel, Field
from trafilatura import extract as extract_article_text
from trafilatura import extract_metadata
from model_runtime import get_model_bundle


SCANNER_VERSION = "0.14.0"
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_PDF_PAGES = 30
MAX_ARTICLE_BYTES = 2 * 1024 * 1024
MAX_REDIRECTS = 5
ARTICLE_RESPONSE_TIMEOUT_SECONDS = 25.0
ARTICLE_REQUEST_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Cache-Control": "no-cache",
    "Upgrade-Insecure-Requests": "1",
}
PUBLIC_WEB_USER_AGENT = "VeriLensResearchBot/0.14 (+http://localhost:8081; local research prototype)"
PUBLIC_WEB_HEADERS = {
    "User-Agent": PUBLIC_WEB_USER_AGENT,
    "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.2",
    "Accept-Language": "en,fil;q=0.9,tl;q=0.9",
}

app = FastAPI(
    title="VeriLens Analysis API",
    version=SCANNER_VERSION,
    description="Explainable local content extraction and sentence-level reliability review.",
)

try:
    NLP = spacy.load("en_core_web_sm")
except OSError:
    NLP = None

try:
    LANGUAGE_DETECTOR = LanguageDetectorBuilder.from_all_spoken_languages().with_low_accuracy_mode().build()
except Exception:
    LANGUAGE_DETECTOR = None


class AnalyzeRequest(BaseModel):
    text: str = Field(min_length=20, max_length=50_000)
    content_type: Literal["generic", "article", "social"] = "generic"


class ArticleUrlRequest(BaseModel):
    url: str = Field(min_length=10, max_length=2048)


class EvidenceBatchRequest(BaseModel):
    claims: list[str] = Field(min_length=1, max_length=60)
    context: str | None = Field(default=None, max_length=5_000)


class EvidenceItem(BaseModel):
    provider: str
    source_type: Literal["Fact-check review", "Clinical trial registry", "Encyclopedic context", "Structured data", "Scholarly work", "Public web article"]
    title: str
    url: str
    publisher: str | None = None
    published_at: str | None = None
    snippet: str
    external_rating: str | None = None
    relationship: Literal["supports", "contradicts", "context"] = "context"
    caveat: str
    source_quality: int = Field(default=50, ge=0, le=100)
    directness: Literal["Direct fact-check", "Research lead", "Background context"] = "Background context"
    relevance_score: int = Field(default=0, ge=0, le=100)
    open_access_url: str | None = None
    integrity_status: str | None = None
    provenance_notes: list[str] = Field(default_factory=list)
    relevance_method: str = "Transparent rules"
    relevance_model_version: str | None = None
    verification_gate: str | None = None
    corroborated_by: list[str] = Field(default_factory=list)


class ClaimEvidenceResult(BaseModel):
    claim: str
    items: list[EvidenceItem]
    providers_searched: list[str]
    warnings: list[str]
    status: Literal["complete", "partial", "failed"] = "complete"
    providers_completed: list[str] = Field(default_factory=list)


class EvidenceBatchResponse(BaseModel):
    results: list[ClaimEvidenceResult]
    limitation: str


class ProviderStatus(BaseModel):
    name: str
    category: str
    enabled: bool
    requires_configuration: bool
    role: str
    limitation: str


class TextSpan(BaseModel):
    text: str
    start: int
    end: int


class AnalysisFlag(BaseModel):
    code: str
    category: str
    label: str
    severity: Literal["low", "medium", "high"]
    explanation: str
    review_question: str
    spans: list[TextSpan]


class EmotionalSignal(BaseModel):
    emotion: str
    matched_text: str
    span: TextSpan
    intensity: Literal["low", "moderate", "high"]
    voice: Literal["Author or narrator", "Quoted speaker", "Attributed source"]
    target: str | None
    explanation: str


class SentenceEmotionAnalysis(BaseModel):
    detected: bool
    dominant_emotion: str | None
    intensity_score: int
    voice: Literal["Author or narrator", "Quoted speaker", "Attributed source", "Mixed", "None"]
    target: str | None
    signals: list[EmotionalSignal]
    explanation: str


class CandidateClaim(BaseModel):
    text: str
    source_sentence: str
    claim_type: Literal["Factual claim", "Opinion", "Prediction", "Interpretation", "General statement"]
    selected: bool
    checkworthiness: int
    review_priority: Literal["Low", "Moderate", "High"]
    concerns: list[str]
    missing_context: list[str]
    model_label: str | None = None
    model_confidence: float | None = None
    classification_source: str = "Transparent rules"


class SentenceAnalysis(BaseModel):
    index: int
    text: str
    claim_type: str
    checkworthiness: int
    review_priority: Literal["Low", "Moderate", "High"]
    flags: list[AnalysisFlag]
    missing_context: list[str]
    positive_signals: list[str]
    emotional_analysis: SentenceEmotionAnalysis
    claim_elements: dict[str, list[str]]
    verification_steps: list[str]
    evidence_needed: list[str]
    reasoning_checks: list[str]


class DocumentMetrics(BaseModel):
    word_count: int
    sentence_count: int
    paragraph_count: int
    average_sentence_words: float
    average_word_length: float
    lexical_diversity: float
    reading_ease: float
    estimated_grade_level: float
    exclamation_count: int
    question_count: int
    all_caps_word_count: int
    numeric_expression_count: int
    attribution_count: int
    url_count: int


class CommunicationAnalysis(BaseModel):
    main_message: str
    writing_style: str
    tones: list[str]
    indicators: list[str]
    certainty_language: list[str]
    uncertainty_language: list[str]
    dominant_emotion: str | None
    emotional_intensity: int
    author_emotional_signals: int
    quoted_emotional_signals: int
    sensationalism_score: int = Field(ge=0, le=100)
    sensationalism_level: Literal["Low", "Moderate", "High"]
    sensationalism_signals: list[str]


class StanceToneAudit(BaseModel):
    claims_audited: int
    formally_framed_claims: int
    domains_audited: list[str]
    health_claims_detected: int
    neutrality_risk_score: int = Field(ge=0, le=100)
    risk_level: Literal["Low", "Moderate", "High"]
    mimicked_neutrality_detected: bool
    presentation: str
    signals: list[str]
    explanation: str
    review_questions: list[str]


class ArticleUnderstanding(BaseModel):
    likely_purpose: str
    purpose_confidence: Literal["Low", "Moderate", "High"]
    main_message: str
    supporting_points: list[str]
    author_stance: str
    stance_target: str | None
    topic_keywords: list[str]
    content_domains: list[str]
    explanation: str


class ScanSummary(BaseModel):
    sentences_scanned: int
    sentences_skipped: int = 0
    sentences_with_flags: int
    high_priority_sentences: int
    moderate_priority_sentences: int
    total_flags: int
    categories: dict[str, int]
    overall_review_priority: Literal["Low", "Moderate", "High"]
    explanation: str


class ContentAssessment(BaseModel):
    content_format: str
    warning_level: Literal["Low", "Moderate", "High"]
    warning_title: str
    warning_message: str
    factual_status: Literal["Not factually verified"]
    detected_tactics: list[str]
    recommended_action: str


class LanguageAnalysis(BaseModel):
    language_code: str
    language_name: str
    confidence: float = Field(ge=0, le=1)
    coverage: Literal["Full", "Targeted", "Limited"]
    is_code_switched: bool
    capabilities: list[str]
    limitations: list[str]


class AnalyzeResponse(BaseModel):
    scanner_version: str
    normalized_text: str
    document_metrics: DocumentMetrics
    scan_summary: ScanSummary
    sentences: list[SentenceAnalysis]
    skipped_sentences: list[str] = Field(default_factory=list)
    claims: list[CandidateClaim]
    article_understanding: ArticleUnderstanding
    communication: CommunicationAnalysis
    stance_tone_audit: StanceToneAudit
    content_assessment: ContentAssessment
    language_analysis: LanguageAnalysis
    limitation: str


class ExtractionResponse(BaseModel):
    filename: str
    content_type: str
    extraction_method: str
    text: str
    page_count: int | None = None
    ocr_confidence: float | None = None
    warnings: list[str]
    source_url: str | None = None
    title: str | None = None
    author: str | None = None
    publication_date: str | None = None
    publisher: str | None = None
    archive_url: str | None = None
    archive_timestamp: str | None = None
    domain_created_at: str | None = None
    domain_registrar: str | None = None
    provenance_warnings: list[str] = Field(default_factory=list)
    content_kind: Literal["article", "social"] = "article"
    media_url: str | None = None
    media_alt: str | None = None


Rule = tuple[str, str, str, str, str, str, re.Pattern[str]]

RULES: list[Rule] = [
    (
        "vague_attribution", "Source transparency", "Vague or unnamed source", "high",
        "The wording attributes information to a source that is not specifically identified.",
        "Who exactly made this statement, and can the original source be opened?",
        re.compile(r"\b(experts say|experts agree|scientists say|researchers say|studies show|research shows|sources say|officials say|people say|it is known|reports say)\b", re.I),
    ),
    (
        "anonymous_authority", "Source transparency", "Unspecified authority appeal", "high",
        "Authority is invoked without enough information to assess expertise, relevance, or independence.",
        "Is the expert, institution, report, or study named and directly linked?",
        re.compile(r"\b(leading experts|top scientists|a doctor said|an insider revealed|reliable sources|trusted sources)\b", re.I),
    ),
    (
        "absolute_certainty", "Certainty", "Absolute or universal wording", "medium",
        "Absolute terms can hide exceptions and make a claim broader than the available evidence.",
        "Does the evidence really cover every person, case, location, and time period?",
        re.compile(r"\b(always|never|everyone|nobody|all people|no one|completely|totally|undeniably|without exception|100% guaranteed)\b", re.I),
    ),
    (
        "certainty_claim", "Certainty", "Strong certainty without visible support", "medium",
        "The sentence uses high-certainty language that should be matched to equally strong evidence.",
        "What direct evidence justifies this level of certainty?",
        re.compile(r"\b(proven|definitely|certainly|guaranteed|undeniable|obviously|clearly proves|no doubt)\b", re.I),
    ),
    (
        "urgency", "Persuasion", "Urgency pressure", "medium",
        "Urgent wording can reduce the time readers take to verify a claim before reacting.",
        "Would the claim remain persuasive without the demand for immediate action?",
        re.compile(r"\b(breaking|urgent|act now|right now|immediately|before it is too late|limited time|hurry)\b", re.I),
    ),
    (
        "share_pressure", "Persuasion", "Pressure to share", "high",
        "The content encourages distribution before the reader has verified the underlying claim.",
        "Can the claim be checked before it is shared?",
        re.compile(r"\b(share this|share now|share it with everyone|share with everyone|spread the word|send this to everyone|repost before|make this viral)\b", re.I),
    ),
    (
        "appeal_to_pity", "Persuasion", "Appeal to pity", "medium",
        "The wording asks the reader to accept or share a claim because of sympathy, suffering, or guilt rather than because supporting evidence is shown.",
        "What evidence supports the factual claim independently of the request for sympathy?",
        re.compile(r"\b(if you care|have a heart|have mercy|think of the children|think about the children|only a heartless person|how could you ignore|please share to help|don'?t let .{1,50} suffer|imagine if this (?:was|were) your|their suffering proves)\b", re.I),
    ),
    (
        "guilt_pressure", "Persuasion", "Guilt or moral-pressure appeal", "medium",
        "The sentence pressures readers by implying that disagreement, inaction, or hesitation makes them uncaring or immoral.",
        "Can the claim be evaluated without judging the reader's character or compassion?",
        re.compile(r"\b(if you don'?t share|if you stay silent|silence means you support|you should be ashamed|any decent person|real friends will share|prove you care)\b", re.I),
    ),
    (
        "secrecy_frame", "Framing", "Conspiracy or secrecy framing", "high",
        "The wording discourages trust in outside verification by suggesting that information is being deliberately hidden.",
        "Is there independent evidence of concealment, and are alternative explanations considered?",
        re.compile(r"\b(they don'?t want you to know|what they are hiding|mainstream media won'?t tell you|being covered up|secret truth|wake up)\b", re.I),
    ),
    (
        "bandwagon", "Persuasion", "Bandwagon appeal", "medium",
        "Popularity or assumed agreement is presented as a reason to accept the statement.",
        "Is there evidence beyond the claim that many people believe it?",
        re.compile(r"\b(everyone knows|millions agree|people everywhere|the whole world knows|most people know)\b", re.I),
    ),
    (
        "loaded_language", "Language", "Emotionally loaded wording", "medium",
        "Strong evaluative language may influence the reader before evidence is considered.",
        "How would the statement read if the emotionally charged words were replaced with neutral terms?",
        re.compile(r"\b(corrupt|evil|disgusting|shocking|outrageous|disaster|traitor|criminals?|crooked|radical|destroy|catastrophic|miracle|scam)\b", re.I),
    ),
    (
        "fear_appeal", "Emotion", "Fear-oriented language", "medium",
        "The sentence uses danger or threat language that may amplify perceived risk.",
        "What is the measured likelihood and scale of the stated danger?",
        re.compile(r"\b(terrifying|deadly threat|grave danger|panic|your family is at risk|could kill you|fear|nightmare|crisis)\b", re.I),
    ),
    (
        "personal_attack", "Argumentation", "Personal attack", "high",
        "The wording attacks a person or group instead of directly addressing the evidence for the claim.",
        "What evidence remains if the personal description is removed?",
        re.compile(r"\b(idiot|moron|liar|stupid|incompetent fool|brainwashed|sheep)\b", re.I),
    ),
    (
        "false_dilemma", "Argumentation", "Possible false dilemma", "medium",
        "The statement may present only two choices even though other alternatives could exist.",
        "What additional options or mixed positions are excluded?",
        re.compile(r"\b(either .{1,80} or|you are either|only two choices|with us or against us)\b", re.I),
    ),
    (
        "anecdotal_generalization", "Evidence quality", "Anecdote used as broad evidence", "medium",
        "A personal experience may be relevant, but one case alone cannot establish a general pattern.",
        "Is there broader, representative evidence supporting the general conclusion?",
        re.compile(r"\b(my friend|my neighbor|someone i know|i heard about|in my experience|one person)\b", re.I),
    ),
    (
        "causal_language", "Reasoning", "Causal relationship asserted", "medium",
        "Causal wording requires evidence that rules out coincidence and alternative causes.",
        "Does the cited evidence establish causation rather than only correlation?",
        re.compile(r"\b(caused|causes|led to|results in|because of this|is responsible for|proves that .{0,60} caused)\b", re.I),
    ),
    (
        "promotional_claim", "Evidence quality", "Promotional or extraordinary claim", "high",
        "Health, financial, or performance promises require specific and independently verifiable evidence.",
        "Is there a named study, regulator, trial, or primary dataset supporting this promise?",
        re.compile(r"\b(cures?|heals?|risk[- ]free|instant results|make money fast|guaranteed return|secret remedy|miracle treatment)\b", re.I),
    ),
    (
        "viral_health_hashtag", "Sensationalism", "Viral health-cure hashtag", "high",
        "A shareable cure or disease hashtag compresses a complex health claim into promotional certainty.",
        "Which registered trial, regulator, or clinical guideline supports the claim behind this hashtag?",
        re.compile(r"#(?:(?:cures?|heals?|beats?|ends?|stops?)[_-]?(?:cancer|diabetes|disease|virus|covid|pain|autism|obesity)|(?:cancer|diabetes|disease|covid)[_-]?(?:cure|healing)|miracle[_-]?cure)\b", re.I),
    ),
    (
        "hyperbolic_health_marketing", "Sensationalism", "Hyperbolic health marketing", "high",
        "Breakthrough and miracle-style wording can make preliminary or absent evidence sound conclusive.",
        "What was actually measured, in whom, and has an independent clinical source confirmed it?",
        re.compile(r"\b(?:miracle cure|secret cure|game[- ]chang(?:er|ing)|revolutionary breakthrough|medical breakthrough of the century|doctors? hate this|one weird trick|scientists? (?:are )?stunned|clinically proven cure|cure(?:s|d)? every|ends? cancer|works? like magic|instant(?:ly)? heals?|guaranteed healing)\b", re.I),
    ),
    (
        "supply_panic", "Sensationalism", "Supply-chain panic or scarcity cue", "high",
        "Scarcity and supply-panic wording can pressure readers to buy, stockpile, or share before checking the claim.",
        "Is there a dated notice from the manufacturer, regulator, distributor, or supply authority confirming this shortage?",
        re.compile(r"\b(?:supply chain (?:is )?(?:collapsing|collapse|crisis)|running out everywhere|supplies? (?:are |is )?(?:gone|vanishing|running out)|before (?:the )?shelves? (?:are |go )?empty|stock up(?: now)?|buy now before|order now before|last chance|only \d+ left|limited supply|won'?t be available|shortage will leave you without)\b", re.I),
    ),
    (
        "pseudoscientific_hype", "Sensationalism", "Pseudo-scientific marketing jargon", "medium",
        "Scientific-sounding language is used in a broad promotional way without identifying a measurable mechanism or result.",
        "Can each technical term be tied to a defined outcome, validated method, and accessible study?",
        re.compile(r"\b(?:quantum healing|cellular frequenc(?:y|ies)|vibrational medicine|energy alignment|removes? (?:all )?toxins?|detox(?:es|ifies)? (?:your|the) body|supercharges? immunity|boosts? immunity instantly|activates? (?:the )?body'?s healing|resets? (?:your|the) cells?|natural means safe)\b", re.I),
    ),
    (
        "malformed_trial_identifier", "Source transparency", "Malformed clinical-trial identifier", "high",
        "The text resembles a ClinicalTrials.gov NCT identifier but does not use the required eight digits.",
        "What is the exact registry identifier, and does its official record match the claimed study, sponsor, and intervention?",
        re.compile(r"\bNCT\d{1,7}\b|\bNCT\d{9,}\b", re.I),
    ),
]

RULES.extend([
    (
        "citation_marker_only", "Source transparency", "Citation marker without an accessible source", "high",
        "A footnote-style marker appears, but the sentence does not identify or link the source it refers to.",
        "What complete reference does this marker point to, and can the cited material be opened?",
        re.compile(r"\[(?:\d{1,3}|citation needed|source)\]", re.I),
    ),
    (
        "commercial_self_claim", "Conflict of interest", "Seller makes a claim about its own product", "high",
        "The author appears to be promoting their own product or service, so independent evidence is especially important.",
        "Is this claim confirmed by an independent test, regulator, certification record, or study not funded by the seller?",
        re.compile(r"\b(?:our|we offer|we provide)\b.{0,100}\b(?:product|cream|supplement|service|remedy|formula|course|investment|device)\b", re.I),
    ),
    (
        "testimonial_evidence", "Evidence quality", "Testimonial presented as evidence", "medium",
        "A testimonial can describe one experience but cannot establish typical effectiveness, safety, or causation.",
        "What controlled or representative evidence shows that this experience is typical?",
        re.compile(r"\b(?:worked for me|changed my life|my results|customer(?:s)? say|testimonial|before and after)\b", re.I),
    ),
    (
        "unsupported_superlative", "Evidence quality", "Superlative or ranking needs a defined comparison", "medium",
        "A strongest, safest, fastest, or number-one claim needs a defined market, measurement method, and comparison set.",
        "Who measured this ranking, across which alternatives, using what criteria and date?",
        re.compile(r"\b(?:best|safest|fastest|strongest|most effective|number one|#1|world'?s leading)\b", re.I),
    ),
    (
        "causal_sequence", "Reasoning", "Sequence may be presented as causation", "medium",
        "A change happening after another event does not by itself show that the first event caused the second.",
        "What evidence rules out coincidence, prior trends, selection effects, and other causes?",
        re.compile(r"\b(?:after|since)\b.{1,100}\b(?:caused|because|therefore|that is why|resulted in)\b", re.I),
    ),
    (
        "time_sensitive_claim", "Timeliness", "Time-sensitive wording", "medium",
        "Words such as current, today, and latest can become outdated quickly and require a dated source.",
        "What is the source publication date, and is a newer authoritative update available?",
        re.compile(r"\b(?:currently|today|now|latest|as of today|this week|this month)\b", re.I),
    ),
    (
        "quote_without_attribution", "Source transparency", "Quotation without nearby attribution", "medium",
        "Quoted wording is present without a clearly named speaker or source in the same sentence.",
        "Who said this, when and where was it said, and does the full transcript preserve the same meaning?",
        re.compile(r"(?:\"[^\"\n]{12,}\"|“[^”\n]{12,}”)", re.I),
    ),
])

# Filipino/Tagalog rules are explicit and reviewable. They detect presentation
# signals only; they never turn a phrase match into a truth verdict.
RULES.extend([
    (
        "vague_attribution", "Source transparency", "Vague or unnamed source", "high",
        "The wording attributes information to a source that is not specifically identified.",
        "Sino mismo ang nagsabi nito, at mabubuksan ba ang orihinal na sanggunian?",
        re.compile(r"\b(?:ayon sa mga eksperto|sabi ng mga eksperto|ayon sa mga siyentipiko|sabi ng mga opisyal|ayon sa mga ulat|may nagsabi|sinasabi nila)\b", re.I),
    ),
    (
        "absolute_certainty", "Certainty", "Absolute or universal wording", "medium",
        "Absolute terms can hide exceptions and make a claim broader than the available evidence.",
        "Saklaw ba talaga ng ebidensiya ang bawat tao, kaso, lugar, at panahon?",
        re.compile(r"\b(?:tiyak|sigurado|walang duda|palagi|lagi|hindi kailanman|lahat ng tao|walang sinuman|isang daang porsiyento)\b", re.I),
    ),
    (
        "share_pressure", "Persuasion", "Pressure to share", "high",
        "The content encourages distribution before the reader has verified the underlying claim.",
        "Maaari bang beripikahin muna ang pahayag bago ito ibahagi?",
        re.compile(r"\b(?:ibahagi ito|i-share ito|i-share mo ito|ipakalat ito|ipasa sa lahat|gawing viral|i-post agad)\b", re.I),
    ),
    (
        "urgency", "Persuasion", "Urgency pressure", "medium",
        "Urgent wording can reduce the time readers take to verify a claim before reacting.",
        "Mananatili bang kapani-paniwala ang pahayag kung aalisin ang pressure na kumilos agad?",
        re.compile(r"\b(?:ngayon na|agad-agad|bago mahuli ang lahat|habang may oras pa|kagyat|breaking)\b", re.I),
    ),
    (
        "appeal_to_pity", "Persuasion", "Appeal to pity", "medium",
        "The wording asks the reader to accept or share a claim because of sympathy rather than because evidence is shown.",
        "Anong ebidensiya ang sumusuporta sa pahayag bukod sa panawagan sa awa?",
        re.compile(r"\b(?:kung may malasakit ka|maawa kayo|maawa ka|isipin ang mga bata|tulungan ang kawawa|kung may puso ka)\b", re.I),
    ),
    (
        "guilt_pressure", "Persuasion", "Guilt or moral-pressure appeal", "medium",
        "The sentence pressures readers by suggesting that not sharing or disagreeing makes them uncaring.",
        "Masusuri ba ang pahayag nang hindi hinuhusgahan ang pagkatao o malasakit ng mambabasa?",
        re.compile(r"\b(?:kung hindi mo ibabahagi|kapag hindi mo shinare|wala kang puso|dapat kang mahiya|patunayan mong may malasakit ka)\b", re.I),
    ),
    (
        "secrecy_frame", "Framing", "Conspiracy or secrecy framing", "high",
        "The wording discourages outside verification by alleging deliberate concealment.",
        "May hiwalay bang ebidensiya ng pagtatago, at nasuri ba ang ibang paliwanag?",
        re.compile(r"\b(?:ayaw nilang malaman mo|tinatago nila|hindi ito sasabihin ng media|lihim na katotohanan|gumising kayo)\b", re.I),
    ),
    (
        "loaded_language", "Language", "Emotionally loaded wording", "medium",
        "Strong evaluative language may influence the reader before evidence is considered.",
        "Paano mababasa ang pahayag kung papalitan ng neutral na salita ang emosyonal na pananalita?",
        re.compile(r"\b(?:nakakagalit|nakakatakot|nakakagulat|kasuklam-suklam|kahiya-hiya|traydor|korap|himala|panloloko)\b", re.I),
    ),
])

OPINION_PATTERN = re.compile(r"\b(i think|i believe|in my view|in my opinion|best|worst|should|unfair|wonderful|terrible)\b", re.I)
PREDICTION_PATTERN = re.compile(r"\b(will|could|might|may|expected to|likely to|next year|in the future)\b", re.I)
INTERPRETATION_PATTERN = re.compile(r"\b(shows that|proves that|suggests that|means that|demonstrates that|reveals that)\b", re.I)
NUMERIC_PATTERN = re.compile(r"(?<!\w)(?:[$€£₱]\s*)?\d+(?:[.,]\d+)?\s*(?:%|percent|million|billion|trillion|people|cases|deaths|votes|years?)?", re.I)
DATE_PATTERN = re.compile(r"\b(?:19|20)\d{2}\b|\b(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+\d{1,2}(?:,\s*\d{4})?\b", re.I)
ATTRIBUTION_PATTERN = re.compile(r"\baccording to\b|\breported by\b|\bdata from\b|\bpublished by\b|\bcited by\b", re.I)
URL_PATTERN = re.compile(r"https?://\S+|www\.\S+", re.I)
COMPARISON_PATTERN = re.compile(r"\b(increased|decreased|rose|fell|dropped|grew|declined|higher|lower|more|less|record high|record low)\b", re.I)
HEDGE_PATTERN = re.compile(r"\b(may|might|could|possibly|appears|suggests|reportedly|approximately|estimated|likely|unlikely|maaaring|posible|tila|lumalabas na|iniulat na|tinatayang)\b", re.I)
CERTAINTY_PATTERN = re.compile(r"\b(definitely|certainly|proven|guaranteed|always|never|undeniably|obviously|clearly|tiyak|sigurado|napatunayan|garantisado|palagi|hindi kailanman|walang duda|malinaw na)\b", re.I)

NCT_ID_PATTERN = re.compile(r"\bNCT\d{8}\b", re.I)
HEALTH_CLAIM_PATTERN = re.compile(
    r"\b(?:cures?|treats?|prevents?|reverses?|eliminates?|heals?|reduces? (?:the )?risk|"
    r"improves? survival|effective (?:against|for|in)|safe and effective|therapy|treatment|"
    r"vaccine|drug|medicine|supplement|clinical trial|patients?|disease|cancer|diabetes)\b",
    re.I,
)
FORMAL_NEUTRAL_FRAMING_PATTERN = re.compile(
    r"\b(?:according to|an? (?:new |recent |independent )?(?:clinical )?(?:study|report|analysis|survey|audit|trial|filing)|"
    r"the (?:study|report|analysis|survey|audit|trial|filing)|registered (?:clinical )?trial|"
    r"(?:researchers?|analysts?|investigators?|officials?) (?:reported|found|concluded|determined|confirmed)|"
    r"was (?:found|shown|reported|demonstrated|confirmed)|official (?:records?|data|figures?)|"
    r"court documents?|government (?:records?|data|report)|agency (?:records?|data|report)|"
    r"peer[- ]reviewed|institute|university|hospital|laboratory)\b",
    re.I,
)
UNRESOLVED_EVIDENCE_PATTERN = re.compile(
    r"\b(?:studies show|research shows|experts say|researchers say|analysts say|officials say|"
    r"sources say|reports say|a new study|a clinical study|a new report|an independent analysis)\b",
    re.I,
)
EVIDENCE_OVERCLAIM_PATTERN = re.compile(
    r"\b(?:conclusively (?:proves?|shows?|establishes?|demonstrates?)|definitively (?:proves?|shows?|establishes?)|"
    r"(?:proves?|proven|confirms?|confirmed) (?:that )?|indisputably|unquestionably|beyond (?:any |a )?doubt|"
    r"official (?:records?|data|figures?) (?:proves?|confirms?)|reveals? the truth)\b",
    re.I,
)
HEALTH_OUTCOME_HYPE_PATTERN = re.compile(
    r"\b(?:cures?|eliminates?|reverses?|heals?|guarantee[sd]?|proves?|clinically proven|"
    r"safe and effective|without side effects?|works? for (?:every|all)|every patient|100%|miracle|breakthrough)\b",
    re.I,
)
METHOD_CONTEXT_PATTERN = re.compile(
    r"\b(?:randomi[sz]ed|controlled|double[- ]blind|placebo|sample size|participants?|primary outcome|"
    r"confidence interval|protocol|phase (?:i|ii|iii|iv|[1-4])|systematic review|meta-analysis)\b",
    re.I,
)
LIMITATION_CONTEXT_PATTERN = re.compile(
    r"\b(?:preliminary|did not prove|does not prove|cannot establish|limitations?|further (?:study|studies|research|trials?)|"
    r"more evidence is needed|association,? not causation|not yet known|no statistically significant)\b",
    re.I,
)
DOI_PATTERN = re.compile(r"\b10\.\d{4,9}/[-._;()/:A-Z0-9]+", re.I)
PMID_PATTERN = re.compile(r"\bPMID\s*:?\s*\d{5,9}\b", re.I)

REPORTING_VERB_PATTERN = re.compile(
    r"\b(said|says|called|described|claimed|argued|wrote|warned|accused|stated|told|posted|declared)\b",
    re.I,
)
INTENSIFIER_PATTERN = re.compile(r"\b(very|extremely|deeply|truly|absolutely|utterly|incredibly|highly)\b", re.I)
NEGATION_PATTERN = re.compile(r"\b(not|never|hardly|barely|without)\b", re.I)
ACTION_PATTERN = re.compile(r"\b(should|must|need to|has to|urge[sd]?|call(?:s|ed)? on|demand(?:s|ed)?)\b", re.I)
WARNING_PATTERN = re.compile(r"\b(warn(?:s|ed|ing)?|danger|risk|threat|harm|crisis|unsafe|deadly)\b", re.I)
CRITICISM_PATTERN = re.compile(r"\b(criticiz(?:e|es|ed)|condemn(?:s|ed)?|blame[sd]?|fail(?:s|ed|ure)?|wrong|unfair|corrupt)\b", re.I)
PROMOTION_PATTERN = re.compile(r"\b(buy|subscribe|sign up|limited time|guaranteed return|miracle|best product|special offer)\b", re.I)
NARRATIVE_PATTERN = re.compile(r"\b(i|we|my|our)\b.{0,80}\b(was|were|went|saw|felt|experienced|remember)\b", re.I)
POSITIVE_STANCE_PATTERN = re.compile(r"\b(support(?:s|ed)?|welcome[sd]?|praise[sd]?|benefit|improve[sd]?|success|effective|valuable)\b", re.I)
NEGATIVE_STANCE_PATTERN = re.compile(r"\b(oppose[sd]?|reject(?:s|ed)?|criticiz(?:e|es|ed)|condemn(?:s|ed)?|harmful|failure|corrupt|dangerous|unfair)\b", re.I)

# Each emotion has an explainable local lexicon and a base strength. These are
# writing signals, not psychological diagnoses or factual verdicts.
EMOTION_PATTERNS: list[tuple[str, int, re.Pattern[str]]] = [
    ("Anger or condemnation", 3, re.compile(r"\b(outrageous|infuriating|furious|betrayal|traitor|corrupt|crooked|disgraceful|rage|anger)\b", re.I)),
    ("Fear or alarm", 3, re.compile(r"\b(terrifying|deadly threat|grave danger|panic|nightmare|catastrophic|catastrophe|crisis|at risk|could kill|destroy)\b", re.I)),
    ("Disgust", 3, re.compile(r"\b(disgusting|vile|revolting|sickening|repulsive)\b", re.I)),
    ("Sadness or grief", 2, re.compile(r"\b(tragic|heartbreaking|devastated|grief|mourn(?:s|ed|ing)?|sorrow)\b", re.I)),
    ("Hope or optimism", 1, re.compile(r"\b(hopeful|promising|encouraging|optimistic|progress|opportunity|brighter future)\b", re.I)),
    ("Enthusiasm or admiration", 2, re.compile(r"\b(wonderful|amazing|excellent|inspiring|remarkable|celebrate[sd]?|proud)\b", re.I)),
    ("Empathy or concern", 1, re.compile(r"\b(compassion|vulnerable|suffering|struggling|concerned|human cost)\b", re.I)),
    ("Anger or condemnation", 3, re.compile(r"\b(nakakagalit|galit na galit|matinding galit|pagkakanulo|traydor|korap|kahiya-hiya)\b", re.I)),
    ("Fear or alarm", 3, re.compile(r"\b(nakakatakot|matinding panganib|nakamamatay|krisis|delikado|mapanganib|banta)\b", re.I)),
    ("Sadness or grief", 2, re.compile(r"\b(nakakalungkot|nakakadurog ng puso|malungkot|nagdadalamhati|kawawa)\b", re.I)),
    ("Hope or optimism", 1, re.compile(r"\b(may pag-asa|nakakaengganyo|magandang kinabukasan|pag-unlad)\b", re.I)),
    ("Empathy or concern", 1, re.compile(r"\b(malasakit|nahihirapan|pagdurusa|makataong halaga)\b", re.I)),
]

TOPIC_STOPWORDS = {
    "about", "after", "again", "against", "also", "among", "because", "been", "before", "being", "between",
    "could", "does", "from", "have", "into", "itself", "more", "most", "other", "over", "said", "says",
    "some", "such", "than", "that", "their", "there", "these", "they", "this", "those", "through", "under",
    "very", "were", "what", "when", "where", "which", "while", "with", "would", "your", "article", "report",
    "according", "however", "people", "officials", "year", "years", "will", "just", "only", "like", "make",
}

CONTENT_DOMAIN_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("Health and medicine", re.compile(r"\b(health|medical|medicine|disease|symptom|treatment|vaccine|drug|cream|rash|diet|nutrition|supplement|clinical|patient|doctor)\b", re.I)),
    ("Science and environment", re.compile(r"\b(science|stud(?:y|ies)|research(?:er|ers)?|climate|temperatures?|emissions|species|energy|physics|chemistry|biology|environment|pollution)\b", re.I)),
    ("Finance and business", re.compile(r"\b(stock|market|investment|return|profit|revenue|inflation|price|economy|financial|bank|company|business|crypto|tax)\b", re.I)),
    ("Government and public affairs", re.compile(r"\b(government|president|minister|senate|congress|election|vote|policy|public office|mayor|governor|political)\b", re.I)),
    ("Law, crime, and public safety", re.compile(r"\b(court|judge|law|legal|crime|police|arrest|charged|convicted|trial|safety|regulation)\b", re.I)),
    ("Consumer products and advertising", re.compile(r"\b(product|brand|buy|sale|customer|effective|certified|organic|guaranteed|service|review|advertis|offer)\b", re.I)),
    ("Technology and cybersecurity", re.compile(r"\b(software|technology|cyber|malware|breach|security|computer|internet|algorithm|artificial intelligence|\bAI\b|app|data privacy)\b", re.I)),
    ("Education", re.compile(r"\b(school|student|teacher|university|college|education|learning|exam|curriculum)\b", re.I)),
    ("Weather and disasters", re.compile(r"\b(weather|storm|typhoon|hurricane|earthquake|flood|wildfire|disaster|rainfall|forecast)\b", re.I)),
    ("Culture and entertainment", re.compile(r"\b(actor|film|movie|music|artist|celebrity|television|sport|game|award|entertainment)\b", re.I)),
]

DOMAIN_EVIDENCE_GUIDANCE = {
    "Health and medicine": "Prefer clinical guidelines, regulator records, systematic reviews, and studies that match the population, intervention, and outcome.",
    "Science and environment": "Prefer peer-reviewed research, original datasets, measurement methods, and consensus assessments from relevant scientific bodies.",
    "Finance and business": "Prefer audited filings, regulator disclosures, official statistics, and dated market data; distinguish forecasts from completed results.",
    "Government and public affairs": "Prefer laws, official records, election-authority data, full transcripts, and independently reported primary documents.",
    "Law, crime, and public safety": "Prefer court records, statutes, regulator notices, and named agency records; preserve the distinction between allegation and conviction.",
    "Consumer products and advertising": "Prefer certification records, product labels, regulator databases, and independent comparative testing rather than seller claims.",
    "Technology and cybersecurity": "Prefer vendor advisories, CVE records, technical documentation, incident disclosures, and reproducible security research.",
    "Education": "Prefer official enrollment or assessment data, published methodology, and research matching the relevant school population.",
    "Weather and disasters": "Prefer dated meteorological, geological, and emergency-management data for the exact location and event.",
    "Culture and entertainment": "Prefer direct statements, official releases, credited records, and contemporaneous reporting from named sources.",
}

TAGALOG_MARKER_PATTERN = re.compile(
    r"\b(?:ang|ng|mga|sa|ay|at|na|para|kung|hindi|ito|iyan|siya|nila|natin|kanilang|dahil|ayon|"
    r"sabi|maaaring|dapat|walang|mayroon|bilang|mula|hanggang|tungkol)\b",
    re.I,
)
ENGLISH_MARKER_PATTERN = re.compile(
    r"\b(?:the|of|and|to|in|is|that|for|with|as|was|are|by|from|this|have|has|according|said)\b",
    re.I,
)


def detect_language(text: str) -> LanguageAnalysis:
    language_code = "und"
    language_name = "Undetermined"
    confidence = 0.0
    if LANGUAGE_DETECTOR is not None:
        try:
            detected = LANGUAGE_DETECTOR.detect_language_of(text)
            if detected is not None:
                language_name = detected.name.title()
                iso = detected.iso_code_639_1
                language_code = iso.name.lower() if iso is not None else detected.iso_code_639_3.name.lower()
                confidence = float(LANGUAGE_DETECTOR.compute_language_confidence(text, detected))
        except Exception:
            pass

    word_total = max(1, len(words(text)))
    tagalog_markers = len(TAGALOG_MARKER_PATTERN.findall(text))
    english_markers = len(ENGLISH_MARKER_PATTERN.findall(text))
    is_code_switched = tagalog_markers >= 3 and english_markers >= 3 and (tagalog_markers + english_markers) / word_total >= 0.08
    if is_code_switched:
        language_code = "tl-en"
        language_name = "Taglish (Filipino–English)"
        confidence = min(0.95, max(0.55, 0.55 + (tagalog_markers + english_markers) / word_total))

    if language_code == "en":
        return LanguageAnalysis(
            language_code=language_code,
            language_name=language_name,
            confidence=round(confidence, 3),
            coverage="Full",
            is_code_switched=False,
            capabilities=[
                "Language detection", "English sentence and entity parsing", "English rhetoric and emotion cues",
                "Claim decomposition", "Language-neutral numbers, dates, URLs, and evidence retrieval",
            ],
            limitations=["Sarcasm, idioms, and cultural context can still be missed."],
        )
    if language_code in {"tl", "tl-en"} or language_name.lower() == "tagalog":
        return LanguageAnalysis(
            language_code=language_code,
            language_name=language_name,
            confidence=round(confidence, 3),
            coverage="Targeted",
            is_code_switched=is_code_switched,
            capabilities=[
                "Language and Taglish detection", "Filipino and English certainty/uncertainty cues",
                "Filipino sharing, urgency, pity, guilt, secrecy, loaded-language, and emotion cues",
                "Language-neutral numbers, dates, URLs, claim review, and evidence retrieval",
            ],
            limitations=[
                "English dependency parsing is disabled for Filipino sentences.",
                "Taglish spelling variants, slang, sarcasm, and regional Philippine languages may be missed.",
            ],
        )
    return LanguageAnalysis(
        language_code=language_code,
        language_name=language_name,
        confidence=round(confidence, 3),
        coverage="Limited",
        is_code_switched=False,
        capabilities=["Language detection", "Numbers, dates, URLs, punctuation, document metrics, and external evidence retrieval"],
        limitations=[
            "Detailed rhetoric, emotion, claim classification, and entity parsing are currently validated mainly for English and Filipino/Taglish.",
            "Treat missing flags as unknown, not as evidence that the writing is reliable.",
        ],
    )


def detect_content_domains(text: str) -> list[str]:
    domains = [name for name, pattern in CONTENT_DOMAIN_PATTERNS if pattern.search(text)]
    return domains[:3] or ["General current affairs"]


def claim_elements(sentence: str, language_code: str = "en") -> dict[str, list[str]]:
    entities: list[str] = []
    people: list[str] = []
    organizations: list[str] = []
    locations: list[str] = []
    actions: list[str] = []
    spacy_dates: list[str] = []
    spacy_numbers: list[str] = []
    if NLP is not None and language_code == "en":
        document = NLP(sentence)
        for entity in document.ents:
            value = entity.text.strip()
            if entity.label_ == "PERSON":
                people.append(value)
            elif entity.label_ in {"ORG", "NORP"}:
                organizations.append(value)
            elif entity.label_ in {"GPE", "LOC", "FAC"}:
                locations.append(value)
            elif entity.label_ in {"DATE", "TIME"}:
                spacy_dates.append(value)
            elif entity.label_ in {"CARDINAL", "PERCENT", "MONEY", "QUANTITY", "ORDINAL"}:
                spacy_numbers.append(value)
            if entity.label_ in {"PERSON", "ORG", "NORP", "GPE", "LOC", "FAC", "EVENT", "PRODUCT", "WORK_OF_ART"}:
                entities.append(value)
        for token in document:
            if token.pos_ != "VERB" or token.is_stop:
                continue
            subjects = [child.text for child in token.children if child.dep_ in {"nsubj", "nsubjpass", "csubj"}]
            objects = [child.text for child in token.children if child.dep_ in {"dobj", "obj", "attr", "oprd"}]
            relation = " ".join([*subjects, token.lemma_, *objects]).strip()
            if relation:
                actions.append(relation)

    for match in re.finditer(r"\b[A-Z][\w'-]*(?:\s+[A-Z][\w'-]*){0,4}\b", sentence):
        value = match.group(0).strip()
        if len(value) > 2 and value.lower() not in {"the", "this", "that", "our", "when", "unlike", "here"}:
            entities.append(value)
    return {
        "named_entities": list(dict.fromkeys(entities))[:8],
        "people": list(dict.fromkeys(people))[:6],
        "organizations": list(dict.fromkeys(organizations))[:6],
        "locations": list(dict.fromkeys(locations))[:6],
        "actions": list(dict.fromkeys(actions))[:8],
        "numbers": list(dict.fromkeys([*(match.group(0) for match in NUMERIC_PATTERN.finditer(sentence)), *spacy_numbers]))[:8],
        "dates": list(dict.fromkeys([*(match.group(0) for match in DATE_PATTERN.finditer(sentence)), *spacy_dates]))[:6],
        "quoted_wording": [match.group(0) for match in re.finditer(r'(?:"[^"\n]+"|“[^”\n]+”)', sentence)][:4],
        "source_cues": list(dict.fromkeys(match.group(0) for match in ATTRIBUTION_PATTERN.finditer(sentence)))[:6],
    }


def verification_blueprint(sentence: str, claim_type: str, domains: list[str]) -> tuple[list[str], list[str], list[str]]:
    steps = ["Locate the earliest accessible version or primary source for this exact claim."]
    evidence = [DOMAIN_EVIDENCE_GUIDANCE.get(domains[0], "Prefer a primary record plus independent sources that directly address the same claim.")]
    reasoning: list[str] = []
    if NUMERIC_PATTERN.search(sentence):
        steps.append("Recalculate every number from the named dataset, including denominator, units, geography, and time period.")
        reasoning.append("Check whether percentages use the correct denominator and whether absolute counts tell a different story.")
    if COMPARISON_PATTERN.search(sentence):
        steps.append("Identify the exact comparison baseline and verify that both sides use the same method and period.")
        reasoning.append("Check for cherry-picked dates, groups, or endpoints.")
    if re.search(r"\b(caused|causes|because|led to|results in|prevents?|cures?|heals?)\b", sentence, re.I):
        evidence.append("Look for evidence designed to test causation, not only correlation or a before-and-after story.")
        reasoning.append("Test alternative causes, reverse causation, and confounding factors.")
    if re.search(r"\b(all|always|never|everyone|nobody|best|safest|most effective)\b", sentence, re.I):
        reasoning.append("Look for exceptions and confirm that the evidence supports the full scope of the wording.")
    if re.search(r"\b(our|we offer|sponsored|affiliate|partner)\b", sentence, re.I):
        steps.append("Identify the author's financial or organizational interest and seek independent confirmation.")
        reasoning.append("Do not treat a seller's repetition of its own claim as corroboration.")
    if quote_ranges(sentence):
        steps.append("Open the full recording, transcript, or post and inspect the surrounding context of the quotation.")
    if claim_type == "Prediction":
        evidence.append("Find the stated forecast model, assumptions, uncertainty range, and prior forecasting record.")
    steps.append("Compare at least two independent sources and record whether each supports, contradicts, or only mentions the topic.")
    return list(dict.fromkeys(steps)), list(dict.fromkeys(evidence)), list(dict.fromkeys(reasoning))


def normalize_text(text: str) -> str:
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.replace("\r", "").split("\n")]
    return "\n".join(line for line in lines if line)


def split_sentences(text: str) -> list[str]:
    marker = "\u241e"
    # Protect common within-sentence abbreviations before splitting. Losing
    # the named subject (e.g. "Dr. Smith" or "U.S. inflation") weakens both
    # claim selection and the resulting evidence query. Keep newlines as
    # explicit boundaries and allow an acronym followed by a capitalized
    # sentence starter to end a sentence.
    period_marker = "\u241f"
    while period_marker in text:
        period_marker += "\u241f"
    prepared = re.sub(
        r"\b(?:Mr|Mrs|Ms|Dr|Prof|Sr|Jr|Sen|Rep|Gov|Gen|St)\.(?=[ \t]+\w)",
        lambda match: match.group(0).replace(".", period_marker), text, flags=re.I,
    )
    prepared = re.sub(
        r"\b(?:[A-Za-z]\.){2,}(?=[ \t]+[a-z])|(?<![\w.])[A-Z]\.(?=[ \t]+[A-Z][a-z])",
        lambda match: match.group(0).replace(".", period_marker), prepared,
    )
    prepared = re.sub(r"([.!?]+[\"”’)]*)(?:[ \t]+|(?=\n)|$)", rf"\1{marker}", prepared)
    prepared = re.sub(r"\n+", marker, prepared)
    sentences = prepared.split(marker)
    return [sentence.replace(period_marker, ".").strip() for sentence in sentences if sentence.strip()]


NON_SUBSTANTIVE_SENTENCE = re.compile(
    r"^(?:(?:hi|hello|hey|good (?:morning|afternoon|evening))(?:[, ]+(?:everyone|everybody|folks|all))?|welcome(?: back)?|"
    r"thanks?(?: for (?:reading|watching|joining))?|thank you(?: for (?:reading|watching|joining))?|"
    r"let['’]?s (?:get started|begin|move on)|moving on|in conclusion|to sum up|"
    r"without further ado|with that (?:said|in mind)|on (?:another|a related) note|"
    r"read more|learn more|click here|next|previous|menu|home|search|"
    r"sign in|log in|(?:subscribe|sign up)(?: to| for)? (?:our|the) newsletter|subscribe|"
    r"privacy policy|cookie (?:policy|settings)|terms (?:of service|and conditions)|"
    r"all rights reserved|follow us|share this (?:page|article)|advertisement|"
    r"skip to (?:main )?content|back to top|related (?:articles|stories)|"
    r"accept (?:all )?cookies|manage (?:cookie )?preferences|"
    r"what do you think|any questions)\s*[.!?:]*$",
    re.I,
)


def is_non_substantive_sentence(sentence: str) -> bool:
    """Recognize standalone filler; preserve uncertain cases for human review.

    Full matching is deliberate: a greeting or transition followed by a factual
    assertion must survive, as must short claims and persuasive calls to action.
    """
    cleaned = re.sub(r"\s+", " ", sentence).strip()
    return bool(NON_SUBSTANTIVE_SENTENCE.fullmatch(cleaned))


def words(text: str) -> list[str]:
    return re.findall(r"\b[\w'-]+\b", text, re.UNICODE)


def count_syllables(word: str) -> int:
    value = re.sub(r"[^a-z]", "", word.lower())
    if not value:
        return 1
    groups = re.findall(r"[aeiouy]+", value)
    count = len(groups)
    if value.endswith("e") and not value.endswith(("le", "ye")) and count > 1:
        count -= 1
    return max(1, count)


def document_metrics(text: str, sentences: list[str]) -> DocumentMetrics:
    tokens = words(text)
    word_count = len(tokens)
    sentence_count = max(1, len(sentences))
    syllables = sum(count_syllables(token) for token in tokens) or 1
    average_sentence_words = word_count / sentence_count
    average_word_length = sum(len(token) for token in tokens) / max(1, word_count)
    reading_ease = 206.835 - (1.015 * average_sentence_words) - (84.6 * syllables / max(1, word_count))
    grade = 0.39 * average_sentence_words + 11.8 * syllables / max(1, word_count) - 15.59
    normalized_tokens = [token.lower() for token in tokens]

    return DocumentMetrics(
        word_count=word_count,
        sentence_count=len(sentences),
        paragraph_count=max(1, len([p for p in text.split("\n") if p.strip()])),
        average_sentence_words=round(average_sentence_words, 1),
        average_word_length=round(average_word_length, 1),
        lexical_diversity=round(len(set(normalized_tokens)) / max(1, word_count), 2),
        reading_ease=round(max(-20, min(120, reading_ease)), 1),
        estimated_grade_level=round(max(0, grade), 1),
        exclamation_count=text.count("!"),
        question_count=text.count("?"),
        all_caps_word_count=sum(1 for token in tokens if len(token) >= 3 and token.isupper()),
        numeric_expression_count=len(NUMERIC_PATTERN.findall(text)),
        attribution_count=len(ATTRIBUTION_PATTERN.findall(text)),
        url_count=len(URL_PATTERN.findall(text)),
    )


def classify_sentence(sentence: str) -> str:
    if sentence.strip().endswith("?") and re.match(
        r"^\s*(?:who|what|when|where|why|how|which|is|are|do|does|did|can|could|would|should|"
        r"sino|ano|kailan|saan|bakit|paano|alin|maaari|dapat)\b",
        sentence,
        re.I,
    ):
        return "General statement"
    if OPINION_PATTERN.search(sentence) or re.search(r"\b(?:sa tingin ko|naniniwala ako|para sa akin|pinakamahusay|pinakamasama|dapat|hindi patas)\b", sentence, re.I):
        return "Opinion"
    # A report about a measurable study result remains an externally checkable
    # factual claim even when it uses verbs such as "shows" or "proves".
    if re.search(r"\b(?:study|trial|research|laboratory|researchers?)\b", sentence, re.I) and (
        NUMERIC_PATTERN.search(sentence) or HEALTH_CLAIM_PATTERN.search(sentence) or COMPARISON_PATTERN.search(sentence)
    ):
        return "Factual claim"
    if INTERPRETATION_PATTERN.search(sentence) or re.search(r"\b(?:ipinapakita nito|pinatutunayan nito|nagmumungkahi ito|ibig sabihin nito|ibinubunyag nito)\b", sentence, re.I):
        return "Interpretation"
    if (PREDICTION_PATTERN.search(sentence) or re.search(r"\b(?:maaaring|posibleng|inaasahang|malamang|sa hinaharap|sa susunod na taon)\b", sentence, re.I)) and not re.search(r"\b(was|were|reported|announced|iniulat|ipinahayag)\b", sentence, re.I):
        return "Prediction"
    if NUMERIC_PATTERN.search(sentence) or DATE_PATTERN.search(sentence) or ATTRIBUTION_PATTERN.search(sentence):
        return "Factual claim"
    if re.search(r"\b(is|are|was|were|has|have|reported|announced|found|measured|recorded|ay|mayroon|iniulat|ipinahayag|natagpuan|sinukat|naitala)\b", sentence, re.I):
        return "Factual claim"
    if HEALTH_CLAIM_PATTERN.search(sentence):
        return "Factual claim"
    return "General statement"


def checkworthiness(sentence: str, claim_type: str) -> int:
    score = 0
    if claim_type == "Factual claim":
        score += 35
    elif claim_type in {"Prediction", "Interpretation"}:
        score += 18
    if NUMERIC_PATTERN.search(sentence):
        score += 25
    if DATE_PATTERN.search(sentence):
        score += 10
    if ATTRIBUTION_PATTERN.search(sentence):
        score += 10
    if COMPARISON_PATTERN.search(sentence):
        score += 10
    if re.search(r"\b(health|government|election|money|tax|crime|death|safety|law|policy)\b", sentence, re.I):
        score += 10
    if HEALTH_CLAIM_PATTERN.search(sentence):
        score += 15
    return min(100, score)


def matched_spans(sentence: str, pattern: re.Pattern[str]) -> list[TextSpan]:
    return [TextSpan(text=m.group(0), start=m.start(), end=m.end()) for m in pattern.finditer(sentence)]


def quote_ranges(sentence: str) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    for pattern in (r'"[^"\n]+"', r"“[^”\n]+”", r"‘[^’\n]+’"):
        ranges.extend((match.start(), match.end()) for match in re.finditer(pattern, sentence))
    return sorted(ranges)


def position_in_ranges(position: int, ranges: list[tuple[int, int]]) -> bool:
    return any(start <= position < end for start, end in ranges)


def span_is_negated(sentence: str, span: TextSpan) -> bool:
    prefix = sentence[max(0, span.start - 38):span.start]
    return bool(re.search(r"\b(?:not|never|no evidence (?:that|of)|didn'?t|doesn'?t|cannot|can'?t|failed to)\b", prefix, re.I))


def flag_is_author_voice(sentence: str, flag: AnalysisFlag) -> bool:
    ranges = quote_ranges(sentence)
    return not flag.spans or any(not position_in_ranges(span.start, ranges) for span in flag.spans)


def text_outside_quotes(text: str) -> str:
    characters = list(text)
    for start, end in quote_ranges(text):
        characters[start:end] = " " * (end - start)
    return "".join(characters)


def infer_signal_voice(sentence: str, start: int, ranges: list[tuple[int, int]]) -> Literal["Author or narrator", "Quoted speaker", "Attributed source"]:
    if position_in_ranges(start, ranges):
        return "Quoted speaker"
    preceding_clause = sentence[max(0, start - 140):start]
    if REPORTING_VERB_PATTERN.search(preceding_clause):
        return "Attributed source"
    return "Author or narrator"


def infer_emotion_target(sentence: str, start: int, end: int) -> str | None:
    escaped_term = re.escape(sentence[start:end])
    copula = re.search(
        rf"([A-Za-z][\w'-]*(?:\s+[A-Za-z][\w'-]*){{0,5}})\s+(?:is|are|was|were|seems?|looks?)\s+(?:\w+\s+)?{escaped_term}",
        sentence[max(0, start - 100):min(len(sentence), end + 30)],
        re.I,
    )
    if copula:
        candidate = copula.group(1).strip(" \"'“”‘’")
        candidate = re.sub(r"^(?:and|but|that|because|while)\s+", "", candidate, flags=re.I)
        if len(candidate) >= 3:
            return candidate[-80:]

    following = re.match(r"\s+([A-Za-z][\w'-]*)", sentence[end:end + 40])
    if following:
        candidate = following.group(1).strip()
        if candidate.lower() not in TOPIC_STOPWORDS and candidate.lower() not in {"and", "but", "or", "to", "of", "in", "on", "at", "for"}:
            return candidate[:80]

    relation = re.search(
        r"\b(?:at|against|toward|towards|for)\s+([A-Za-z][\w'-]*(?:\s+[A-Za-z][\w'-]*){0,5})",
        sentence[end:end + 100],
        re.I,
    )
    if relation:
        return relation.group(1).strip()[:80]
    return None


def sentence_emotional_analysis(sentence: str) -> SentenceEmotionAnalysis:
    ranges = quote_ranges(sentence)
    signals: list[EmotionalSignal] = []
    weighted_emotions: Counter[str] = Counter()

    for emotion, base_strength, pattern in EMOTION_PATTERNS:
        for match in pattern.finditer(sentence):
            nearby_prefix = sentence[max(0, match.start() - 24):match.start()]
            if NEGATION_PATTERN.search(nearby_prefix):
                continue
            strength = base_strength
            if INTENSIFIER_PATTERN.search(nearby_prefix):
                strength += 1
            if match.group(0).isupper() and len(match.group(0)) >= 3:
                strength += 1
            if "!" in sentence[max(0, match.start() - 30):min(len(sentence), match.end() + 30)]:
                strength += 1
            label: Literal["low", "moderate", "high"] = "high" if strength >= 4 else "moderate" if strength >= 2 else "low"
            voice = infer_signal_voice(sentence, match.start(), ranges)
            target = infer_emotion_target(sentence, match.start(), match.end())
            signals.append(EmotionalSignal(
                emotion=emotion,
                matched_text=match.group(0),
                span=TextSpan(text=match.group(0), start=match.start(), end=match.end()),
                intensity=label,
                voice=voice,
                target=target,
                explanation=(
                    f"The {label}-intensity wording is presented in the {voice.lower()} voice"
                    + (f" and appears directed at {target}." if target else ".")
                ),
            ))
            weighted_emotions[emotion] += strength

    if not signals:
        return SentenceEmotionAnalysis(
            detected=False,
            dominant_emotion=None,
            intensity_score=0,
            voice="None",
            target=None,
            signals=[],
            explanation="No term from the configured contextual emotion lexicon was detected in this sentence.",
        )

    voices = {signal.voice for signal in signals}
    overall_voice: Literal["Author or narrator", "Quoted speaker", "Attributed source", "Mixed", "None"] = (
        next(iter(voices)) if len(voices) == 1 else "Mixed"
    )
    dominant = weighted_emotions.most_common(1)[0][0]
    raw_score = sum(weighted_emotions.values()) * 14 + min(15, sentence.count("!") * 5)
    intensity_score = min(100, raw_score)
    targets = [signal.target for signal in signals if signal.target]
    return SentenceEmotionAnalysis(
        detected=True,
        dominant_emotion=dominant,
        intensity_score=intensity_score,
        voice=overall_voice,
        target=Counter(targets).most_common(1)[0][0] if targets else None,
        signals=signals,
        explanation=(
            f"Detected {len(signals)} contextual emotion signal{'s' if len(signals) != 1 else ''}; "
            f"the strongest pattern is {dominant.lower()}. Voice classification is {overall_voice.lower()}, "
            "which helps separate the author's wording from quoted or attributed language."
        ),
    )


def emotional_flags(emotion: SentenceEmotionAnalysis) -> list[AnalysisFlag]:
    grouped: dict[tuple[str, str], list[EmotionalSignal]] = {}
    for signal in emotion.signals:
        if signal.intensity == "low":
            continue
        grouped.setdefault((signal.emotion, signal.voice), []).append(signal)

    flags: list[AnalysisFlag] = []
    for (emotion_name, voice), signals in grouped.items():
        highest = "high" if any(signal.intensity == "high" for signal in signals) else "medium"
        severity: Literal["low", "medium", "high"] = "low" if voice == "Quoted speaker" else highest
        target = next((signal.target for signal in signals if signal.target), None)
        code_name = re.sub(r"[^a-z]+", "_", emotion_name.lower()).strip("_")
        flags.append(AnalysisFlag(
            code=f"contextual_emotion_{code_name}",
            category="Emotion",
            label=f"{emotion_name} framing",
            severity=severity,
            explanation=(
                f"Detected {emotion_name.lower()} language in the {voice.lower()} voice"
                + (f", apparently directed at {target}. " if target else ". ")
                + ("Because this wording is quoted, it is not treated as the author's direct wording. " if voice == "Quoted speaker" else "")
                + "Emotional framing can affect interpretation, but it does not establish whether the underlying claim is true or false."
            ),
            review_question="Who is expressing this emotion, what is it directed at, and what evidence remains if the wording is made neutral?",
            spans=[signal.span for signal in signals],
        ))
    return flags


def find_flags(sentence: str, emotion: SentenceEmotionAnalysis | None = None) -> list[AnalysisFlag]:
    flags: list[AnalysisFlag] = []
    emotion = emotion or sentence_emotional_analysis(sentence)
    emotion_ranges = [(signal.span.start, signal.span.end) for signal in emotion.signals]
    for code, category, label, severity, explanation, question, pattern in RULES:
        spans = matched_spans(sentence, pattern)
        if code == "quote_without_attribution" and REPORTING_VERB_PATTERN.search(sentence):
            spans = []
        if code in {"loaded_language", "fear_appeal"}:
            spans = [
                span for span in spans
                if not any(start < span.end and span.start < end for start, end in emotion_ranges)
            ]
        if code in {
            "certainty_claim", "promotional_claim", "viral_health_hashtag", "hyperbolic_health_marketing",
            "supply_panic", "pseudoscientific_hype",
        }:
            spans = [span for span in spans if not span_is_negated(sentence, span)]
        if code == "hyperbolic_health_marketing" and not (
            HEALTH_CLAIM_PATTERN.search(sentence)
            or re.search(r"\b(?:doctor|medical|clinical|patient|health|formula|remedy|supplement)\b", sentence, re.I)
            or re.search(r"#(?:cure|heal|cancer|diabetes|miracle)", sentence, re.I)
        ):
            spans = []
        if code == "supply_panic" and (
            REPORTING_VERB_PATTERN.search(sentence) or ATTRIBUTION_PATTERN.search(sentence)
        ) and not re.search(r"\b(?:buy|stock up|order|hurry|act now|share|before .* empty|last chance)\b", sentence, re.I):
            # A sourced report about a shortage is not automatically panic
            # marketing. Keep the signal for calls to buy/share/stockpile.
            spans = []
        if spans:
            flags.append(AnalysisFlag(
                code=code,
                category=category,
                label=label,
                severity=severity,
                explanation=explanation,
                review_question=question,
                spans=spans,
            ))

    flags.extend(emotional_flags(emotion))

    # Formal presentation is not treated as a positive evidence signal. Across
    # every topic, flag it only when it surrounds a checkable claim with an
    # evidence overclaim, vague authority, unresolved citation, or unsupported
    # detail. Health claims retain additional clinical-specific checks.
    formal_match = FORMAL_NEUTRAL_FRAMING_PATTERN.search(sentence)
    health_match = HEALTH_CLAIM_PATTERN.search(sentence)
    claim_type = classify_sentence(sentence)
    checkable_claim = claim_type in {"Factual claim", "Interpretation", "Prediction"} or bool(
        EVIDENCE_OVERCLAIM_PATTERN.search(sentence)
    )
    has_resolvable_reference = bool(
        URL_PATTERN.search(sentence) or NCT_ID_PATTERN.search(sentence) or DOI_PATTERN.search(sentence) or PMID_PATTERN.search(sentence)
    )
    hype = bool(HEALTH_OUTCOME_HYPE_PATTERN.search(sentence))
    overclaim_match = EVIDENCE_OVERCLAIM_PATTERN.search(sentence)
    overclaim = bool(overclaim_match and not span_is_negated(
        sentence,
        TextSpan(text=overclaim_match.group(0), start=overclaim_match.start(), end=overclaim_match.end()),
    ))
    adequate_context = bool(
        has_resolvable_reference
        and (METHOD_CONTEXT_PATTERN.search(sentence) or LIMITATION_CONTEXT_PATTERN.search(sentence) or HEDGE_PATTERN.search(sentence))
        and not hype and not overclaim
    )
    unresolved = (bool(health_match) and hype) or overclaim or bool(UNRESOLVED_EVIDENCE_PATTERN.search(sentence)) or any(
        flag.code in {
            "vague_attribution", "anonymous_authority", "certainty_claim", "promotional_claim",
            "malformed_trial_identifier", "citation_marker_only", "unsupported_numeric", "unsupported_superlative",
        }
        for flag in flags
    )
    formal_is_quoted = bool(formal_match and position_in_ranges(formal_match.start(), quote_ranges(sentence)))
    if formal_match and checkable_claim and unresolved and not adequate_context and not formal_is_quoted:
        flags.append(AnalysisFlag(
            code="mimicked_journalistic_neutrality",
            category="Stance and tone",
            label="Formal neutrality may overstate the evidence",
            severity="high" if (not has_resolvable_reference or hype or overclaim) else "medium",
            explanation=(
                "The sentence uses report-like or institutional wording around a checkable claim, but its evidence is not "
                "specific enough for the strength of the wording. A restrained tone and journalistic format do not establish truth."
            ),
            review_question="Is there an accessible primary source whose date, scope, method, and findings support this exact claim?",
            spans=[TextSpan(text=formal_match.group(0), start=formal_match.start(), end=formal_match.end())],
        ))

    numeric_spans = matched_spans(sentence, NUMERIC_PATTERN)
    if numeric_spans and not (ATTRIBUTION_PATTERN.search(sentence) or URL_PATTERN.search(sentence)):
        flags.append(AnalysisFlag(
            code="unsupported_numeric",
            category="Evidence quality",
            label="Number without a visible source",
            severity="high",
            explanation="A measurable figure appears without a named source, citation, or direct link in the sentence.",
            review_question="Where did this number come from, and what population, period, and method does it cover?",
            spans=numeric_spans,
        ))

    if COMPARISON_PATTERN.search(sentence) and not (DATE_PATTERN.search(sentence) or re.search(r"\bthan\b|\bfrom\b.{0,30}\bto\b", sentence, re.I)):
        spans = matched_spans(sentence, COMPARISON_PATTERN)
        flags.append(AnalysisFlag(
            code="missing_comparison_baseline",
            category="Missing context",
            label="Comparison lacks a clear baseline",
            severity="medium",
            explanation="The sentence describes a change or comparison without clearly stating the starting point, comparison group, or time period.",
            review_question="Compared with what exact baseline, location, group, and period?",
            spans=spans,
        ))

    if sentence.count("!") >= 2:
        positions = [TextSpan(text="!", start=m.start(), end=m.end()) for m in re.finditer(r"!", sentence)]
        flags.append(AnalysisFlag(
            code="excessive_exclamation",
            category="Writing style",
            label="Repeated exclamation marks",
            severity="low",
            explanation="Repeated exclamation marks increase emotional intensity but do not add evidence.",
            review_question="Does the sentence remain convincing when the punctuation is neutralized?",
            spans=positions,
        ))

    caps = list(re.finditer(r"\b[A-Z]{3,}\b", sentence))
    if caps:
        flags.append(AnalysisFlag(
            code="all_caps",
            category="Writing style",
            label="All-capital emphasis",
            severity="low",
            explanation="Capitalized emphasis can increase urgency or emotional force without strengthening the underlying evidence.",
            review_question="What evidence supports the emphasized wording?",
            spans=[TextSpan(text=m.group(0), start=m.start(), end=m.end()) for m in caps],
        ))

    return flags


def context_questions(sentence: str, claim_type: str) -> list[str]:
    questions: list[str] = []
    if NUMERIC_PATTERN.search(sentence):
        if not DATE_PATTERN.search(sentence):
            questions.append("What time period does the number cover?")
        if not re.search(r"\b(per|among|of|out of|population|sample|respondents|households|people|cases)\b", sentence, re.I):
            questions.append("What population, sample, or denominator does the number describe?")
        if not ATTRIBUTION_PATTERN.search(sentence) and not URL_PATTERN.search(sentence):
            questions.append("What is the original source and collection method for this number?")
    if COMPARISON_PATTERN.search(sentence):
        questions.append("What is the exact comparison baseline?")
    if claim_type == "Prediction":
        questions.append("What assumptions and forecast method support this prediction?")
    if claim_type == "Interpretation":
        questions.append("What alternative interpretations could fit the same facts?")
    if re.search(r"\b(people|citizens|students|workers|experts|scientists|voters)\b", sentence, re.I) and not re.search(r"\b(some|many|survey|sample|percent|%)\b", sentence, re.I):
        questions.append("Which specific people or group does this generalization cover?")
    return list(dict.fromkeys(questions))


def positive_signals(sentence: str) -> list[str]:
    signals: list[str] = []
    if ATTRIBUTION_PATTERN.search(sentence):
        signals.append("Contains an explicit attribution phrase")
    if URL_PATTERN.search(sentence):
        signals.append("Contains a direct web reference")
    if DATE_PATTERN.search(sentence):
        signals.append("States a date or time reference")
    if HEDGE_PATTERN.search(sentence):
        signals.append("Uses uncertainty language rather than absolute certainty")
    if re.search(r"\b(sample size|methodology|margin of error|confidence interval|data set|dataset)\b", sentence, re.I):
        signals.append("Mentions methodological context")
    return signals


def topic_keywords(text: str, limit: int = 8) -> list[str]:
    tokens = [token.lower() for token in words(text)]
    candidates = [
        token for token in tokens
        if len(token) >= 4 and token not in TOPIC_STOPWORDS and not token.isdigit()
    ]
    return [token for token, _ in Counter(candidates).most_common(limit)]


def infer_article_understanding(
    text: str,
    sentence_texts: list[str],
    sentence_emotions: list[SentenceEmotionAnalysis],
) -> ArticleUnderstanding:
    if not sentence_texts:
        return ArticleUnderstanding(
            likely_purpose="No substantive content identified",
            purpose_confidence="Low",
            main_message="No substantive sentence to summarize.",
            supporting_points=[],
            author_stance="Neutral or unclear",
            stance_target=None,
            topic_keywords=[],
            content_domains=[],
            explanation="The submission contained only recognized standalone boilerplate; no factual or rhetorical analysis was performed.",
        )
    keywords = topic_keywords(text)
    ranked_sentences: list[tuple[float, int, str]] = []
    for index, sentence in enumerate(sentence_texts):
        token_count = len(words(sentence))
        score = max(0, 10 - index * 1.5)
        score += sum(3 for keyword in keywords[:6] if re.search(rf"\b{re.escape(keyword)}\b", sentence, re.I))
        if 8 <= token_count <= 45:
            score += 5
        if classify_sentence(sentence) in {"Factual claim", "Interpretation"}:
            score += 4
        if re.search(r"\b(argues?|shows?|finds?|announces?|focuses? on|centers? on|main issue|key point)\b", sentence, re.I):
            score += 5
        if sentence.endswith("?") or re.search(r"\b(cookie|privacy policy|sign up|advertisement)\b", sentence, re.I):
            score -= 8
        if sentence.lstrip().startswith(('"', '“')):
            score -= 3
        quoted_characters = sum(end - start for start, end in quote_ranges(sentence))
        if quoted_characters > len(sentence) * 0.35:
            score -= 8
        ranked_sentences.append((score, index, sentence))

    ranked_sentences.sort(key=lambda item: (-item[0], item[1]))
    main_message = ranked_sentences[0][2] if ranked_sentences else text[:240]
    supporting_points = [item[2] for item in ranked_sentences[1:4]]

    author_text = text_outside_quotes(text)
    purpose_scores: Counter[str] = Counter({"To inform or explain": 2})
    purpose_scores["To inform or explain"] += len(NUMERIC_PATTERN.findall(author_text))
    purpose_scores["To inform or explain"] += len(ATTRIBUTION_PATTERN.findall(author_text)) * 2
    purpose_scores["To persuade or advocate"] += len(ACTION_PATTERN.findall(author_text)) * 3
    purpose_scores["To warn about a risk"] += len(WARNING_PATTERN.findall(author_text)) * 3
    purpose_scores["To criticize or challenge"] += len(CRITICISM_PATTERN.findall(author_text)) * 3
    purpose_scores["To promote a product or action"] += len(PROMOTION_PATTERN.findall(author_text)) * 4
    purpose_scores["To narrate an experience"] += len(NARRATIVE_PATTERN.findall(author_text)) * 4

    for emotion in sentence_emotions:
        for signal in emotion.signals:
            if signal.voice != "Author or narrator":
                continue
            if signal.emotion in {"Anger or condemnation", "Disgust"}:
                purpose_scores["To criticize or challenge"] += 2
            elif signal.emotion == "Fear or alarm":
                purpose_scores["To warn about a risk"] += 2
            elif signal.emotion in {"Hope or optimism", "Enthusiasm or admiration"} and ACTION_PATTERN.search(text):
                purpose_scores["To persuade or advocate"] += 1

    ordered_purposes = purpose_scores.most_common()
    likely_purpose, top_score = ordered_purposes[0]
    second_score = ordered_purposes[1][1] if len(ordered_purposes) > 1 else 0
    margin = top_score - second_score
    confidence: Literal["Low", "Moderate", "High"] = "High" if margin >= 5 else "Moderate" if margin >= 2 else "Low"

    positive_count = len(POSITIVE_STANCE_PATTERN.findall(author_text))
    negative_count = len(NEGATIVE_STANCE_PATTERN.findall(author_text))
    if positive_count >= negative_count + 2:
        stance = "Generally supportive"
    elif negative_count >= positive_count + 2:
        stance = "Generally critical"
    elif positive_count and negative_count:
        stance = "Mixed or qualified"
    else:
        stance = "Neutral or unclear"

    stance_target = ", ".join(keywords[:3]) if keywords else None
    return ArticleUnderstanding(
        likely_purpose=likely_purpose,
        purpose_confidence=confidence,
        main_message=main_message,
        supporting_points=supporting_points,
        author_stance=stance,
        stance_target=stance_target,
        topic_keywords=keywords,
        content_domains=detect_content_domains(text),
        explanation=(
            "This is an explainable estimate based on sentence prominence, repeated topic terms, action language, "
            "attribution, stance cues, and whether emotional wording belongs to the author or to a quoted source. "
            "It describes the text's presentation and should be reviewed by a person."
        ),
    )


def priority_from_flags(flags: list[AnalysisFlag], check_score: int) -> Literal["Low", "Moderate", "High"]:
    weights = {"low": 1, "medium": 2, "high": 4}
    total = sum(weights[flag.severity] for flag in flags)
    if total >= 6 or (total >= 4 and check_score >= 60):
        return "High"
    if total >= 2 or (flags and check_score >= 35):
        return "Moderate"
    return "Low"


def analyze_sentence(
    sentence: str,
    index: int,
    emotion: SentenceEmotionAnalysis | None = None,
    language_code: str = "en",
) -> SentenceAnalysis:
    claim_type = classify_sentence(sentence)
    worth = checkworthiness(sentence, claim_type)
    emotion = emotion or sentence_emotional_analysis(sentence)
    flags = find_flags(sentence, emotion)
    domains = detect_content_domains(sentence)
    verification_steps, evidence_needed, reasoning_checks = verification_blueprint(sentence, claim_type, domains)
    return SentenceAnalysis(
        index=index,
        text=sentence,
        claim_type=claim_type,
        checkworthiness=worth,
        review_priority=priority_from_flags(flags, worth),
        flags=flags,
        missing_context=context_questions(sentence, claim_type),
        positive_signals=positive_signals(sentence),
        emotional_analysis=emotion,
        claim_elements=claim_elements(sentence, language_code),
        verification_steps=verification_steps,
        evidence_needed=evidence_needed,
        reasoning_checks=reasoning_checks,
    )


def communication_analysis(
    text: str,
    sentences: list[SentenceAnalysis],
    understanding: ArticleUnderstanding,
) -> CommunicationAnalysis:
    certainty = list(dict.fromkeys(m.group(0) for m in CERTAINTY_PATTERN.finditer(text)))
    uncertainty = list(dict.fromkeys(m.group(0) for m in HEDGE_PATTERN.finditer(text)))
    categories = Counter(flag.category for sentence in sentences for flag in sentence.flags)
    emotion_weights: Counter[str] = Counter()
    author_emotional_signals = 0
    quoted_emotional_signals = 0
    author_intensity_scores: list[int] = []
    for sentence in sentences:
        author_signals = [signal for signal in sentence.emotional_analysis.signals if signal.voice == "Author or narrator"]
        quote_signals = [signal for signal in sentence.emotional_analysis.signals if signal.voice in {"Quoted speaker", "Attributed source"}]
        author_emotional_signals += len(author_signals)
        quoted_emotional_signals += len(quote_signals)
        if author_signals:
            author_intensity_scores.append(sentence.emotional_analysis.intensity_score)
        for signal in author_signals:
            emotion_weights[signal.emotion] += {"low": 1, "moderate": 2, "high": 3}[signal.intensity]

    dominant_emotion = emotion_weights.most_common(1)[0][0] if emotion_weights else None
    emotional_intensity = round(sum(author_intensity_scores) / len(author_intensity_scores)) if author_intensity_scores else 0
    tone_by_emotion = {
        "Anger or condemnation": "Critical",
        "Fear or alarm": "Concerned or alarming",
        "Disgust": "Strongly disapproving",
        "Sadness or grief": "Somber",
        "Hope or optimism": "Hopeful",
        "Enthusiasm or admiration": "Enthusiastic",
        "Empathy or concern": "Compassionate",
    }
    tones: list[str] = []
    if dominant_emotion:
        tones.append(tone_by_emotion[dominant_emotion])
    if emotional_intensity >= 45 or categories["Persuasion"] >= 2:
        tones.append("Emotionally forceful")
    author_only_text = text_outside_quotes(text)
    if re.search(r"\b(breaking|urgent|act now|right now|immediately|before it is too late|limited time|hurry)\b", author_only_text, re.I):
        tones.append("Urgent")
    if author_only_text.count("!") >= 2:
        tones.append("Emphatic")
    if not tones:
        tones.append("Neutral or informational")

    if categories["Persuasion"] + categories["Framing"] + categories["Argumentation"] >= 2:
        style = "Persuasive or argumentative"
    elif sum(1 for sentence in sentences if sentence.claim_type == "Opinion") >= max(1, len(sentences) // 3):
        style = "Opinion-oriented"
    else:
        style = "Informational or expository"

    indicators = [f"{category}: {count} signal{'s' if count != 1 else ''}" for category, count in categories.most_common()]
    if not indicators:
        indicators.append("No configured rhetoric concern was detected")

    sensational_flags = [
        flag for sentence in sentences for flag in sentence.flags
        if flag.category == "Sensationalism" and flag_is_author_voice(sentence.text, flag)
    ]
    sensational_codes = {flag.code for flag in sensational_flags}
    sensational_score = min(100, sum(28 if flag.severity == "high" else 16 for flag in sensational_flags))
    sensational_score = min(100, sensational_score + min(12, author_only_text.count("!") * 3))
    if sensational_codes & {"viral_health_hashtag", "hyperbolic_health_marketing"}:
        sensational_score = max(65, sensational_score)
    elif "supply_panic" in sensational_codes:
        sensational_score = max(50, sensational_score)
    elif "pseudoscientific_hype" in sensational_codes:
        sensational_score = max(30, sensational_score)
    if "supply_panic" in sensational_codes and len(sensational_codes) > 1:
        sensational_score = max(65, sensational_score)
    sensational_level: Literal["Low", "Moderate", "High"] = (
        "High" if sensational_score >= 60 else "Moderate" if sensational_score >= 25 else "Low"
    )

    return CommunicationAnalysis(
        main_message=understanding.main_message,
        writing_style=style,
        tones=tones,
        indicators=indicators,
        certainty_language=certainty,
        uncertainty_language=uncertainty,
        dominant_emotion=dominant_emotion,
        emotional_intensity=emotional_intensity,
        author_emotional_signals=author_emotional_signals,
        quoted_emotional_signals=quoted_emotional_signals,
        sensationalism_score=sensational_score,
        sensationalism_level=sensational_level,
        sensationalism_signals=list(dict.fromkeys(flag.label for flag in sensational_flags)),
    )


def stance_tone_audit(text: str, sentences: list[SentenceAnalysis]) -> StanceToneAudit:
    audited_sentences = [
        sentence for sentence in sentences
        if sentence.claim_type in {"Factual claim", "Interpretation", "Prediction"}
        or any(flag.code == "mimicked_journalistic_neutrality" for flag in sentence.flags)
    ]
    health_sentences = [sentence for sentence in sentences if HEALTH_CLAIM_PATTERN.search(sentence.text)]
    mimicked = [
        sentence for sentence in audited_sentences
        if any(flag.code == "mimicked_journalistic_neutrality" for flag in sentence.flags)
    ]
    formally_framed = [sentence for sentence in audited_sentences if FORMAL_NEUTRAL_FRAMING_PATTERN.search(sentence.text)]
    unresolved = [
        sentence for sentence in formally_framed
        if any(flag.code in {
            "vague_attribution", "anonymous_authority", "certainty_claim", "promotional_claim",
            "malformed_trial_identifier", "citation_marker_only", "unsupported_numeric", "unsupported_superlative",
            "mimicked_journalistic_neutrality",
        } for flag in sentence.flags)
    ]
    domains = detect_content_domains(text)
    valid_registry_ids = list(dict.fromkeys(match.group(0).upper() for match in NCT_ID_PATTERN.finditer(text)))
    score = min(100, len(mimicked) * 50 + max(0, len(unresolved) - len(mimicked)) * 15)
    if audited_sentences and not mimicked and not unresolved:
        score = min(score, 15)
    level: Literal["Low", "Moderate", "High"] = "High" if score >= 60 else "Moderate" if score >= 25 else "Low"
    signals: list[str] = []
    if audited_sentences:
        signals.append(f"{len(audited_sentences)} check-worthy claim{'s were' if len(audited_sentences) != 1 else ' was'} audited across: {', '.join(domains)}")
    if formally_framed:
        signals.append(f"{len(formally_framed)} claim{'s use' if len(formally_framed) != 1 else ' uses'} formal or report-like framing")
    if mimicked:
        signals.append(f"{len(mimicked)} formally framed claim{'s need' if len(mimicked) != 1 else ' needs'} stronger evidence for the wording used")
    if unresolved:
        signals.append(f"{len(unresolved)} formally framed claim{'s contain' if len(unresolved) != 1 else ' contains'} unresolved sourcing or certainty signals")
    if health_sentences:
        signals.append(f"{len(health_sentences)} health claim{'s received' if len(health_sentences) != 1 else ' received'} additional clinical-language checks")
    if valid_registry_ids:
        signals.append("ClinicalTrials.gov identifier candidates: " + ", ".join(valid_registry_ids[:5]))
    if not signals:
        signals.append("No check-worthy claim was available for the neutrality audit")

    if mimicked:
        presentation = "Formal or neutral presentation with unresolved claims"
        explanation = (
            "The all-topic auditor found claims whose restrained, institutional, or report-like presentation could be mistaken "
            "for factual objectivity. This is a verification warning, not a finding that the claims are false."
        )
    elif audited_sentences:
        presentation = "No strong journalistic-neutrality concern detected"
        explanation = (
            f"The audit reviewed {len(audited_sentences)} check-worthy claim(s) across {', '.join(domains)}, but did not find a strong "
            "combination of formal framing and unresolved evidence. This does not verify that the claims are true."
        )
    else:
        presentation = "No check-worthy claim available for neutrality review"
        explanation = "The submitted content did not contain a sentence classified as a factual claim, interpretation, or prediction."

    return StanceToneAudit(
        claims_audited=len(audited_sentences),
        formally_framed_claims=len(formally_framed),
        domains_audited=domains,
        health_claims_detected=len(health_sentences),
        neutrality_risk_score=score,
        risk_level=level,
        mimicked_neutrality_detected=bool(mimicked),
        presentation=presentation,
        signals=signals,
        explanation=explanation,
        review_questions=[
            "Does the primary source support the exact subject, date, location, quantity, and scope stated?",
            "Does the wording separate what the source observed from what the author inferred?",
            "Are uncertainty, limitations, and credible conflicting evidence represented proportionately?",
        ] + ([
            "Does the cited source address the same intervention, population, comparator, and outcome?",
            "Is a named trial identifier present and consistent with the official registry record?",
            "Does the wording distinguish preliminary findings, association, and demonstrated clinical benefit?",
        ] if health_sentences else []),
    )


def scan_summary(sentences: list[SentenceAnalysis], skipped_count: int = 0) -> ScanSummary:
    categories = Counter(flag.category for sentence in sentences for flag in sentence.flags)
    high = sum(sentence.review_priority == "High" for sentence in sentences)
    moderate = sum(sentence.review_priority == "Moderate" for sentence in sentences)
    flagged = sum(bool(sentence.flags) for sentence in sentences)
    total_flags = sum(len(sentence.flags) for sentence in sentences)
    if high:
        overall = "High"
    elif moderate:
        overall = "Moderate"
    else:
        overall = "Low"
    return ScanSummary(
        sentences_scanned=len(sentences),
        sentences_skipped=skipped_count,
        sentences_with_flags=flagged,
        high_priority_sentences=high,
        moderate_priority_sentences=moderate,
        total_flags=total_flags,
        categories=dict(categories),
        overall_review_priority=overall,
        explanation=(
            "No substantive sentences were available to assess. A low priority here must not be read as evidence of accuracy."
            if not sentences else
            "Review priority reflects detected sourcing, context, reasoning, and writing signals. "
            "It is not a truth score and does not determine whether the content is false."
        ),
    )


def assess_content(
    content_type: Literal["generic", "article", "social"],
    summary: ScanSummary,
    sentences: list[SentenceAnalysis],
) -> ContentAssessment:
    format_names = {
        "social": "Social media post",
        "article": "Article or long-form text",
        "generic": "General text",
    }
    relevant_categories = {
        "Persuasion", "Emotion", "Framing", "Argumentation", "Source transparency",
        "Evidence quality", "Sensationalism", "Stance and tone",
    }
    tactics = list(dict.fromkeys(
        flag.label
        for sentence in sentences
        for flag in sentence.flags
        if flag.category in relevant_categories
    ))
    high_severity_tactics = sum(
        flag.severity == "high"
        for sentence in sentences
        for flag in sentence.flags
        if flag.category in relevant_categories
    )

    if summary.overall_review_priority == "High" or high_severity_tactics >= 2:
        level: Literal["Low", "Moderate", "High"] = "High"
    elif summary.overall_review_priority == "Moderate" or tactics:
        level = "Moderate"
    else:
        level = "Low"

    if not sentences:
        return ContentAssessment(
            content_format=format_names[content_type],
            warning_level="Low",
            warning_title="No substantive content to assess",
            warning_message="Only recognized standalone boilerplate was found. No claim or writing signal was evaluated.",
            factual_status="Not factually verified",
            detected_tactics=[],
            recommended_action="Provide the article text, post content, or a specific claim to analyze.",
        )

    if content_type == "social":
        titles = {
            "High": "High-risk social post — verify before sharing",
            "Moderate": "Social post needs verification",
            "Low": "No strong configured manipulation signal detected",
        }
        if level == "High":
            message = (
                "This post contains multiple high-priority sourcing, evidence, or persuasive-language signals. "
                "Treat its factual claims as unverified and do not rely on or share them until original evidence is checked."
            )
        elif level == "Moderate":
            message = (
                "This post uses wording that deserves closer review. Its factual claims have not been established as true or false."
            )
        else:
            message = (
                "The configured scanner did not find a strong manipulation pattern, but this does not establish that the post is accurate."
            )
        recommended = "Open the original sources, verify names, dates, images, and numbers, and check whether reliable independent sources agree before sharing."
    else:
        titles = {
            "High": "High review priority — verify the claims",
            "Moderate": "Verification recommended",
            "Low": "No strong configured concern detected",
        }
        message = (
            "The warning level summarizes transparent sourcing, evidence, reasoning, and persuasion signals. "
            "It is not a factual verdict."
        )
        recommended = "Check each selected factual claim against relevant original and independent sources."

    return ContentAssessment(
        content_format=format_names[content_type],
        warning_level=level,
        warning_title=titles[level],
        warning_message=message,
        factual_status="Not factually verified",
        detected_tactics=tactics,
        recommended_action=recommended,
    )


def clean_evidence_text(value: str | None, limit: int = 500) -> str:
    cleaned = re.sub(r"<[^>]+>", " ", unescape(value or ""))
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:limit].rsplit(" ", 1)[0] if len(cleaned) > limit else cleaned


EVIDENCE_QUERY_STOPWORDS = TOPIC_STOPWORDS | {
    "analysts", "case", "claim", "dismissed", "political", "presidential", "saying", "suggesting", "trial",
    "highlights", "update", "latest", "today", "yesterday", "she", "he", "they", "them", "their", "this",
    # Broad promotional wording is weak evidence-search material. Keeping these
    # terms made unrelated products and topics look relevant through word overlap.
    "alternative", "carefully", "certified", "effective", "formulated", "gentle", "ingredients", "natural",
    "organic", "offering", "solution", "soothing",
    # Frequent Filipino/Taglish function words and demonstratives must not
    # contribute to evidence relevance merely because another page uses them.
    "ako", "amin", "ang", "ating", "ay", "dahil", "dito", "doon", "gamit", "hindi", "isang", "ito",
    "iyon", "iyan", "kami", "kanila", "kasi", "kung", "lahat", "may", "mayroon", "mga", "mula", "natin",
    "nila", "ngayon", "para", "pero", "sabi", "siya", "umano", "yung",
}

CONTEXT_REFERENCE_PATTERN = re.compile(
    r"\b(?:this|that|these|those|it|its|he|she|they|their|ito|iyon|iyan|nito|niyon|kaniya|siya|nila|yung)\b",
    re.I,
)

EVIDENCE_SUBJECT_NON_NAME_WORDS = {
    "alternative", "article", "baby", "benefits", "chemicals", "cream", "day", "harsh", "healing",
    "highlights", "ingredients", "nappy", "natural", "news", "organics", "properties", "rash", "remedy",
    "report", "review", "skin", "update",
}

# Certain claims need a domain match, not merely two shared generic words. These
# aliases cover the same medical/product topic while allowing regional wording.
EVIDENCE_DOMAIN_ALIASES: tuple[tuple[re.Pattern[str], tuple[str, ...]], ...] = (
    (
        re.compile(r"\b(?:nappy|diaper)\s+rash\b|\brash\s+cream\b|\bsudocrem\b", re.I),
        ("nappy rash", "diaper rash", "rash cream", "diaper dermatitis", "napkin dermatitis", "sudocrem"),
    ),
)


def evidence_subject(context: str) -> str | None:
    role_prefix = re.compile(r"^(?:Vice President|President|Former President|Senator|Secretary|Justice|Dr|Mr|Ms)\s+", re.I)
    ignored_phrases = {"Supreme Court", "House Representatives", "Senate Trial", "Philippine Law"}
    # The title and opening paragraphs are the most reliable place to resolve a
    # subject. Looking deep into the article mistakes capitalized section
    # headings (for example, "Healing Properties") for people's names.
    for match in re.finditer(r"\b[A-Z][a-z]+(?:[-'][A-Z]?[a-z]+)?(?:\s+[A-Z][a-z]+(?:[-'][A-Z]?[a-z]+)?){1,3}\b", context[:900]):
        phrase = role_prefix.sub("", match.group(0)).strip()
        phrase_tokens = {token.lower() for token in words(phrase)}
        if (
            phrase not in ignored_phrases
            and len(phrase.split()) >= 2
            and not (phrase_tokens & EVIDENCE_SUBJECT_NON_NAME_WORDS)
        ):
            return phrase
    return None


def evidence_domain_aliases(claim: str) -> tuple[str, ...]:
    for pattern, aliases in EVIDENCE_DOMAIN_ALIASES:
        if pattern.search(claim):
            return aliases
    return ()


def evidence_context_keywords(context: str) -> list[str]:
    # The supplied context starts with the article title. Title and opening
    # terms resolve phrases such as "this drone" without using generic words
    # from the entire article as fake relevance signals.
    title = context.splitlines()[0] if context.splitlines() else context[:300]
    candidates = [
        token.lower() for token in words(title)
        if len(token) >= 4 and token.lower() not in EVIDENCE_QUERY_STOPWORDS and not token.isdigit()
    ]
    return list(dict.fromkeys(candidates))[:6]


def build_evidence_query(claim: str, context: str) -> tuple[str, str | None]:
    subject = evidence_subject(context)
    keywords = [
        token.lower() for token in words(claim)
        if len(token) >= 4 and token.lower() not in EVIDENCE_QUERY_STOPWORDS and not token.isdigit()
    ]
    distinct_keywords = list(dict.fromkeys(keywords))[:7]
    parts = [subject] if subject else []
    parts.extend(distinct_keywords)
    if CONTEXT_REFERENCE_PATTERN.search(claim) or len(distinct_keywords) < 2:
        parts.extend(keyword for keyword in evidence_context_keywords(context) if keyword not in distinct_keywords)
    query = " ".join(part for part in parts if part).strip()
    return (query or claim[:500]), subject


def evidence_item_relevant(item: EvidenceItem, claim: str, subject: str | None, context: str = "") -> bool:
    if item.source_type == "Clinical trial registry":
        nct_ids = {match.group(0).upper() for match in NCT_ID_PATTERN.finditer(claim)}
        item_ids = {match.group(0).upper() for match in NCT_ID_PATTERN.finditer(item.title + " " + item.url)}
        if nct_ids:
            return bool(nct_ids & item_ids)
        return any(
            organization_matches(institution, f"{item.title} {item.snippet} {item.publisher or ''}")
            for institution in extract_claimed_institutions(claim)
        )
    searchable = f"{item.title} {item.snippet} {item.publisher or ''}".lower()
    item_tokens = {token.lower() for token in words(searchable) if len(token) >= 4}
    title_tokens = {token.lower() for token in words(item.title) if len(token) >= 4}
    claim_tokens = {
        token.lower() for token in words(claim)
        if len(token) >= 4 and token.lower() not in EVIDENCE_QUERY_STOPWORDS
    }
    overlap = len(claim_tokens & item_tokens)
    needs_context = bool(CONTEXT_REFERENCE_PATTERN.search(claim)) or len(claim_tokens) < 2
    context_tokens = set(evidence_context_keywords(context)) if needs_context else set()
    context_overlap = len(context_tokens & item_tokens)
    # Carry a recognized article domain into short or pronoun-heavy claims. A
    # sentence such as "your baby's skin is delicate" must not retrieve results
    # about an unrelated kind of healing simply because it shares "skin".
    domain_aliases = evidence_domain_aliases(f"{claim} {context}")
    if domain_aliases and not any(alias in searchable for alias in domain_aliases):
        return False
    if subject:
        subject_tokens = {token.lower() for token in words(subject) if len(token) >= 4}
        specific_claim_tokens = claim_tokens - subject_tokens
        specific_overlap = len(specific_claim_tokens & item_tokens)
        subject_match = bool(subject_tokens) and subject_tokens.issubset(item_tokens)
        if not subject_match:
            # For pronoun/object claims, a source about the specific object can
            # still be useful even when it does not mention the article's
            # organization, but it must match both the claim and title context.
            return bool(context_tokens) and specific_overlap >= 1 and context_overlap >= 2
        subject_in_title = bool(subject_tokens) and subject_tokens.issubset(title_tokens)
        # A mention of an organization somewhere in a page is not enough. The
        # title must be about the resolved subject, or the result must also
        # match a specific claim/context term.
        return subject_in_title or specific_overlap >= 1 or context_overlap >= 2
    title_overlap = len(claim_tokens & title_tokens)
    if domain_aliases:
        return overlap >= 2
    if context_tokens:
        return (overlap >= 1 and (title_overlap >= 1 or context_overlap >= 1)) or context_overlap >= 2
    return overlap >= 2 and (title_overlap >= 1 or item.source_type == "Fact-check review")


def evidence_relevance_score(item: EvidenceItem, claim: str, subject: str | None, context: str = "") -> int:
    bundle = get_model_bundle()
    model_prediction = bundle.evidence_relevance(
        claim, item.title, item.snippet, item.provider, item.source_type, item.directness,
    )
    model_threshold = float((bundle.evidence_model or {}).get("decision_threshold", 0.5))
    rules_relevant = evidence_item_relevant(item, claim, subject, context)
    if item.source_type == "Clinical trial registry" and rules_relevant:
        return 100
    if not rules_relevant and (model_prediction is None or model_prediction.relevance < max(0.8, model_threshold)):
        return 0
    searchable = f"{item.title} {item.snippet} {item.publisher or ''}".lower()
    title_tokens = {token.lower() for token in words(item.title) if len(token) >= 4}
    claim_tokens = {
        token.lower() for token in words(claim)
        if len(token) >= 4 and token.lower() not in EVIDENCE_QUERY_STOPWORDS
    }
    all_tokens = {token.lower() for token in words(searchable) if len(token) >= 4}
    overlap = len(claim_tokens & all_tokens)
    title_overlap = len(claim_tokens & title_tokens)
    context_tokens = set(evidence_context_keywords(context)) if CONTEXT_REFERENCE_PATTERN.search(claim) or len(claim_tokens) < 2 else set()
    context_overlap = len(context_tokens & all_tokens)
    score = 35 + min(30, overlap * 7) + min(15, title_overlap * 5) + min(14, context_overlap * 4)
    if subject and subject.lower() in searchable:
        score += 10
    if item.source_type == "Fact-check review":
        score += 10
    score = min(100, score)
    if model_prediction is not None:
        # The rule layer remains an auditable guardrail. A validation-gated
        # relevance model calibrates the ranking and can rescue only very
        # high-confidence matches rejected by the lexical rules.
        score = round((0.4 * score) + (0.6 * model_prediction.relevance * 100))
    return min(100, score)


def rating_relationship(rating: str | None) -> Literal["supports", "contradicts", "context"]:
    normalized = (rating or "").strip().lower()
    if any(term in normalized for term in ("false", "incorrect", "misleading", "fake", "pants on fire", "no evidence")):
        return "contradicts"
    if normalized in {"true", "correct", "accurate", "mostly true"}:
        return "supports"
    return "context"


def crossref_date(item: dict) -> str | None:
    for key in ("published-print", "published-online", "published", "issued"):
        date_parts = item.get(key, {}).get("date-parts", [])
        if date_parts and date_parts[0]:
            return "-".join(str(part).zfill(2) for part in date_parts[0])
    return None


async def search_wikipedia(client: httpx.AsyncClient, claim: str, language_code: str = "en") -> list[EvidenceItem]:
    wiki_code = "tl" if language_code == "tl-en" else language_code
    if not re.fullmatch(r"[a-z]{2,3}", wiki_code):
        wiki_code = "en"
    wikipedia_origin = f"https://{wiki_code}.wikipedia.org"
    response = await client.get(f"{wikipedia_origin}/w/api.php", params={
        "action": "query", "list": "search", "srsearch": claim[:400], "srlimit": 3, "format": "json", "utf8": 1,
    })
    response.raise_for_status()
    items: list[EvidenceItem] = []
    for result in response.json().get("query", {}).get("search", []):
        title = clean_evidence_text(str(result.get("title", "")), 180)
        if not title:
            continue
        items.append(EvidenceItem(
            provider="Wikipedia",
            source_type="Encyclopedic context",
            title=title,
            url=f"{wikipedia_origin}/wiki/" + quote(title.replace(" ", "_"), safe="()_-"),
            publisher="Wikipedia contributors",
            published_at=str(result.get("timestamp", ""))[:10] or None,
            snippet=clean_evidence_text(str(result.get("snippet", ""))) or "Wikipedia page matching prominent terms in the claim.",
            relationship="context",
            caveat="This is background context, not independent proof of the submitted claim. Open the page and inspect its cited sources.",
            source_quality=55,
            directness="Background context",
        ))

    if items:
        titles = "|".join(item.title for item in items)
        metadata_response = await client.get(f"{wikipedia_origin}/w/api.php", params={
            "action": "query", "prop": "categories|pageprops|revisions", "titles": titles,
            "cllimit": 12, "rvprop": "timestamp", "rvlimit": 1, "redirects": 1,
            "format": "json", "formatversion": 2,
        })
        metadata_response.raise_for_status()
        metadata_by_title = {
            str(page.get("title") or "").lower(): page
            for page in metadata_response.json().get("query", {}).get("pages", [])
        }
        talk_response = await client.get(f"{wikipedia_origin}/w/api.php", params={
            "action": "query", "prop": "revisions", "titles": "|".join(f"Talk:{item.title}" for item in items),
            "rvprop": "timestamp", "rvlimit": 1, "redirects": 1, "format": "json", "formatversion": 2,
        })
        talk_response.raise_for_status()
        talk_by_title = {
            str(page.get("title") or "").removeprefix("Talk:").lower(): page
            for page in talk_response.json().get("query", {}).get("pages", [])
        }
        for item in items:
            metadata = metadata_by_title.get(item.title.lower(), {})
            wikidata_id = str((metadata.get("pageprops") or {}).get("wikibase_item") or "")
            if wikidata_id:
                item.provenance_notes.append(f"Linked Wikidata entity: {wikidata_id}.")
            categories = [
                str(category.get("title") or "").removeprefix("Category:")
                for category in metadata.get("categories", [])
                if "articles" not in str(category.get("title") or "").lower()
            ][:6]
            if categories:
                item.provenance_notes.append("Wikipedia categories: " + "; ".join(categories) + ".")
            revisions = metadata.get("revisions") or []
            if revisions:
                item.provenance_notes.append(f"Wikipedia page last revised {str(revisions[0].get('timestamp') or '')[:10]}.")
            talk = talk_by_title.get(item.title.lower(), {})
            talk_revisions = talk.get("revisions") or []
            if talk and not talk.get("missing") and talk_revisions:
                item.provenance_notes.append(
                    f"A discussion page exists and was last revised {str(talk_revisions[0].get('timestamp') or '')[:10]}; activity does not imply consensus."
                )
    return items


WIKIDATA_FACT_PROPERTIES = {
    "P31": "Instance of",
    "P17": "Country",
    "P19": "Place of birth",
    "P39": "Position held",
    "P108": "Employer",
    "P463": "Member of",
    "P569": "Date of birth",
    "P570": "Date of death",
    "P571": "Inception",
    "P576": "Dissolved or abolished",
}


async def wikidata_entity_notes(client: httpx.AsyncClient, entity_ids: list[str]) -> dict[str, list[str]]:
    if not entity_ids:
        return {}
    response = await client.get("https://www.wikidata.org/w/api.php", params={
        "action": "wbgetentities", "ids": "|".join(entity_ids), "props": "claims|labels|descriptions",
        "languages": "en", "format": "json",
    })
    response.raise_for_status()
    entities = response.json().get("entities", {})
    referenced_ids: set[str] = set()
    raw_values: dict[str, list[tuple[str, str, str | None]]] = {}
    for entity_id, entity in entities.items():
        values: list[tuple[str, str, str | None]] = []
        for property_id, label in WIKIDATA_FACT_PROPERTIES.items():
            for statement in (entity.get("claims") or {}).get(property_id, [])[:3]:
                datavalue = ((statement.get("mainsnak") or {}).get("datavalue") or {}).get("value")
                rendered = ""
                if isinstance(datavalue, dict) and datavalue.get("entity-type"):
                    rendered = str(datavalue.get("id") or "")
                    if rendered:
                        referenced_ids.add(rendered)
                elif isinstance(datavalue, dict) and datavalue.get("time"):
                    rendered = str(datavalue.get("time") or "").lstrip("+")[:10]
                elif isinstance(datavalue, (str, int, float)):
                    rendered = str(datavalue)
                if not rendered:
                    continue
                qualifier_parts: list[str] = []
                for qualifier_id, qualifier_label in (("P580", "from"), ("P582", "until")):
                    for qualifier in (statement.get("qualifiers") or {}).get(qualifier_id, [])[:1]:
                        qualifier_value = (qualifier.get("datavalue") or {}).get("value")
                        if isinstance(qualifier_value, dict) and qualifier_value.get("time"):
                            qualifier_parts.append(f"{qualifier_label} {str(qualifier_value['time']).lstrip('+')[:10]}")
                values.append((label, rendered, ", ".join(qualifier_parts) or None))
        raw_values[entity_id] = values

    referenced_labels: dict[str, str] = {}
    if referenced_ids:
        labels_response = await client.get("https://www.wikidata.org/w/api.php", params={
            "action": "wbgetentities", "ids": "|".join(sorted(referenced_ids)), "props": "labels",
            "languages": "en", "format": "json",
        })
        labels_response.raise_for_status()
        for entity_id, entity in labels_response.json().get("entities", {}).items():
            referenced_labels[entity_id] = str((entity.get("labels") or {}).get("en", {}).get("value") or entity_id)

    notes: dict[str, list[str]] = {}
    for entity_id, values in raw_values.items():
        rendered_notes = []
        for label, value, qualifiers in values[:10]:
            resolved = referenced_labels.get(value, value)
            rendered_notes.append(f"{label}: {resolved}{f' ({qualifiers})' if qualifiers else ''}.")
        notes[entity_id] = rendered_notes
    return notes


async def search_wikidata(client: httpx.AsyncClient, claim: str) -> list[EvidenceItem]:
    response = await client.get("https://www.wikidata.org/w/api.php", params={
        "action": "wbsearchentities", "search": claim[:250], "language": "en", "uselang": "en",
        "type": "item", "limit": 3, "format": "json",
    })
    response.raise_for_status()
    results = response.json().get("search", [])
    entity_ids = [str(result.get("id") or "") for result in results if result.get("id")]
    notes_by_entity = await wikidata_entity_notes(client, entity_ids)
    items: list[EvidenceItem] = []
    for result in results:
        entity_id = str(result.get("id") or "")
        label = clean_evidence_text(str(result.get("label") or ""), 180)
        description = clean_evidence_text(str(result.get("description") or ""), 350)
        if not entity_id or not label:
            continue
        items.append(EvidenceItem(
            provider="Wikidata",
            source_type="Structured data",
            title=f"{label} ({entity_id})",
            url=f"https://www.wikidata.org/wiki/{quote(entity_id, safe='')}",
            publisher="Wikidata contributors",
            snippet=description or "Structured Wikidata entity matching terms in the claim.",
            relationship="context",
            caveat="Wikidata statements are collaboratively maintained context. Inspect references, qualifiers, rank, and revision history before using a statement as evidence.",
            source_quality=62,
            directness="Background context",
            provenance_notes=notes_by_entity.get(entity_id, []),
        ))
    return items


async def search_crossref(client: httpx.AsyncClient, claim: str) -> list[EvidenceItem]:
    params: dict[str, str | int] = {"query.bibliographic": claim[:500], "rows": 3}
    mailto = os.getenv("CROSSREF_MAILTO", "").strip()
    if mailto:
        params["mailto"] = mailto
    response = await client.get("https://api.crossref.org/works", params=params)
    response.raise_for_status()
    items: list[EvidenceItem] = []
    for result in response.json().get("message", {}).get("items", []):
        titles = result.get("title") or []
        title = clean_evidence_text(str(titles[0] if titles else ""), 250)
        url = str(result.get("URL") or "")
        if not title or not url.startswith("https://"):
            continue
        abstract = clean_evidence_text(str(result.get("abstract") or ""))
        items.append(EvidenceItem(
            provider="Crossref",
            source_type="Scholarly work",
            title=title,
            url=url,
            publisher=clean_evidence_text(str(result.get("publisher") or ""), 180) or None,
            published_at=crossref_date(result),
            snippet=abstract or "Scholarly metadata matched terms from the claim; read the paper before treating it as evidence.",
            relationship="context",
            caveat="Search relevance does not mean this work supports or contradicts the claim. Check the study design, population, findings, and publication status.",
            source_quality=76,
            directness="Research lead",
        ))
    return items


async def search_europe_pmc(client: httpx.AsyncClient, claim: str) -> list[EvidenceItem]:
    response = await client.get("https://www.ebi.ac.uk/europepmc/webservices/rest/search", params={
        "query": claim[:500], "format": "json", "resultType": "core", "pageSize": 3,
    })
    response.raise_for_status()
    items: list[EvidenceItem] = []
    for result in response.json().get("resultList", {}).get("result", []):
        title = clean_evidence_text(str(result.get("title") or ""), 250)
        source_id = str(result.get("id") or result.get("pmid") or result.get("pmcid") or "")
        source = str(result.get("source") or "MED")
        doi = str(result.get("doi") or "").strip()
        url = f"https://doi.org/{quote(doi, safe='/()')}" if doi else (
            f"https://europepmc.org/article/{quote(source, safe='')}/{quote(source_id, safe='')}" if source_id else ""
        )
        if not title or not url:
            continue
        abstract = clean_evidence_text(str(result.get("abstractText") or ""))
        items.append(EvidenceItem(
            provider="Europe PMC",
            source_type="Scholarly work",
            title=title,
            url=url,
            publisher=clean_evidence_text(str(result.get("journalTitle") or ""), 180) or "Europe PMC indexed publication",
            published_at=str(result.get("firstPublicationDate") or result.get("pubYear") or "")[:10] or None,
            snippet=abstract or "Biomedical publication metadata matched the claim; open the record to inspect the abstract, methods, and full text availability.",
            relationship="context",
            caveat="A biomedical search match is a research lead, not proof. Check study type, sample, outcome, limitations, retractions, and whether it addresses the exact product or population.",
            source_quality=82,
            directness="Research lead",
        ))
    return items


async def search_openalex(client: httpx.AsyncClient, claim: str, api_key: str) -> list[EvidenceItem]:
    response = await client.get("https://api.openalex.org/works", params={
        "search": claim[:500], "per-page": 3, "api_key": api_key,
    })
    response.raise_for_status()
    items: list[EvidenceItem] = []
    for result in response.json().get("results", []):
        title = clean_evidence_text(str(result.get("display_name") or ""), 250)
        primary_location = result.get("primary_location") or {}
        source = primary_location.get("source") or {}
        url = str(primary_location.get("landing_page_url") or result.get("doi") or result.get("id") or "")
        if not title or not url.startswith("https://"):
            continue
        topic = clean_evidence_text(str((result.get("primary_topic") or {}).get("display_name") or ""), 160)
        cited_by = int(result.get("cited_by_count") or 0)
        # Use indexed abstract content for relevance, instead of matching only a
        # paper's title or its citation count. Bound sparse positions defensively.
        positions: dict[int, str] = {}
        for token, offsets in (result.get("abstract_inverted_index") or {}).items():
            if isinstance(offsets, list):
                for offset in offsets:
                    if isinstance(offset, int) and 0 <= offset < 5000:
                        positions[offset] = str(token)
        abstract = clean_evidence_text(" ".join(positions[position] for position in sorted(positions)), 1800)
        snippet = abstract or f"Indexed scholarly work{f' on {topic}' if topic else ''}; cited by {cited_by} works in OpenAlex. Open the source to inspect methods and findings."
        retracted = result.get("is_retracted") is True
        oa_url = str((result.get("open_access") or {}).get("oa_url") or "")
        items.append(EvidenceItem(
            provider="OpenAlex",
            source_type="Scholarly work",
            title=title,
            url=url,
            publisher=clean_evidence_text(str(source.get("display_name") or ""), 180) or "OpenAlex indexed source",
            published_at=str(result.get("publication_date") or result.get("publication_year") or "")[:10] or None,
            snippet=snippet,
            relationship="context",
            caveat="OpenAlex supplies discovery metadata, not a conclusion about this claim. Inspect the work, publication status, methods, and conflicts of interest.",
            source_quality=20 if retracted else 78,
            directness="Research lead",
            open_access_url=oa_url if oa_url.startswith("https://") else None,
            integrity_status="Retracted according to OpenAlex" if retracted else None,
            provenance_notes=[f"OpenAlex publication type: {result.get('type') or 'unspecified'}. Citation count: {cited_by}; citations do not establish accuracy."],
        ))
    return items


async def search_google_fact_checks(client: httpx.AsyncClient, claim: str, api_key: str) -> list[EvidenceItem]:
    response = await client.get("https://factchecktools.googleapis.com/v1alpha1/claims:search", params={
        "query": claim[:500], "pageSize": 10, "key": api_key,
    })
    response.raise_for_status()
    items: list[EvidenceItem] = []
    for matched_claim in response.json().get("claims", []):
        reviewed_text = clean_evidence_text(str(matched_claim.get("text") or ""), 350)
        claimant = clean_evidence_text(str(matched_claim.get("claimant") or ""), 120)
        for review in matched_claim.get("claimReview", []):
            review_url = str(review.get("url") or "")
            if not review_url.startswith("https://"):
                continue
            rating = clean_evidence_text(str(review.get("textualRating") or ""), 120) or None
            publisher = clean_evidence_text(str(review.get("publisher", {}).get("name") or ""), 180) or "Fact-check publisher"
            review_title = clean_evidence_text(str(review.get("title") or ""), 250) or reviewed_text or "Published fact-check review"
            snippet_parts = [f"Reviewed claim: {reviewed_text}" if reviewed_text else ""]
            if claimant:
                snippet_parts.append(f"Claim attributed to: {claimant}.")
            if rating:
                snippet_parts.append(f"Publisher's rating: {rating}.")
            items.append(EvidenceItem(
                provider="Google Fact Check Tools",
                source_type="Fact-check review",
                title=review_title,
                url=review_url,
                publisher=publisher,
                published_at=str(review.get("reviewDate") or matched_claim.get("claimDate") or "")[:10] or None,
                snippet=" ".join(part for part in snippet_parts if part),
                external_rating=rating,
                relationship=rating_relationship(rating),
                caveat="This relationship reflects the named publisher's rating of a matched claim. Confirm that the reviewed claim actually matches the submitted wording.",
                source_quality=88,
                directness="Direct fact-check",
            ))
    return items


TRIAL_ASSERTION_PATTERN = re.compile(
    r"\b(?:clinical (?:trial|study)|registered trial|trial (?:number|identifier|id)|phase (?:i|ii|iii|iv|[1-4]) trial|ClinicalTrials\.gov)\b",
    re.I,
)
EXPLICIT_CLINICALTRIALS_REGISTRATION_PATTERN = re.compile(
    r"\b(?:registered (?:on|in|with) ClinicalTrials\.gov|ClinicalTrials\.gov (?:lists|shows|record|registration)|"
    r"ClinicalTrials\.gov identifier|NCT\d{8})\b",
    re.I,
)
TRIAL_OUTCOME_ASSERTION_PATTERN = re.compile(
    r"\b(?:proves?|show(?:s|ed)? that|demonstrates?|cures?|heals?|reverses?|eliminates?|"
    r"safe and effective|effective (?:for|against|in)|without side effects?|improves? survival)\b",
    re.I,
)
INSTITUTION_PATTERN = re.compile(
    r"\b[A-Z][A-Za-z&'\-.]*(?:(?:\s+(?:of|for|the|and|&))?\s+[A-Z][A-Za-z&'\-.]*){0,7}\s+"
    r"(?:Institute|University|Hospital|Medical Center|Research Center|Research Centre|Laboratory|Laboratories|Clinic|Foundation)\b"
)

CLAIM_CONDITION_ALIASES: dict[str, tuple[str, ...]] = {
    "cancer": ("cancer", "carcinoma", "tumor", "tumour", "neoplasm"),
    "diabetes": ("diabetes", "diabetic"),
    "covid-19": ("covid", "covid-19", "sars-cov-2"),
    "hypertension": ("hypertension", "high blood pressure"),
    "depression": ("depression", "depressive disorder"),
    "alzheimer disease": ("alzheimer", "dementia"),
    "asthma": ("asthma",),
    "obesity": ("obesity", "obese"),
    "influenza": ("influenza", "flu"),
    "hiv": ("hiv", "aids"),
}


def extract_claimed_institutions(text: str) -> list[str]:
    candidates = [clean_evidence_text(match.group(0), 180) for match in INSTITUTION_PATTERN.finditer(text)]
    if NLP is not None:
        for entity in NLP(text).ents:
            if entity.label_ != "ORG" or len(entity.text.strip()) < 3:
                continue
            nearby_prefix = text[max(0, entity.start_char - 28):entity.start_char]
            if re.search(r"\b(?:by|from|at|sponsor(?:ed)? by|run by|led by)\s*$", nearby_prefix, re.I) or re.search(
                r"\b(?:institute|university|hospital|center|centre|laborator(?:y|ies)|clinic|foundation)\b",
                entity.text,
                re.I,
            ):
                candidates.append(clean_evidence_text(entity.text, 180))
    return list(dict.fromkeys(candidate for candidate in candidates if candidate))[:6]


def clinical_trial_organizations(study: dict) -> list[str]:
    protocol = study.get("protocolSection") or {}
    identification = protocol.get("identificationModule") or {}
    sponsors = protocol.get("sponsorCollaboratorsModule") or {}
    contacts = protocol.get("contactsLocationsModule") or {}
    names = [
        str((identification.get("organization") or {}).get("fullName") or ""),
        str((sponsors.get("leadSponsor") or {}).get("name") or ""),
    ]
    names.extend(str(item.get("name") or "") for item in sponsors.get("collaborators") or [])
    names.extend(str(item.get("facility") or "") for item in contacts.get("locations") or [])
    return list(dict.fromkeys(clean_evidence_text(name, 180) for name in names if clean_evidence_text(name, 180)))


def organization_matches(claimed: str, registered: str) -> bool:
    ignored = {"the", "of", "and", "for", "institute", "university", "hospital", "center", "centre", "research", "medical"}
    claimed_tokens = {token.lower() for token in words(claimed) if len(token) >= 3 and token.lower() not in ignored}
    registered_tokens = {token.lower() for token in words(registered) if len(token) >= 3 and token.lower() not in ignored}
    claimed_normalized = re.sub(r"[^a-z0-9]+", "", claimed.lower())
    registered_normalized = re.sub(r"[^a-z0-9]+", "", registered.lower())
    registered_acronym = "".join(
        token[0] for token in words(registered)
        if token.lower() not in {"the", "of", "and", "for"} and token
    ).lower()
    claimed_acronym = "".join(
        token[0] for token in words(claimed)
        if token.lower() not in {"the", "of", "and", "for"} and token
    ).lower()
    if claimed_normalized in {registered_acronym, registered_normalized} or registered_normalized in {claimed_acronym, claimed_normalized}:
        return True
    if not claimed_tokens or not registered_tokens:
        return claimed.lower() in registered.lower() or registered.lower() in claimed.lower()
    return len(claimed_tokens & registered_tokens) / len(claimed_tokens) >= 0.6


def extract_claim_conditions(text: str) -> list[str]:
    lowered = text.lower()
    return [
        canonical for canonical, aliases in CLAIM_CONDITION_ALIASES.items()
        if any(re.search(rf"\b{re.escape(alias)}\b", lowered) for alias in aliases)
    ]


def condition_matches_registry(condition: str, registered_conditions: list[str]) -> bool:
    searchable = " ".join(registered_conditions).lower()
    return any(alias in searchable for alias in CLAIM_CONDITION_ALIASES.get(condition, (condition,)))


def extract_claimed_interventions(text: str) -> list[str]:
    candidates: list[str] = []
    pattern = re.compile(
        r"\b(?:evaluates?|evaluated|tests?|tested|stud(?:y|ies|ied)|investigates?|investigated|trial of|treatment with)\s+"
        r"([A-Za-z][A-Za-z0-9-]*(?:\s+[A-Za-z][A-Za-z0-9-]*){0,3}?)(?=\s+(?:in|for|against|among|versus|vs)\b|[.,;]|$)",
        re.I,
    )
    candidates.extend(clean_evidence_text(match.group(1), 100) for match in pattern.finditer(text))
    candidates.extend(match.group(0) for match in re.finditer(r"\b[A-Za-z][a-z]+(?:mab|nib|vir|pril|statin)\b", text))
    generic = {"this treatment", "the treatment", "a treatment", "treatment", "medicine", "drug", "therapy", "supplement"}
    return list(dict.fromkeys(candidate for candidate in candidates if candidate.lower() not in generic))[:5]


def intervention_matches_registry(claimed: str, registered_interventions: list[str], title: str = "") -> bool:
    searchable = f"{' '.join(registered_interventions)} {title}".lower()
    claimed_tokens = {token.lower() for token in words(claimed) if len(token) >= 4 and token.lower() not in {"with", "this", "that"}}
    source_tokens = {token.lower() for token in words(searchable) if len(token) >= 4}
    return bool(claimed_tokens) and len(claimed_tokens & source_tokens) / len(claimed_tokens) >= 0.6


def clinical_trial_item(study: dict, claim: str, requested_id: str | None = None) -> EvidenceItem | None:
    protocol = study.get("protocolSection") or {}
    identification = protocol.get("identificationModule") or {}
    status = protocol.get("statusModule") or {}
    sponsors = protocol.get("sponsorCollaboratorsModule") or {}
    conditions = protocol.get("conditionsModule") or {}
    interventions_module = protocol.get("armsInterventionsModule") or {}
    nct_id = str(identification.get("nctId") or requested_id or "").upper()
    if not NCT_ID_PATTERN.fullmatch(nct_id):
        return None
    title = clean_evidence_text(str(identification.get("briefTitle") or identification.get("officialTitle") or nct_id), 250)
    sponsor = clean_evidence_text(str((sponsors.get("leadSponsor") or {}).get("name") or ""), 180)
    overall_status = clean_evidence_text(str(status.get("overallStatus") or "Unknown"), 80)
    condition_names = [clean_evidence_text(str(value), 100) for value in conditions.get("conditions") or []]
    intervention_names = [
        clean_evidence_text(str(intervention.get("name") or ""), 120)
        for intervention in interventions_module.get("interventions") or []
        if clean_evidence_text(str(intervention.get("name") or ""), 120)
    ]
    has_results = bool(study.get("hasResults") or study.get("resultsSection"))
    organizations = clinical_trial_organizations(study)
    claimed_institutions = extract_claimed_institutions(claim)
    unmatched_institutions = [
        institution for institution in claimed_institutions
        if not any(organization_matches(institution, registered) for registered in organizations)
    ]
    claimed_conditions = extract_claim_conditions(claim)
    unmatched_conditions = [
        condition for condition in claimed_conditions
        if condition_names and not condition_matches_registry(condition, condition_names)
    ]
    claimed_interventions = extract_claimed_interventions(claim)
    unmatched_interventions = [
        intervention for intervention in claimed_interventions
        if intervention_names and not intervention_matches_registry(intervention, intervention_names, title)
    ]
    mismatches = bool(unmatched_institutions or unmatched_conditions or unmatched_interventions)
    outcome_assertion = bool(TRIAL_OUTCOME_ASSERTION_PATTERN.search(claim))
    if mismatches:
        relationship: Literal["supports", "contradicts", "context"] = "contradicts"
        rating = "Registry metadata conflicts with the submitted claim"
        directness: Literal["Direct fact-check", "Research lead", "Background context"] = "Direct fact-check"
    elif outcome_assertion:
        relationship = "context"
        rating = "Registered record found; " + ("results posted" if has_results else "no results posted")
        directness = "Research lead"
    else:
        relationship = "supports"
        rating = f"Registered record: {overall_status.replace('_', ' ').title()}"
        directness = "Direct fact-check"
    snippet = (
        f"ClinicalTrials.gov record {nct_id}. Lead sponsor: {sponsor or 'not listed'}. "
        f"Overall status: {overall_status.replace('_', ' ').title()}."
    )
    if condition_names:
        snippet += " Conditions: " + ", ".join(condition_names[:4]) + "."
    if intervention_names:
        snippet += " Interventions: " + ", ".join(intervention_names[:4]) + "."
    snippet += " Results: " + ("posted." if has_results else "not posted in this registry record.")
    if unmatched_institutions:
        snippet += " Named organizations not found in the record: " + ", ".join(unmatched_institutions) + "."
    if unmatched_conditions:
        snippet += " Claimed conditions that do not match the record: " + ", ".join(unmatched_conditions) + "."
    if unmatched_interventions:
        snippet += " Claimed interventions that do not match the record: " + ", ".join(unmatched_interventions) + "."
    return EvidenceItem(
        provider="ClinicalTrials.gov",
        source_type="Clinical trial registry",
        title=f"{nct_id}: {title or 'Clinical trial registry record'}",
        url=f"https://clinicaltrials.gov/study/{nct_id}",
        publisher=sponsor or "U.S. National Library of Medicine",
        published_at=str(status.get("studyFirstPostDateStruct", {}).get("date") or "")[:10] or None,
        snippet=snippet,
        external_rating=rating,
        relationship=relationship,
        caveat=(
            "This check verifies the registry identifier and listed organizations only. Registration does not prove that "
            "a treatment is safe, effective, completed, peer reviewed, or accurately described in the submitted content."
        ),
        source_quality=96,
        directness=directness,
        relevance_score=100,
        integrity_status=("Registry metadata mismatch" if mismatches else "Registry record found"),
        provenance_notes=[
            "Official ClinicalTrials.gov API v2 record checked during this retrieval.",
            "Summary results are posted in the registry." if has_results else "No summary results are posted in the registry record.",
        ],
    )


def missing_clinical_trial_item(
    identifier_or_institution: str,
    claim: str,
    identifier: bool,
    explicit_registry_assertion: bool = False,
) -> EvidenceItem:
    search_term = identifier_or_institution
    target = f"ClinicalTrials.gov identifier {identifier_or_institution}" if identifier else f"named institution {identifier_or_institution}"
    contradiction = identifier or explicit_registry_assertion
    return EvidenceItem(
        provider="ClinicalTrials.gov",
        source_type="Clinical trial registry",
        title=f"No matching ClinicalTrials.gov record found for {identifier_or_institution}",
        url="https://clinicaltrials.gov/search?term=" + quote(search_term, safe=""),
        publisher="U.S. National Library of Medicine",
        snippet=f"The official registry search did not return a record matching the {target} asserted in this claim.",
        external_rating=("Registry record not found" if contradiction else "No sponsor match found in ClinicalTrials.gov"),
        relationship="contradicts" if contradiction else "context",
        caveat=(
            "This is a negative lookup in ClinicalTrials.gov, not proof that no study exists in another national or "
            "international registry. Recheck spelling and require the author to provide the exact registry record."
        ),
        source_quality=96,
        directness="Direct fact-check" if contradiction else "Research lead",
        relevance_score=100,
        integrity_status="No matching registry record" if contradiction else "Not corroborated in this registry",
        provenance_notes=["Official ClinicalTrials.gov API v2 search checked during this retrieval."],
    )


async def clinical_trials_request(
    client: httpx.AsyncClient,
    url: str,
    params: dict[str, str | int] | None = None,
) -> httpx.Response:
    """Retry only transient registry failures; never retry a definitive 4xx."""
    last_error: Exception | None = None
    for attempt in range(2):
        try:
            response = await client.get(url, params=params, timeout=httpx.Timeout(12.0, connect=6.0))
            if response.status_code not in {429, 500, 502, 503, 504}:
                return response
            last_error = httpx.HTTPStatusError(
                f"ClinicalTrials.gov returned HTTP {response.status_code}",
                request=response.request,
                response=response,
            )
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            last_error = exc
        if attempt == 0:
            await asyncio.sleep(0.3)
    if last_error:
        raise last_error
    raise RuntimeError("ClinicalTrials.gov request failed without a response.")


async def search_clinical_trials(client: httpx.AsyncClient, claim: str, context: str = "") -> tuple[list[EvidenceItem], list[str]]:
    # Query identifiers from the claim itself. Reusing an ID found elsewhere
    # in article context for every selected sentence creates duplicate lookups
    # and can attach the trial to an unrelated claim.
    identifiers = list(dict.fromkeys(match.group(0).upper() for match in NCT_ID_PATTERN.finditer(claim)))
    institutions = extract_claimed_institutions(claim)
    items: list[EvidenceItem] = []
    warnings: list[str] = []

    for nct_id in identifiers[:5]:
        response = await clinical_trials_request(client, f"https://clinicaltrials.gov/api/v2/studies/{nct_id}")
        if response.status_code == 404:
            items.append(missing_clinical_trial_item(nct_id, claim, identifier=True))
            continue
        response.raise_for_status()
        item = clinical_trial_item(response.json(), claim, nct_id)
        if item:
            items.append(item)

    if not identifiers and institutions and TRIAL_ASSERTION_PATTERN.search(claim):
        # Search only explicit registry/trial assertions. A generic mention of
        # an institute must not create an absence verdict.
        for institution in institutions[:2]:
            response = await clinical_trials_request(client, "https://clinicaltrials.gov/api/v2/studies", params={
                "query.spons": institution,
                "pageSize": 5,
                "format": "json",
            })
            response.raise_for_status()
            studies = response.json().get("studies") or []
            matched_study = next((
                study for study in studies
                if any(organization_matches(institution, registered) for registered in clinical_trial_organizations(study))
            ), None)
            if matched_study:
                item = clinical_trial_item(matched_study, claim)
                if item:
                    items.append(item)
            else:
                items.append(missing_clinical_trial_item(
                    institution,
                    claim,
                    identifier=False,
                    explicit_registry_assertion=bool(EXPLICIT_CLINICALTRIALS_REGISTRATION_PATTERN.search(claim)),
                ))

    if not identifiers and not (institutions and TRIAL_ASSERTION_PATTERN.search(claim)):
        warnings.append("ClinicalTrials.gov was not queried because this claim contains no NCT identifier or explicit named-institution trial assertion.")
    return items, warnings


def public_web_discovery_configured() -> bool:
    return os.getenv("ENABLE_PUBLIC_WEB_DISCOVERY", "true").strip().lower() in {"1", "true", "yes", "on"}


def public_web_max_pages() -> int:
    try:
        configured = int(os.getenv("PUBLIC_WEB_MAX_PAGES", "2"))
    except ValueError:
        configured = 2
    return max(1, min(3, configured))


def public_web_query(claim: str, subject: str | None) -> str:
    """Build a bounded GDELT query without forwarding arbitrary operators."""
    tokens = [
        token.lower() for token in words(claim)
        if len(token) >= 4 and token.lower() not in EVIDENCE_QUERY_STOPWORDS
    ]
    unique = list(dict.fromkeys(tokens))[:8]
    if subject and len(words(subject)) <= 8:
        subject_phrase = " ".join(words(subject))[:120].replace('"', "")
        remaining = [token for token in unique if token not in subject_phrase.lower()][:4]
        return " ".join([f'"{subject_phrase}"', *remaining]).strip()
    return " ".join(unique)


async def robots_allows_public_page(url: str) -> bool:
    """Fail closed when a publisher's robots policy cannot be checked safely."""
    cleaned = await validate_public_url(url)
    parsed = urlparse(cleaned)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    await validate_public_url(robots_url)
    try:
        async with httpx.AsyncClient(
            follow_redirects=False,
            timeout=httpx.Timeout(4.0, connect=2.0),
            headers=PUBLIC_WEB_HEADERS,
            trust_env=False,
        ) as robots_client:
            async with robots_client.stream("GET", robots_url) as response:
                if response.status_code == 404:
                    return True
                if response.status_code >= 400:
                    return False
                declared = response.headers.get("content-length", "")
                if declared.isdigit() and int(declared) > 512_000:
                    return False
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > 512_000:
                        return False
                encoding = response.encoding or "utf-8"
    except httpx.HTTPError:
        return False
    policy = robotparser.RobotFileParser()
    policy.set_url(robots_url)
    policy.parse(bytes(body).decode(encoding, errors="replace").splitlines())
    return policy.can_fetch(PUBLIC_WEB_USER_AGENT, cleaned)


def qualifying_api_corroborators(
    items: list[EvidenceItem], claim: str, subject: str | None,
) -> list[EvidenceItem]:
    """Return independent structured leads strong enough to unlock web crawling."""
    output = []
    for item in items:
        if item.source_type == "Public web article" or item.source_quality < 55:
            continue
        floor = EVIDENCE_RELEVANCE_FLOORS.get(item.source_type, 65)
        if item.relevance_score >= floor and evidence_matches_specific_claim(item, claim, subject):
            output.append(item)
    return output


async def search_public_web(
    client: httpx.AsyncClient,
    claim: str,
    subject: str | None,
    corroborators: list[EvidenceItem],
) -> tuple[list[EvidenceItem], list[str]]:
    """Discover and scrape a few public news pages behind two verification gates."""
    bundle = get_model_bundle()
    model = bundle.evidence_model
    if not model:
        return [], ["Public web discovery was skipped because no validation-gated evidence model is loaded."]
    if not corroborators:
        return [], ["Public web discovery was skipped because no existing API produced a qualifying corroborating lead."]
    query = public_web_query(claim, subject)
    if len(query) < 4:
        return [], ["Public web discovery was skipped because the claim did not produce a safe, specific search query."]

    response = await client.get("https://api.gdeltproject.org/api/v2/doc/doc", params={
        "query": query,
        "mode": "artlist",
        "format": "json",
        "maxrecords": 6,
        "timespan": "3m",
        "sort": "hybridrel",
    }, timeout=httpx.Timeout(7.0, connect=3.0))
    response.raise_for_status()
    try:
        payload = response.json()
    except ValueError as exc:
        raise RuntimeError("GDELT returned a non-JSON response") from exc
    raw_articles = payload.get("articles", []) if isinstance(payload, dict) else []
    candidates = []
    seen_hosts: set[str] = set()
    maximum_pages = public_web_max_pages()
    for raw in raw_articles:
        url = str(raw.get("url") or "") if isinstance(raw, dict) else ""
        host = (urlparse(url).hostname or "").lower().removeprefix("www.")
        if not url or not host or host in seen_hosts:
            continue
        seen_hosts.add(host)
        candidates.append(raw)
        if len(candidates) >= maximum_pages:
            break

    corroborated_by = sorted({item.provider for item in corroborators})
    threshold = max(0.75, float(model.get("decision_threshold", 0.5)))

    async def scrape(raw: dict) -> tuple[EvidenceItem | None, str | None]:
        url = str(raw.get("url") or "")
        try:
            if not await robots_allows_public_page(url):
                return None, f"Skipped {urlparse(url).hostname or 'a discovered page'} because its robots policy did not permit retrieval or could not be checked."
            html, final_url, _ = await asyncio.wait_for(
                fetch_public_article(url, headers=PUBLIC_WEB_HEADERS), timeout=10.0,
            )
            if not final_url.startswith("https://"):
                return None, "Skipped a discovered page because its final URL was not HTTPS."
            article = parse_article_html(html, final_url)
            snippet = clean_evidence_text(str(article.get("text") or ""), 1800)
            title = clean_evidence_text(str(article.get("title") or raw.get("title") or ""), 250)
            if not title or len(words(snippet)) < 20:
                return None, "Skipped a discovered page because it did not expose enough readable article text."
            prediction = bundle.evidence_relevance(
                claim, title, snippet, "GDELT Web Discovery", "Public web article", "Background context",
            )
            if prediction is None or prediction.relevance < threshold:
                return None, "A scraped page was rejected by the validation-gated evidence model."
            publisher = clean_evidence_text(str(article.get("publisher") or urlparse(final_url).hostname or ""), 180)
            return EvidenceItem(
                provider="GDELT Web Discovery",
                source_type="Public web article",
                title=title,
                url=final_url,
                publisher=publisher or None,
                published_at=str(article.get("publication_date") or raw.get("seendate") or "")[:10] or None,
                snippet=snippet,
                relationship="context",
                caveat=(
                    "This page was automatically discovered and extracted from the public web. "
                    "It passed model relevance and independent-API corroboration gates, but those gates do not establish accuracy, independence, or factual support."
                ),
                source_quality=45,
                directness="Background context",
                relevance_score=round(prediction.relevance * 100),
                relevance_method="Validation-gated relevance model",
                relevance_model_version=prediction.model_version,
                verification_gate="Model relevance plus independent API corroboration",
                corroborated_by=corroborated_by,
                provenance_notes=[
                    "Discovered through the GDELT DOC 2.0 article index.",
                    "Corroborating API leads: " + ", ".join(corroborated_by) + ".",
                    "Robots policy was checked before fetching the page.",
                ],
            ), None
        except (HTTPException, httpx.HTTPError, asyncio.TimeoutError, RuntimeError, ValueError):
            return None, f"A GDELT-discovered page from {urlparse(url).hostname or 'an unknown host'} could not pass safe extraction and verification."

    scraped = await asyncio.gather(*(scrape(raw) for raw in candidates))
    items = [item for item, _ in scraped if item is not None]
    warnings = list(dict.fromkeys(warning for _, warning in scraped if warning))
    return items, warnings


async def retrieve_claim_evidence(
    client: httpx.AsyncClient,
    claim: str,
    context: str = "",
    crossref_gate: asyncio.Semaphore | None = None,
) -> ClaimEvidenceResult:
    providers = ["Wikipedia", "Crossref"]
    warnings: list[str] = []
    query, subject = build_evidence_query(claim, context)
    wikipedia_query = subject or query
    evidence_language = detect_language(f"{context} {claim}".strip())
    async def crossref_search() -> list[EvidenceItem]:
        if crossref_gate is None:
            return await search_crossref(client, query)
        async with crossref_gate:
            return await search_crossref(client, query)

    tasks = [search_wikipedia(client, wikipedia_query, evidence_language.language_code), crossref_search()]
    if subject:
        providers.append("Wikidata")
        tasks.append(search_wikidata(client, subject))
    domains = detect_content_domains(f"{claim} {context}")
    if any(domain in domains for domain in ("Health and medicine", "Science and environment")):
        providers.append("Europe PMC")
        tasks.append(search_europe_pmc(client, query))
    clinical_trial_requested = bool(NCT_ID_PATTERN.search(claim) or (
        TRIAL_ASSERTION_PATTERN.search(claim) and extract_claimed_institutions(claim)
    ))
    if clinical_trial_requested:
        providers.append("ClinicalTrials.gov")
        tasks.append(search_clinical_trials(client, claim, context))
    openalex_key = os.getenv("OPENALEX_API_KEY", "").strip()
    if openalex_key:
        providers.append("OpenAlex")
        tasks.append(search_openalex(client, query, openalex_key))
    else:
        warnings.append("OpenAlex research search is not enabled. Add a free OPENALEX_API_KEY to broaden scholarly discovery.")
    google_key = os.getenv("GOOGLE_FACT_CHECK_API_KEY", "").strip()
    if google_key:
        providers.append("Google Fact Check Tools")
        tasks.append(search_google_fact_checks(client, query, google_key))
    else:
        warnings.append("Google Fact Check search is not enabled. Add GOOGLE_FACT_CHECK_API_KEY to use published ClaimReview results.")

    # A provider can issue several requests internally. Bound its total time,
    # not just each individual HTTP request, so large reports remain bounded.
    responses = await asyncio.gather(*(asyncio.wait_for(task, timeout=18.0) for task in tasks), return_exceptions=True)
    combined: list[EvidenceItem] = []
    completed: list[str] = []
    for provider, response in zip(providers, responses):
        if isinstance(response, Exception):
            warnings.append(f"{provider} could not be searched during this request.")
            continue
        completed.append(provider)
        if provider == "ClinicalTrials.gov":
            registry_items, registry_warnings = response
            combined.extend(registry_items)
            warnings.extend(registry_warnings)
        else:
            combined.extend(response)

    relevant: list[EvidenceItem] = []
    bundle = get_model_bundle()
    evidence_model = bundle.evidence_model
    for item in combined:
        item.relevance_score = evidence_relevance_score(item, claim, subject, context)
        if evidence_model:
            item.relevance_method = "Rules plus calibrated relevance model"
            item.relevance_model_version = str(evidence_model.get("version") or "unknown")
        if item.relevance_score:
            relevant.append(item)
    removed_count = len(combined) - len(relevant)
    if removed_count:
        warnings.append(f"Removed {removed_count} result{'s' if removed_count != 1 else ''} that did not match the article subject or claim terms.")

    public_web_enabled = public_web_discovery_configured()
    if public_web_enabled and evidence_model:
        corroborators = qualifying_api_corroborators(relevant, claim, subject)
        if corroborators:
            providers.append("GDELT Web Discovery")
            try:
                web_items, web_warnings = await asyncio.wait_for(
                    search_public_web(client, claim, subject, corroborators), timeout=18.0,
                )
                completed.append("GDELT Web Discovery")
                relevant.extend(web_items)
                warnings.extend(web_warnings)
            except (httpx.HTTPError, asyncio.TimeoutError, RuntimeError, ValueError):
                warnings.append("GDELT Web Discovery could not complete during this request; structured API results were preserved.")
        else:
            warnings.append("Public web discovery was not opened because existing APIs produced no qualifying corroborating lead for this claim.")
    elif public_web_enabled:
        warnings.append("Public web discovery is locked until a validation-gated evidence relevance model is trained and promoted.")

    deduplicated: list[EvidenceItem] = []
    seen_urls: set[str] = set()
    for item in relevant:
        if item.url in seen_urls:
            continue
        seen_urls.add(item.url)
        deduplicated.append(item)
    return ClaimEvidenceResult(
        claim=claim, items=deduplicated[:10], providers_searched=providers, warnings=warnings,
        providers_completed=completed,
        status="complete" if len(completed) == len(providers) else ("partial" if completed else "failed"),
    )


EVIDENCE_RELEVANCE_FLOORS = {
    "Fact-check review": 65,
    "Scholarly work": 70,
    "Encyclopedic context": 60,
    "Structured data": 65,
    "Clinical trial registry": 95,
    "Public web article": 78,
}
EVIDENCE_TYPE_CAPS = {
    "Fact-check review": 3,
    "Scholarly work": 2,
    "Encyclopedic context": 1,
    "Structured data": 1,
    "Clinical trial registry": 2,
    "Public web article": 1,
}
EVIDENCE_BROAD_TOPIC_WORDS = {
    "article", "country", "government", "impeachment", "official", "officials", "philippine",
    "philippines", "president", "public", "report", "research", "study", "vice",
}


def evidence_fingerprint(item: EvidenceItem) -> str:
    """Identify the same source across claims and metadata providers."""
    if item.source_type == "Clinical trial registry":
        # Different negative registry lookups share the /search path but are
        # not duplicates (for example, one checks an institute and another an
        # NCT identifier). Preserve the checked target in the fingerprint.
        normalized_title = re.sub(r"[^a-z0-9]+", " ", item.title.lower()).strip()
        return f"clinical-registry:{normalized_title}"
    parsed = urlparse(item.url.strip())
    host = parsed.netloc.lower().removeprefix("www.")
    path = re.sub(r"/+$", "", parsed.path.lower())
    if host in {"doi.org", "dx.doi.org"} and path:
        return f"doi:{path.lstrip('/')}"
    if host and path:
        return f"url:{host}{path}"
    normalized_title = re.sub(r"[^a-z0-9]+", " ", item.title.lower()).strip()
    return f"title:{normalized_title}"


def evidence_matches_specific_claim(item: EvidenceItem, claim: str, subject: str | None = None) -> bool:
    """Reject a broad person/topic match that does not address the claim itself."""
    if item.source_type == "Fact-check review":
        return True
    if item.source_type == "Clinical trial registry":
        item_ids = {match.group(0).upper() for match in NCT_ID_PATTERN.finditer(item.title + " " + item.url)}
        claim_ids = {match.group(0).upper() for match in NCT_ID_PATTERN.finditer(claim)}
        if claim_ids:
            return bool(item_ids & claim_ids)
        return any(
            organization_matches(institution, f"{item.title} {item.snippet} {item.publisher or ''}")
            for institution in extract_claimed_institutions(claim)
        )
    claim_tokens = {
        token.lower() for token in words(claim)
        if len(token) >= 4
        and token.lower() not in EVIDENCE_QUERY_STOPWORDS
        and token.lower() not in EVIDENCE_BROAD_TOPIC_WORDS
        and not token.isdigit()
    }
    if subject:
        claim_tokens -= {token.lower() for token in words(subject) if len(token) >= 4}
    if not claim_tokens:
        return False
    source_tokens = {
        token.lower() for token in words(f"{item.title} {item.snippet}")
        if len(token) >= 4 and token.lower() not in EVIDENCE_BROAD_TOPIC_WORDS
    }
    overlap = len(claim_tokens & source_tokens)
    required = 1 if item.source_type == "Structured data" else min(2, len(claim_tokens))
    return overlap >= required


def deduplicate_batch_evidence(results: list[ClaimEvidenceResult], context: str = "") -> list[ClaimEvidenceResult]:
    """Deduplicate within each claim, preserving sources relevant to several claims."""
    candidates: list[tuple[int, EvidenceItem]] = []
    removed_by_result = Counter()
    subject = evidence_subject(context) if context else None
    for result_index, result in enumerate(results):
        for item in result.items:
            floor = EVIDENCE_RELEVANCE_FLOORS.get(item.source_type, 65)
            if item.relevance_score < floor or not evidence_matches_specific_claim(item, result.claim, subject):
                removed_by_result[result_index] += 1
                continue
            candidates.append((result_index, item))

    directness_rank = {"Direct fact-check": 3, "Research lead": 2, "Background context": 1}
    relationship_rank = {"contradicts": 2, "supports": 2, "context": 1}
    candidates.sort(
        key=lambda entry: (
            entry[1].relevance_score,
            directness_rank.get(entry[1].directness, 0),
            relationship_rank.get(entry[1].relationship, 0),
            entry[1].source_quality,
        ),
        reverse=True,
    )

    assigned: list[list[EvidenceItem]] = [[] for _ in results]
    type_counts: list[Counter] = [Counter() for _ in results]
    seen_sources: list[set[str]] = [set() for _ in results]
    for result_index, item in candidates:
        fingerprint = evidence_fingerprint(item)
        if fingerprint in seen_sources[result_index]:
            removed_by_result[result_index] += 1
            continue
        type_cap = EVIDENCE_TYPE_CAPS.get(item.source_type, 1)
        if type_counts[result_index][item.source_type] >= type_cap or len(assigned[result_index]) >= 5:
            removed_by_result[result_index] += 1
            continue
        seen_sources[result_index].add(fingerprint)
        type_counts[result_index][item.source_type] += 1
        assigned[result_index].append(item)

    output: list[ClaimEvidenceResult] = []
    for result_index, result in enumerate(results):
        items = sorted(
            assigned[result_index],
            key=lambda item: (directness_rank.get(item.directness, 0), item.relevance_score, item.source_quality),
            reverse=True,
        )
        warnings = list(result.warnings)
        removed = removed_by_result[result_index]
        if removed:
            warnings.append(
                f"Filtered {removed} repeated, low-relevance, or lower-ranked evidence lead"
                f"{'s' if removed != 1 else ''} for this claim."
            )
        output.append(result.model_copy(update={"items": items, "warnings": warnings}))
    return output


@app.get("/health")
def health() -> dict[str, object]:
    model_status = get_model_bundle().status()
    public_web_configured = public_web_discovery_configured()
    return {
        "status": "ok",
        "scanner_version": SCANNER_VERSION,
        "claim_model_loaded": bool(model_status["claim_model"]["loaded"]),
        "evidence_model_loaded": bool(model_status["evidence_model"]["loaded"]),
        "public_web_discovery_active": public_web_configured and bool(model_status["evidence_model"]["loaded"]),
    }


@app.get("/model-status")
def model_status() -> dict[str, object]:
    """Expose artifact provenance without exposing training data or credentials."""
    status = get_model_bundle().status()
    configured = public_web_discovery_configured()
    model_loaded = bool(status["evidence_model"]["loaded"])
    status["public_web_discovery"] = {
        "configured": configured,
        "active": configured and model_loaded,
        "provider": "GDELT DOC 2.0",
        "maximum_pages_per_claim": public_web_max_pages(),
        "requires_api_corroboration": True,
        "reason_inactive": (
            None if configured and model_loaded
            else "A validation-gated evidence relevance model must be promoted."
            if configured else "ENABLE_PUBLIC_WEB_DISCOVERY is disabled."
        ),
    }
    return status


@app.post("/retrieve-evidence", response_model=EvidenceBatchResponse)
async def retrieve_evidence(payload: EvidenceBatchRequest) -> EvidenceBatchResponse:
    claims = [re.sub(r"\s+", " ", claim).strip() for claim in payload.claims]
    if any(len(claim) < 15 or len(claim) > 1_500 for claim in claims):
        raise HTTPException(status_code=422, detail="Each evidence query must contain between 15 and 1,500 characters.")
    headers = {"User-Agent": "VeriLens/0.9 (local evidence research prototype; http://localhost:8080)"}
    timeout = httpx.Timeout(15.0, connect=6.0)
    async with httpx.AsyncClient(timeout=timeout, headers=headers, follow_redirects=True, trust_env=False) as client:
        # Bound total concurrent claim searches and serialize Crossref calls.
        # This covers every submitted claim without flooding free providers.
        claim_gate = asyncio.Semaphore(3)
        crossref_gate = asyncio.Semaphore(1)

        async def search_one(claim: str) -> ClaimEvidenceResult:
            async with claim_gate:
                try:
                    return await asyncio.wait_for(
                        retrieve_claim_evidence(client, claim, payload.context or "", crossref_gate), timeout=40.0,
                    )
                except Exception:
                    # Preserve positional mapping even if one claim encounters
                    # malformed upstream data or an unexpected parser error.
                    return ClaimEvidenceResult(
                        claim=claim, items=[], providers_searched=[], providers_completed=[], status="failed",
                        warnings=["This claim could not be searched during this request. Existing evidence should be retained."],
                    )

        results = await asyncio.gather(*(search_one(claim) for claim in claims))
    results = deduplicate_batch_evidence(results, payload.context or "")
    return EvidenceBatchResponse(
        results=list(results),
        limitation=(
            "Retrieved items are evidence leads, not automatic proof. Search relevance can be wrong. "
            "Public web pages are admitted only after model relevance and independent API corroboration gates, which still do not establish truth. "
            "Open each source, confirm it addresses the same claim, and assess source quality before changing a factual verdict."
        ),
    )


def validate_url_structure(url: str) -> tuple[str, str, int]:
    cleaned = url.strip()
    try:
        parsed = urlparse(cleaned)
        port = parsed.port
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="The article URL contains an invalid port.") from exc

    if parsed.scheme.lower() not in {"http", "https"}:
        raise HTTPException(status_code=422, detail="Article URLs must begin with http:// or https://.")
    if not parsed.hostname:
        raise HTTPException(status_code=422, detail="The article URL must contain a public hostname.")
    if parsed.username or parsed.password:
        raise HTTPException(status_code=422, detail="Article URLs cannot contain embedded usernames or passwords.")
    if parsed.fragment:
        cleaned = cleaned.split("#", 1)[0]

    host = parsed.hostname.rstrip(".").lower()
    if host == "localhost" or host.endswith(".localhost"):
        raise HTTPException(status_code=422, detail="Local and private-network URLs are not allowed.")
    effective_port = port or (443 if parsed.scheme.lower() == "https" else 80)
    if effective_port not in {80, 443}:
        raise HTTPException(status_code=422, detail="Only standard HTTP and HTTPS ports are allowed.")
    return cleaned, host, effective_port


def resolve_public_host(host: str, port: int) -> None:
    try:
        addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise HTTPException(status_code=422, detail="The article hostname could not be resolved.") from exc
    if not addresses:
        raise HTTPException(status_code=422, detail="The article hostname did not resolve to an address.")

    for address in addresses:
        ip = ipaddress.ip_address(address[4][0])
        if not ip.is_global:
            raise HTTPException(status_code=422, detail="Local, private, reserved, and special-use network addresses are not allowed.")


async def validate_public_url(url: str) -> str:
    cleaned, host, port = validate_url_structure(url)
    await asyncio.to_thread(resolve_public_host, host, port)
    return cleaned


def article_http_error_detail(status_code: int) -> str:
    if status_code == 403:
        return (
            "The publisher refused automated article extraction (HTTP 403). This does not mean the link is invalid. "
            "Open the article in your browser, copy the main article text, and use Paste Text instead. "
            "VeriLens does not bypass paywalls or protected access."
        )
    if status_code in {401, 402}:
        return "The article requires authentication or paid access, which VeriLens does not bypass. Use Paste Text if you are allowed to copy the article."
    if status_code == 429:
        return "The publisher is temporarily limiting automated requests (HTTP 429). Wait a few minutes or use Paste Text."
    if status_code == 451:
        return "The publisher reports that the article is unavailable for legal reasons (HTTP 451)."
    return f"The article server returned HTTP {status_code}. Check that the page is public, or use Paste Text instead."


async def fetch_public_article(url: str, headers: dict[str, str] | None = None) -> tuple[str, str, str]:
    current = url
    # Some publisher pages are slow because their first response is generated
    # dynamically. Give them a little longer than evidence-provider searches,
    # while retaining a hard upper bound for the local web request.
    timeout = httpx.Timeout(ARTICLE_RESPONSE_TIMEOUT_SECONDS, connect=8.0)
    access_retry_used = False
    redirect_count = 0

    async with httpx.AsyncClient(
        follow_redirects=False,
        timeout=timeout,
        headers=headers or ARTICLE_REQUEST_HEADERS,
        trust_env=False,
    ) as client:
        while redirect_count <= MAX_REDIRECTS:
            current = await validate_public_url(current)
            try:
                request_headers = {}
                if access_retry_used:
                    parsed_current = urlparse(current)
                    request_headers["Referer"] = f"{parsed_current.scheme}://{parsed_current.netloc}/"
                async with client.stream("GET", current, headers=request_headers) as response:
                    if response.status_code in {301, 302, 303, 307, 308}:
                        location = response.headers.get("location")
                        if not location:
                            raise HTTPException(status_code=422, detail="The article redirected without a destination.")
                        current = urljoin(current, location)
                        redirect_count += 1
                        continue
                    if response.status_code == 403 and not access_retry_used:
                        access_retry_used = True
                        continue
                    if response.status_code >= 400:
                        raise HTTPException(status_code=422, detail=article_http_error_detail(response.status_code))

                    content_type = response.headers.get("content-type", "").split(";", 1)[0].lower()
                    if content_type not in {"text/html", "application/xhtml+xml"}:
                        raise HTTPException(status_code=415, detail="The URL does not point to an HTML article page.")
                    declared_length = response.headers.get("content-length")
                    if declared_length and declared_length.isdigit() and int(declared_length) > MAX_ARTICLE_BYTES:
                        raise HTTPException(status_code=413, detail="The article page is larger than the 2 MB extraction limit.")

                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > MAX_ARTICLE_BYTES:
                            raise HTTPException(status_code=413, detail="The article page is larger than the 2 MB extraction limit.")
                    encoding = response.encoding or "utf-8"
                    return bytes(body).decode(encoding, errors="replace"), str(response.url), content_type
            except HTTPException:
                raise
            except httpx.TimeoutException as exc:
                raise HTTPException(
                    status_code=504,
                    detail=(
                        "The article website did not respond within 25 seconds. "
                        "It may be temporarily slow or blocking automated article access. Retry once, "
                        "or use Paste Text to analyze the article immediately."
                    ),
                ) from exc
            except httpx.HTTPError as exc:
                raise HTTPException(status_code=422, detail="The article page could not be downloaded.") from exc

        raise HTTPException(status_code=422, detail="The article exceeded the redirect limit.")


class PublicPageMetadata(HTMLParser):
    """Read inert preview metadata without executing scripts or fetching media."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.values: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "meta":
            return
        fields = {name.lower(): value or "" for name, value in attrs}
        key = (fields.get("property") or fields.get("name") or "").lower()
        if key and fields.get("content"):
            self.values.setdefault(key, fields["content"][:5000])


def parse_article_html(html: str, source_url: str) -> dict[str, str | None]:
    preview = PublicPageMetadata()
    preview.feed(html)
    meta = preview.values
    host = (urlparse(source_url).hostname or "").lower().removeprefix("www.")
    social = any(host == domain or host.endswith("." + domain) for domain in (
        "facebook.com", "fb.com", "instagram.com", "twitter.com", "x.com", "tiktok.com",
        "threads.net", "threads.com", "bsky.app", "reddit.com",
    ))
    text = extract_article_text(
        html,
        url=source_url,
        include_comments=False,
        include_tables=True,
        favor_precision=True,
        output_format="txt",
    )
    metadata = extract_metadata(html, default_url=source_url)
    description = clean_evidence_text(meta.get("og:description") or meta.get("twitter:description") or "", 5000)
    title = clean_evidence_text(meta.get("og:title") or meta.get("twitter:title") or getattr(metadata, "title", "") or "", 300)
    access_wall = re.compile(r"(?:log\s?in|sign\s?in|sign up|create an account|access denied|just a moment|verify you are human)", re.I)
    generic_preview = re.compile(r"(?:log\s?in|sign\s?in|sign up|create an account|join (?:facebook|instagram|x|twitter)|connect with friends|make your day|see (?:photos|posts|videos) from)", re.I)
    description_is_content = len(description) >= 35 and len(words(description)) >= 6 and not generic_preview.search(description)
    preview_only = False
    # Public social previews can contain the actual post while the rendered
    # document is only navigation. Keep the extraction limitation explicit.
    if (social or not text or len(text.strip()) < 100) and description_is_content and (social or meta.get("og:type") == "article"):
        text = description
        preview_only = True
    elif access_wall.search(title) or (social and (not text or generic_preview.search(text))):
        raise HTTPException(status_code=422, detail="This page exposes a login or access screen, not the post text. Paste the public post text or upload a screenshot instead.")
    if not text or len(text.strip()) < 20:
        raise HTTPException(status_code=422, detail="Readable article or post text could not be identified. Paste the text or upload a screenshot instead.")
    media_url = urljoin(source_url, meta.get("og:image") or meta.get("twitter:image") or "")
    if not (meta.get("og:image") or meta.get("twitter:image")) or urlparse(media_url).scheme != "https":
        media_url = None
    return {
        "text": normalize_text(text),
        "title": title or None,
        "author": getattr(metadata, "author", None) if metadata else None,
        "publication_date": getattr(metadata, "date", None) if metadata else None,
        "publisher": getattr(metadata, "sitename", None) if metadata else None,
        "content_kind": "social" if social else "article",
        "preview_only": "yes" if preview_only else None,
        "media_url": media_url,
        "media_alt": clean_evidence_text(meta.get("og:image:alt") or meta.get("twitter:image:alt") or "", 1000) or None,
    }


async def lookup_wayback_snapshot(client: httpx.AsyncClient, article_url: str) -> tuple[str | None, str | None]:
    """Find a public archived copy for provenance, never as a truth signal."""
    response = await client.get(
        "https://archive.org/wayback/available",
        params={"url": article_url},
        timeout=httpx.Timeout(4.0, connect=2.0),
    )
    response.raise_for_status()
    payload = response.json()
    snapshots = payload.get("archived_snapshots") if isinstance(payload, dict) else None
    snapshot = snapshots.get("closest") if isinstance(snapshots, dict) else None
    if not isinstance(snapshot, dict):
        return None, None
    raw_url = str(snapshot.get("url") or "")
    timestamp = str(snapshot.get("timestamp") or "")
    parsed = urlparse(raw_url)
    if snapshot.get("available") is not True or parsed.hostname != "web.archive.org":
        return None, None
    if parsed.scheme not in {"http", "https"} or not re.fullmatch(r"\d{14}", timestamp):
        return None, None
    return parsed._replace(scheme="https").geturl(), f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}"


@app.post("/extract-url", response_model=ExtractionResponse)
async def extract_url(payload: ArticleUrlRequest) -> ExtractionResponse:
    html, final_url, _ = await fetch_public_article(payload.url)
    article = parse_article_html(html, final_url)
    parsed = urlparse(final_url)
    warnings = [
        "Article metadata is extracted from page markup and may be incomplete or incorrect. Review it before relying on it."
    ]
    if article.get("preview_only"):
        warnings.append("Only the page's public preview text was available. It may be truncated; paste the full post or article for complete coverage.")
    if article.get("media_url"):
        warnings.append("Linked media metadata was saved as context. The linked image or video has not been downloaded or verified.")
    article_text = article["text"] or ""
    if len(article_text) > 50_000:
        article_text = article_text[:50_000].rsplit(" ", 1)[0]
        warnings.append("The extracted article exceeded 50,000 characters and was truncated for this prototype scan.")
    if not article["author"]:
        warnings.append("No author was identified in the accessible article markup.")
    if not article["publication_date"]:
        warnings.append("No publication date was identified in the accessible article markup.")

    archive_url = None
    archive_timestamp = None
    try:
        async with httpx.AsyncClient(follow_redirects=False, trust_env=False) as archive_client:
            archive_url, archive_timestamp = await lookup_wayback_snapshot(archive_client, final_url)
    except (httpx.HTTPError, ValueError, TypeError, KeyError):
        # Archive availability is optional; a lookup failure must not block extraction.
        pass

    return ExtractionResponse(
        filename=article["title"] or parsed.hostname or "Web article",
        content_type="text/html",
        extraction_method="Public preview metadata" if article.get("preview_only") else "Public article extraction",
        text=article_text,
        warnings=warnings,
        source_url=final_url,
        title=article["title"],
        author=article["author"],
        publication_date=article["publication_date"],
        publisher=article["publisher"] or parsed.hostname,
        archive_url=archive_url,
        archive_timestamp=archive_timestamp,
        content_kind=article.get("content_kind") or "article",
        media_url=article.get("media_url"),
        media_alt=article.get("media_alt"),
    )


@app.post("/extract", response_model=ExtractionResponse)
async def extract(file: UploadFile = File(...)) -> ExtractionResponse:
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="The maximum upload size is 10 MB.")
    if not data:
        raise HTTPException(status_code=422, detail="The uploaded file is empty.")

    content_type = (file.content_type or "application/octet-stream").lower()
    filename = file.filename or "upload"
    warnings: list[str] = []

    if content_type == "application/pdf" or filename.lower().endswith(".pdf"):
        try:
            document = fitz.open(stream=data, filetype="pdf")
        except Exception as exc:
            raise HTTPException(status_code=422, detail="The PDF could not be opened.") from exc
        if document.page_count > MAX_PDF_PAGES:
            raise HTTPException(status_code=422, detail=f"The prototype accepts up to {MAX_PDF_PAGES} PDF pages.")

        page_texts: list[str] = []
        ocr_pages = 0
        confidences: list[float] = []
        for number, page in enumerate(document, start=1):
            page_text = page.get_text("text").strip()
            if len(page_text) < 20:
                pixmap = page.get_pixmap(matrix=fitz.Matrix(1.8, 1.8), alpha=False)
                image = Image.open(io.BytesIO(pixmap.tobytes("png")))
                page_text, confidence = ocr_image(image)
                if confidence is not None:
                    confidences.append(confidence)
                ocr_pages += 1
            if page_text:
                page_texts.append(f"[Page {number}]\n{page_text}")
            else:
                warnings.append(f"No readable text was found on page {number}.")
        if ocr_pages:
            warnings.append(f"OCR was used on {ocr_pages} page{'s' if ocr_pages != 1 else ''}; review the extracted text carefully.")
        text = normalize_text("\n\n".join(page_texts))
        if len(text) < 20:
            raise HTTPException(status_code=422, detail="No usable text could be extracted from the PDF.")
        return ExtractionResponse(
            filename=filename,
            content_type="application/pdf",
            extraction_method="PDF text extraction with OCR fallback",
            text=text,
            page_count=document.page_count,
            ocr_confidence=round(sum(confidences) / len(confidences), 1) if confidences else None,
            warnings=warnings,
        )

    if content_type.startswith("image/") or filename.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
        try:
            image = Image.open(io.BytesIO(data))
        except Exception as exc:
            raise HTTPException(status_code=422, detail="The image could not be opened.") from exc
        text, confidence = ocr_image(image)
        if len(text) < 20:
            raise HTTPException(status_code=422, detail="No usable text could be extracted from the image.")
        if confidence is not None and confidence < 75:
            warnings.append("OCR confidence is low; correct the extracted text before continuing.")
        return ExtractionResponse(
            filename=filename,
            content_type=content_type,
            extraction_method="Tesseract OCR",
            text=text,
            ocr_confidence=confidence,
            warnings=warnings,
        )

    if content_type.startswith("text/") or filename.lower().endswith(".txt"):
        try:
            text = normalize_text(data.decode("utf-8-sig"))
        except UnicodeDecodeError as exc:
            raise HTTPException(status_code=422, detail="The text file must use UTF-8 encoding.") from exc
        return ExtractionResponse(
            filename=filename,
            content_type="text/plain",
            extraction_method="UTF-8 text extraction",
            text=text,
            warnings=warnings,
        )

    raise HTTPException(status_code=415, detail="Supported uploads are PDF, PNG, JPG, JPEG, WEBP, and TXT.")


def ocr_image(image: Image.Image) -> tuple[str, float | None]:
    prepared = ImageOps.grayscale(image)
    prepared = ImageEnhance.Contrast(prepared).enhance(1.6)
    data = pytesseract.image_to_data(prepared, output_type=pytesseract.Output.DICT)
    tokens: list[str] = []
    confidences: list[float] = []
    for token, confidence in zip(data["text"], data["conf"]):
        token = token.strip()
        try:
            numeric_confidence = float(confidence)
        except (TypeError, ValueError):
            numeric_confidence = -1
        if token:
            tokens.append(token)
            if numeric_confidence >= 0:
                confidences.append(numeric_confidence)
    text = normalize_text(" ".join(tokens))
    average = round(sum(confidences) / len(confidences), 1) if confidences else None
    return text, average


@app.post("/analyze", response_model=AnalyzeResponse)
def analyze(payload: AnalyzeRequest) -> AnalyzeResponse:
    normalized = normalize_text(payload.text)
    language = detect_language(normalized)
    raw_sentences = split_sentences(normalized)
    substantive: list[tuple[int, str]] = []
    skipped_sentences: list[str] = []
    for index, sentence in enumerate(raw_sentences):
        if is_non_substantive_sentence(sentence):
            skipped_sentences.append(sentence)
        else:
            substantive.append((index, sentence))
    # Preserve original text and sentence positions for audit, but prevent
    # excluded filler from influencing topic, tone, and sensationalism scores.
    analysis_text = "\n".join(sentence for _, sentence in substantive)
    sentence_emotions = [sentence_emotional_analysis(sentence) for _, sentence in substantive]
    understanding = infer_article_understanding(analysis_text, [sentence for _, sentence in substantive], sentence_emotions)
    sentence_results = [
        analyze_sentence(sentence, original_index, sentence_emotions[index], language.language_code)
        for index, (original_index, sentence) in enumerate(substantive)
    ]
    bundle = get_model_bundle()
    claim_policy = (bundle.claim_model or {}).get("selection_policy") or {}
    minimum_confidence = float(claim_policy.get("minimum_confidence", 0.55))
    minimum_factual = float(claim_policy.get("minimum_factual_probability", 0.55))
    type_by_model_label = {
        "factual": "Factual claim", "opinion": "Opinion", "prediction": "Prediction",
        "interpretation": "Interpretation", "non_claim": "General statement",
    }
    claims: list[CandidateClaim] = []
    for sentence in sentence_results:
        prediction = bundle.classify_claim(sentence.text, language.language_code)
        use_model = prediction is not None and prediction.confidence >= minimum_confidence
        claim_type = type_by_model_label.get(prediction.label, sentence.claim_type) if use_model else sentence.claim_type
        factual_probability = prediction.probabilities.get("factual", 0.0) if prediction else 0.0
        selected = (
            claim_type == "Factual claim"
            and sentence.checkworthiness >= (30 if use_model else 35)
            and len(words(sentence.text)) >= 3
            and not sentence.text.rstrip().endswith("?")
            and (not use_model or factual_probability >= minimum_factual)
        )
        claims.append(CandidateClaim(
            text=sentence.text,
            source_sentence=sentence.text,
            claim_type=claim_type,
            selected=selected,
            checkworthiness=sentence.checkworthiness,
            review_priority=sentence.review_priority,
            concerns=[flag.label for flag in sentence.flags],
            missing_context=sentence.missing_context,
            model_label=prediction.label if prediction else None,
            model_confidence=prediction.confidence if prediction else None,
            classification_source=(f"Calibrated model {prediction.model_version}" if use_model else "Transparent rules"),
        ))
    summary = scan_summary(sentence_results, len(skipped_sentences))

    return AnalyzeResponse(
        scanner_version=SCANNER_VERSION,
        normalized_text=normalized,
        document_metrics=document_metrics(normalized, raw_sentences),
        scan_summary=summary,
        sentences=sentence_results,
        skipped_sentences=skipped_sentences,
        claims=claims,
        article_understanding=understanding,
        communication=communication_analysis(analysis_text, sentence_results, understanding),
        stance_tone_audit=stance_tone_audit(analysis_text, sentence_results),
        content_assessment=assess_content(payload.content_type, summary, sentence_results),
        language_analysis=language,
        limitation=(
            "This scan identifies wording, sourcing, context, and reasoning signals that deserve review. "
            "A flag is not proof that a statement is false. Factual verification still requires relevant external evidence. "
            + ("Language coverage is limited for this submission, so missing language flags must not be treated as reassurance."
               if language.coverage == "Limited" else "")
        ),
    )
