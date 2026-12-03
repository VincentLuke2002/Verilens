"""Stable, dependency-free features shared by training and API inference.

The runtime deliberately uses hashed sparse features. Training can therefore run
on a laptop and the FastAPI service does not need a heavyweight ML framework.
"""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from collections import Counter
from typing import Iterable


TOKEN_PATTERN = re.compile(r"[^\W_]+(?:[-'][^\W_]+)*", re.UNICODE)
OPINION_MARKERS = {
    "i think", "i believe", "in my opinion", "para sa akin", "sa tingin ko",
    "palagay ko", "for me", "i feel", "we believe",
}
PREDICTION_MARKERS = {
    "will", "would", "likely", "expected", "forecast", "predict", "could",
    "maaaring", "posibleng", "inaasahang", "malamang", "siguro", "baka",
}
EVIDENCE_MARKERS = {
    "according", "reported", "published", "data", "study", "survey", "court",
    "ayon", "ulat", "datos", "pag-aaral", "talaan", "statistics",
}
FILIPINO_MARKERS = {
    "ang", "ng", "mga", "sa", "ay", "na", "nang", "para", "ayon", "hindi",
    "may", "mula", "ito", "siya", "kanila", "dahil", "kapag", "pero",
}
ENGLISH_MARKERS = {
    "the", "is", "are", "was", "were", "that", "this", "from", "according",
    "reported", "has", "have", "with", "for", "and", "but",
}


def normalize_ml_text(text: str) -> str:
    value = unicodedata.normalize("NFKC", text).casefold()
    value = value.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", value).strip()


def ml_tokens(text: str) -> list[str]:
    return TOKEN_PATTERN.findall(normalize_ml_text(text))


def infer_language_variant(text: str, detected: str | None = None) -> str:
    """Return en, tl, tl-en, or the supplied language for feature routing."""
    tokens = ml_tokens(text)
    if not tokens:
        return detected or "und"
    counts = Counter(tokens)
    tl = sum(counts[token] for token in FILIPINO_MARKERS)
    en = sum(counts[token] for token in ENGLISH_MARKERS)
    if tl >= 2 and en >= 2:
        return "tl-en"
    if tl >= 2:
        return "tl"
    if en >= 2:
        return "en"
    if detected in {"en", "tl", "tl-en"}:
        return detected
    return detected or "und"


def stable_feature_index(feature: str, dimension: int) -> tuple[int, float]:
    digest = hashlib.sha256(feature.encode("utf-8")).digest()
    index = int.from_bytes(digest[:8], "big") % dimension
    sign = -1.0 if digest[8] & 1 else 1.0
    return index, sign


def _add_hashed(target: dict[int, float], feature: str, value: float, dimension: int) -> None:
    index, sign = stable_feature_index(feature, dimension)
    target[index] = target.get(index, 0.0) + sign * value


def hashed_text_features(text: str, language: str, dimension: int = 4096) -> dict[int, float]:
    normalized = normalize_ml_text(text)
    tokens = ml_tokens(normalized)
    features: dict[int, float] = {}
    for token in tokens:
        _add_hashed(features, f"w:{token}", 1.0, dimension)
    for left, right in zip(tokens, tokens[1:]):
        _add_hashed(features, f"b:{left}_{right}", 1.0, dimension)
    compact = f" {normalized} "
    for size in (3, 4, 5):
        for start in range(max(0, len(compact) - size + 1)):
            gram = compact[start:start + size]
            if not gram.isspace():
                _add_hashed(features, f"c{size}:{gram}", 0.35, dimension)
    markers = {
        "has_number": bool(re.search(r"\d", normalized)),
        "has_date": bool(re.search(r"\b(?:19|20)\d{2}\b", normalized)),
        "question": normalized.endswith("?"),
        "quote": '"' in normalized,
        "opinion": any(marker in normalized for marker in OPINION_MARKERS),
        "prediction": any(re.search(rf"\b{re.escape(marker)}\b", normalized) for marker in PREDICTION_MARKERS),
        "evidence_cue": any(re.search(rf"\b{re.escape(marker)}\b", normalized) for marker in EVIDENCE_MARKERS),
    }
    for name, present in markers.items():
        if present:
            _add_hashed(features, f"meta:{name}", 1.0, dimension)
    _add_hashed(features, f"lang:{language}", 1.0, dimension)
    _add_hashed(features, f"length:{min(12, len(tokens) // 4)}", 1.0, dimension)
    norm = math.sqrt(sum(value * value for value in features.values())) or 1.0
    return {index: value / norm for index, value in features.items()}


def _token_set(text: str) -> set[str]:
    return {token for token in ml_tokens(text) if len(token) >= 3}


def _jaccard(left: set[str], right: set[str]) -> float:
    return len(left & right) / max(1, len(left | right))


def evidence_pair_features(
    claim: str,
    title: str,
    snippet: str,
    provider: str,
    source_type: str,
    directness: str,
    language: str,
    dimension: int = 4096,
) -> dict[int, float]:
    source = f"{title} {snippet}"
    claim_tokens = _token_set(claim)
    source_tokens = _token_set(source)
    title_tokens = _token_set(title)
    overlap = len(claim_tokens & source_tokens)
    numeric_claim = set(re.findall(r"\b\d+(?:[.,]\d+)?%?\b", claim))
    numeric_source = set(re.findall(r"\b\d+(?:[.,]\d+)?%?\b", source))
    named = {
        "token_jaccard": _jaccard(claim_tokens, source_tokens),
        "claim_recall": overlap / max(1, len(claim_tokens)),
        "title_recall": len(claim_tokens & title_tokens) / max(1, len(claim_tokens)),
        "number_recall": len(numeric_claim & numeric_source) / max(1, len(numeric_claim)) if numeric_claim else 0.0,
        "direct_fact_check": 1.0 if directness == "Direct fact-check" else 0.0,
    }
    features: dict[int, float] = {}
    for name, value in named.items():
        _add_hashed(features, f"pair:{name}", value, dimension)
    for token in sorted(claim_tokens & source_tokens):
        _add_hashed(features, f"overlap:{token}", 1.0, dimension)
    _add_hashed(features, f"provider:{normalize_ml_text(provider)}", 1.0, dimension)
    _add_hashed(features, f"source:{normalize_ml_text(source_type)}", 1.0, dimension)
    _add_hashed(features, f"direct:{normalize_ml_text(directness)}", 1.0, dimension)
    _add_hashed(features, f"lang:{language}", 1.0, dimension)
    return features


def dot_sparse(weights: dict[int, float], features: dict[int, float]) -> float:
    return sum(weights.get(index, 0.0) * value for index, value in features.items())


def sigmoid(value: float) -> float:
    if value >= 0:
        return 1.0 / (1.0 + math.exp(-min(value, 40.0)))
    exp_value = math.exp(max(value, -40.0))
    return exp_value / (1.0 + exp_value)


def softmax(values: Iterable[float]) -> list[float]:
    items = list(values)
    maximum = max(items, default=0.0)
    exps = [math.exp(min(40.0, value - maximum)) for value in items]
    total = sum(exps) or 1.0
    return [value / total for value in exps]
