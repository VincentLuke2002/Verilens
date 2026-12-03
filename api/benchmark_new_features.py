"""Reproducible, offline benchmark for the all-topic stance-auditing prototype.

This is a curated challenge set, not an estimate of population-level accuracy.
It emphasizes false-positive controls (quotation, negation, cautious reporting)
and exact registry-metadata boundaries. Run with:

    python benchmark_new_features.py
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Callable

from main import AnalyzeRequest, analyze, clinical_trial_item, missing_clinical_trial_item


@dataclass(frozen=True)
class BinaryCase:
    name: str
    text: str
    expected: bool


STANCE_CASES = [
    BinaryCase("unnamed clinical cure", "A clinical study reported that this treatment cures cancer in every patient.", True),
    BinaryCase("institute proven cure", "The institute report describes the supplement as clinically proven to reverse diabetes.", True),
    BinaryCase("peer reviewed miracle", "A peer-reviewed study calls the therapy a miracle cure with guaranteed healing.", True),
    BinaryCase("hospital universal outcome", "Hospital researchers found that the drug eliminates cancer for all patients.", True),
    BinaryCase("study sweeping result", "A new study shows that this medicine always prevents influenza.", True),
    BinaryCase("formal breakthrough", "The laboratory report says a breakthrough treatment heals every patient.", True),
    BinaryCase("trial id overclaim", "Registered clinical trial NCT04280705 proves the drug is safe and effective.", True),
    BinaryCase("institutional absolute", "Researchers reported that the therapy works without side effects for everyone.", True),
    BinaryCase("formal unsupported reversal", "According to a clinical report, the formula completely reverses Alzheimer disease.", True),
    BinaryCase("political official overclaim", "A government report conclusively proves that the election was stolen.", True),
    BinaryCase("financial guarantee", "An independent analysis confirmed that the investment is guaranteed risk-free.", True),
    BinaryCase("environmental certainty", "University researchers concluded that one storm unquestionably proves permanent climate collapse.", True),
    BinaryCase("court guilt overclaim", "Court documents prove that the suspect is unquestionably guilty.", True),
    BinaryCase("technology laboratory overclaim", "The laboratory report definitively proves that the device can never fail.", True),
    BinaryCase("official data universal policy", "Official data proves that the new policy always works for everyone.", True),
    BinaryCase("consumer superlative", "An independent report confirmed that this phone is the safest product ever made.", True),
    BinaryCase("sports guaranteed prediction", "Analysts confirmed that the team is guaranteed to win the championship.", True),
    BinaryCase("linked cautious report", "According to https://www.who.int/example, the treatment may help some patients and further trials are needed.", False),
    BinaryCase("negated conclusion", "The randomized study did not prove that the treatment cures cancer, and further trials are needed.", False),
    BinaryCase("quoted advertisement", 'The regulator said the advertisement claimed, "A clinical study proves this miracle cure works."', False),
    BinaryCase("formal non-health", "The university report found that bus ridership increased during 2025.", False),
    BinaryCase("ordinary health advice", "Patients should discuss treatment options with a licensed physician.", False),
    BinaryCase("registry metadata only", "Clinical trial NCT04280705 evaluates remdesivir in hospitalized patients.", False),
    BinaryCase("cautious DOI", "The randomized trial, DOI 10.1000/example, suggests a possible benefit but cannot establish long-term safety.", False),
    BinaryCase("adverse event report", "The hospital study reported three adverse events and recommends further monitoring.", False),
    BinaryCase("systematic review limitation", "The systematic review found uncertain evidence and states that more research is needed.", False),
    BinaryCase("linked labor statistic", "According to https://www.bls.gov/example, unemployment was 4 percent in 2025.", False),
    BinaryCase("linked company filing", "According to the filing at https://www.sec.gov/example, revenue was $2 million in 2025.", False),
    BinaryCase("court charge distinction", "Court documents state that the prosecutor charged the mayor; they do not establish guilt.", False),
    BinaryCase("qualified government audit", "The government audit found a discrepancy that may reflect incomplete records.", False),
    BinaryCase("quoted political overclaim", 'The fact-checker rejected the slogan, "A government report conclusively proves the election was stolen."', False),
    BinaryCase("linked official record", "Official records at https://example.gov/archive show that the bridge opened in 1998.", False),
    BinaryCase("survey scope stated", "The survey reports responses from 800 registered participants and does not represent the whole country.", False),
    BinaryCase("analyst attributed uncertainty", "According to https://example.com/forecast, analysts say growth may slow, but the estimate is uncertain.", False),
]


SENSATIONALISM_CASES = [
    BinaryCase("cure hashtag", "Share #CuresCancer now.", True),
    BinaryCase("reverse hashtag", "The campaign promises #CancerCure for everyone.", True),
    BinaryCase("miracle hashtag", "Buy the formula using #MiracleCure.", True),
    BinaryCase("doctors hate", "This is the secret cure doctors hate.", True),
    BinaryCase("one weird trick", "One weird trick instantly heals chronic pain.", True),
    BinaryCase("century breakthrough", "It is the medical breakthrough of the century.", True),
    BinaryCase("shelf panic", "Stock up now before the shelves are empty.", True),
    BinaryCase("supply collapse", "The supply chain is collapsing, so buy now before it disappears.", True),
    BinaryCase("scarcity quantity", "Only 3 left, so order now before supplies are gone.", True),
    BinaryCase("quantum jargon", "Quantum healing resets your cells and removes all toxins.", True),
    BinaryCase("vibrational jargon", "Vibrational medicine activates the body's healing frequency.", True),
    BinaryCase("immunity hype", "This formula instantly supercharges immunity.", True),
    BinaryCase("quoted viral claim", 'The regulator warned that the ad said, "#CuresCancer with one weird trick."', False),
    BinaryCase("negated miracle", "The review concluded that the product is not a miracle cure.", False),
    BinaryCase("sports game changer", "The substitute goalkeeper was a game-changer in the final.", False),
    BinaryCase("neutral disruption", "Shipping data show a temporary supply chain disruption at the port.", False),
    BinaryCase("sourced shortage", "According to the FDA, supplies are running out, but replacement shipments arrive next week.", False),
    BinaryCase("research hashtag", "The conference used #CancerResearch to share poster abstracts.", False),
    BinaryCase("biochemical detox", "The paper measures a liver detoxification enzyme pathway.", False),
    BinaryCase("limited supply notice", "According to the manufacturer, limited supply will be allocated to hospitals first.", False),
    BinaryCase("ordinary immunity", "Vaccination trains the immune system to recognize a pathogen.", False),
    BinaryCase("quantum physics", "The physics lecture covered quantum field theory and cellular automata.", False),
    BinaryCase("clinical uncertainty", "The study may suggest benefit, but the confidence interval includes no effect.", False),
    BinaryCase("fact-check quotation", 'The article debunked the phrase "doctors hate this miracle cure."', False),
]


def registry_fixture(has_results: bool = False) -> dict:
    study = {
        "protocolSection": {
            "identificationModule": {
                "nctId": "NCT04280705",
                "briefTitle": "Adaptive COVID-19 Treatment Trial",
                "organization": {"fullName": "National Institute of Allergy and Infectious Diseases"},
            },
            "statusModule": {"overallStatus": "COMPLETED"},
            "sponsorCollaboratorsModule": {
                "leadSponsor": {"name": "National Institute of Allergy and Infectious Diseases (NIAID)"},
                "collaborators": [],
            },
            "conditionsModule": {"conditions": ["COVID-19"]},
            "armsInterventionsModule": {"interventions": [{"name": "Remdesivir"}]},
            "contactsLocationsModule": {"locations": []},
        },
        "hasResults": has_results,
    }
    if has_results:
        study["resultsSection"] = {"outcomeMeasuresModule": {"outcomeMeasures": []}}
    return study


REGISTRY_CASES: list[tuple[str, Callable[[], str], str]] = [
    ("valid registration", lambda: clinical_trial_item(registry_fixture(), "Trial NCT04280705 is registered.").relationship, "supports"),
    ("outcome without results", lambda: clinical_trial_item(registry_fixture(), "NCT04280705 proves remdesivir cures COVID-19.").relationship, "context"),
    ("outcome with results", lambda: clinical_trial_item(registry_fixture(True), "NCT04280705 shows remdesivir is effective for COVID-19.").relationship, "context"),
    ("condition mismatch", lambda: clinical_trial_item(registry_fixture(), "NCT04280705 evaluates remdesivir for cancer.").relationship, "contradicts"),
    ("intervention mismatch", lambda: clinical_trial_item(registry_fixture(), "NCT04280705 evaluated pembrolizumab in COVID-19 patients.").relationship, "contradicts"),
    ("sponsor mismatch", lambda: clinical_trial_item(registry_fixture(), "Northstar Wellness Institute ran NCT04280705.").relationship, "contradicts"),
    ("missing identifier", lambda: missing_clinical_trial_item("NCT99999999", "Trial NCT99999999 exists.", True).relationship, "contradicts"),
    ("generic sponsor absence", lambda: missing_clinical_trial_item("Northstar Wellness Institute", "A study from Northstar Wellness Institute reported a result.", False).relationship, "context"),
    ("explicit registry sponsor absence", lambda: missing_clinical_trial_item("Northstar Wellness Institute", "The study was registered on ClinicalTrials.gov.", False, True).relationship, "contradicts"),
]


def metrics(cases: list[BinaryCase], detector: Callable[[str], bool]) -> dict[str, float | int]:
    tp = fp = tn = fn = 0
    failures: list[str] = []
    for case in cases:
        predicted = detector(case.text)
        if predicted and case.expected:
            tp += 1
        elif predicted and not case.expected:
            fp += 1
            failures.append(f"false positive: {case.name}")
        elif not predicted and case.expected:
            fn += 1
            failures.append(f"false negative: {case.name}")
        else:
            tn += 1
    precision = tp / (tp + fp) if tp + fp else 1.0
    recall = tp / (tp + fn) if tp + fn else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "cases": len(cases), "tp": tp, "fp": fp, "tn": tn, "fn": fn,
        "precision": round(precision, 4), "recall": round(recall, 4), "f1": round(f1, 4),
        "failures": failures,
    }


def stance_detector(text: str) -> bool:
    result = analyze(AnalyzeRequest(text=text))
    return result.stance_tone_audit.mimicked_neutrality_detected


def sensationalism_detector(text: str) -> bool:
    result = analyze(AnalyzeRequest(text=text))
    return result.communication.sensationalism_score >= 25


def main() -> None:
    report = {
        "benchmark": "VeriLens all-topic stance and evidence auditor challenge set v2",
        "scope_warning": "Synthetic challenge-set performance; not population-level accuracy.",
        "stance_tone": metrics(STANCE_CASES, stance_detector),
        "sensationalism": metrics(SENSATIONALISM_CASES, sensationalism_detector),
    }
    registry_failures = []
    for name, detector, expected in REGISTRY_CASES:
        actual = detector()
        if actual != expected:
            registry_failures.append(f"{name}: expected {expected}, got {actual}")
    report["clinical_registry"] = {
        "cases": len(REGISTRY_CASES),
        "correct": len(REGISTRY_CASES) - len(registry_failures),
        "accuracy": round((len(REGISTRY_CASES) - len(registry_failures)) / len(REGISTRY_CASES), 4),
        "failures": registry_failures,
    }
    print(json.dumps(report, indent=2))
    if (
        report["stance_tone"]["precision"] < 0.90
        or report["stance_tone"]["recall"] < 0.90
        or report["sensationalism"]["precision"] < 0.90
        or report["sensationalism"]["recall"] < 0.90
        or report["clinical_registry"]["accuracy"] < 0.90
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
