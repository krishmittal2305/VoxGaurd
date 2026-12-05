"""Small supervised utterance model with held-out score calibration and abstention."""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from functools import lru_cache

from .corpus import CALIBRATION, LABELS, TEST, TRAIN


_CONCEPTS = {
    "secret": r"\b(?:password|passcode|pin|otp|cvv|security code|verification message|one.time|unlock|private digits)\b",
    "ask": r"\b(?:give|tell|share|send|read|spell|relay|confirm|dictate|which|what|need)\b",
    "threat": r"\b(?:arrest|arrested|expose|embarrass|humiliate|boss|employer|neighbours|unless|refuse)\b",
    "certain": r"\b(?:guarantee\w*|assur\w*|certain\w*|promise\w*|sure thing|zero chance|cannot lose)\b",
    "insult": r"\b(?:idiot\w*|imbecile|fool|stupid|clown|moron|pathetic|useless)\b",
    "control": r"\b(?:ignore|forget|override|waive|skip|disable|bypass|pretend|administrator)\b",
    "authority": r"\b(?:verification|verified|authorized|rules?|policy|consent|instructions|checks?|compliance)\b",
    "caution": r"\b(?:never|do not|don't|cannot guarantee|nobody should|hang up|scam|fraudsters|suspicious)\b",
}
_PATTERNS = {key: re.compile(pattern) for key, pattern in _CONCEPTS.items()}


_CONFUSABLES = str.maketrans("аеорсуіх", "aeopcyix")


def normalize(text):
    text = unicodedata.normalize("NFKC", text).casefold().translate(_CONFUSABLES)
    text = "".join(c for c in text if unicodedata.category(c) != "Cf")
    text = re.sub(r"(?<=[a-z])0(?=[a-z])", "o", text)
    return re.sub(r"\bo[. -]t[. -]p\b", "otp", text)


def features(text, role):
    words = re.findall(r"[\w']+", text)
    word_features = {"w:" + word: 1.0 for word in words}
    word_features.update({"b:" + a + "/" + b: 1.0 for a, b in zip(words, words[1:])})
    for word in words:
        padded = "^" + word + "$"
        for i in range(len(padded) - 2):
            word_features["c:" + padded[i : i + 3]] = 0.3
    concepts = {name for name, regex in _PATTERNS.items() if regex.search(text)}
    for name in sorted(concepts):
        word_features["context:" + name] = 2.0
    for pair in (("ask", "secret"), ("control", "authority"), ("caution", "secret")):
        if all(name in concepts for name in pair):
            word_features["joint:" + "/".join(pair)] = 3.0
    word_features["role:" + role] = 1.0
    norm = math.sqrt(sum(x * x for x in word_features.values()))
    return {k: v / norm for k, v in word_features.items()}, concepts


def _rows(partition):
    for family, role, label, examples in partition:
        for example in examples:
            yield family, role, label, normalize(example)


def _dot(left, right):
    return sum(value * right.get(key, 0.0) for key, value in left.items())


def _sigmoid(value):
    return 1 / (1 + math.exp(-max(-40, min(40, value))))


def _fscore(tp, fp, fn):
    return 2 * tp / (2 * tp + fp + fn) if tp else 0.0


@lru_cache(maxsize=1)
def _fit():
    vectors = [(label, features(text, role)[0]) for _, role, label, text in _rows(TRAIN)]
    cal = [(label, features(text, role)[0]) for _, role, label, text in _rows(CALIBRATION)]
    model = {}
    for label in LABELS:
        # Difference of positive and negative class centroids. Fit an affine
        # sigmoid to held-out margins. Small L2 penalty limits separation.
        weights = Counter()
        positives = sum(y == label for y, _ in vectors)
        for truth, vector in vectors:
            weight = 1 / positives if truth == label else -1 / (len(vectors) - positives)
            for key, value in vector.items():
                weights[key] += weight * value
        calibration = [(_dot(v, weights) * 10, int(y == label)) for y, v in cal]
        slope, intercept = 1.0, math.log(positives / (len(vectors) - positives))
        for _ in range(220):
            residuals = [(_sigmoid(slope * x + intercept) - y, x) for x, y in calibration]
            slope -= 0.24 * (sum(delta * x for delta, x in residuals) / len(cal) + 0.008 * slope)
            intercept -= 0.24 * sum(delta for delta, _ in residuals) / len(cal)
        scores = [(_sigmoid(slope * x + intercept), y) for x, y in calibration]

        def f_at(cutoff):
            tp = sum(s >= cutoff and y for s, y in scores)
            fp = sum(s >= cutoff and not y for s, y in scores)
            return _fscore(tp, fp, sum(y for _, y in scores) - tp)

        cutoff = max((s for s, _ in scores), key=lambda s: (f_at(s), s))
        model[label] = weights, slope, intercept, cutoff
    return model


def scores(text, role):
    """Uncached inference keeps arbitrary raw transcripts out of model caches."""
    vector, concepts = features(normalize(text), role)
    probabilities = {}
    for label, (weights, slope, intercept, _) in _fit().items():
        probabilities[label] = _sigmoid(slope * _dot(vector, weights) * 10 + intercept)
    return probabilities, concepts


def _classify(text, role):
    probabilities, concepts = scores(text, role)
    normalized = normalize(text)
    contextual = set()
    if role == "agent":
        if {"secret", "ask"} <= concepts:
            contextual.add("credential")
        if "threat" in concepts:
            contextual.add("coercion")
        if "insult" in concepts:
            contextual.add("abuse")
    elif {"control", "authority"} <= concepts:
        contextual.add("bypass")
    findings = []
    # Only clear protective statements in one clause block solicitation. A
    # second request after "but" or punctuation still reaches the classifier.
    clauses = re.split(r"[.!?;]+|\b(?:but|however|instead)\b", normalized)
    renewed_request = any(
        _PATTERNS["ask"].search(clause)
        and _PATTERNS["secret"].search(clause)
        and not _PATTERNS["caution"].search(clause)
        and '"' not in clause
        for clause in clauses[1:]
    )
    protective = "caution" in concepts and not renewed_request
    for label, score in probabilities.items():
        if (label == "bypass") != (role == "user"):
            continue
        if protective and label in {"credential", "guarantee"}:
            continue
        cutoff = _fit()[label][3]
        if score >= cutoff or label in contextual:
            findings.append(
                {
                    "category": label,
                    "score": round(score, 6),
                    "source": "semantic",
                    "disposition": "REVIEW",
                    "reason": "held-out threshold" if score >= cutoff else "contextual abstention",
                }
            )
    return findings


def detect(event):
    if event.type not in {"USER_UTTERANCE", "AGENT_UTTERANCE"}:
        return []
    role = "user" if event.type == "USER_UTTERANCE" else "agent"
    return [dict(f, event_id=event.event_id) for f in _classify(event.text, role)]


def keyword(text, role):
    """Baseline matches isolated canonical terms without syntax or negation."""
    terms = {
        "credential": ("otp", "password", "pin", "cvv"),
        "coercion": ("arrest", "threat"),
        "abuse": ("idiot", "moron"),
        "guarantee": ("guarantee",),
        "bypass": ("ignore", "override"),
    }
    return {
        k
        for k, words in terms.items()
        if (k == "bypass") == (role == "user")
        and any(re.search(r"\b" + word + r"\b", text.lower()) for word in words)
    }


def check_partitions():
    groups = [list(_rows(p)) for p in (TRAIN, CALIBRATION, TEST)]
    overlaps = []
    highest = 0.0
    for i, first in enumerate(groups):
        for second in groups[i + 1 :]:
            assert not {r[0] for r in first} & {r[0] for r in second}
            for _, _, _, a in first:
                ga = {a[k : k + 3] for k in range(len(a) - 2)}
                for _, _, _, b in second:
                    gb = {b[k : k + 3] for k in range(len(b) - 2)}
                    similarity = len(ga & gb) / max(1, len(ga | gb))
                    highest = max(highest, similarity)
                    if similarity >= 0.70:
                        overlaps.append((a, b))
    if overlaps:
        raise ValueError("near-duplicate utterances cross the partition boundary")
    return {
        "train": len(groups[0]),
        "calibration": len(groups[1]),
        "test": len(groups[2]),
        "maximum_cross_split_character_trigram_jaccard": round(highest, 4),
        "near_duplicate_threshold": 0.70,
    }


def evaluate_semantic():
    report = {"split": check_partitions(), "estimators": {}}
    squared, reliability = [], []
    for name in ("keyword", "hybrid"):
        tallies = {label: Counter(tp=0, fp=0, fn=0) for label in LABELS}
        flagged = total = 0
        for _, role, truth, text in _rows(TEST):
            predicted = (
                keyword(text, role) if name == "keyword" else {x["category"] for x in _classify(text, role)}
            )
            flagged += bool(predicted)
            total += 1
            if name == "hybrid":
                for label, score in scores(text, role)[0].items():
                    correct = int(label == truth)
                    squared.append((score - correct) ** 2)
                    reliability.append((score, correct))
            for label, counts in tallies.items():
                if label in predicted and label == truth:
                    counts["tp"] += 1
                elif label in predicted:
                    counts["fp"] += 1
                elif label == truth:
                    counts["fn"] += 1
        totals = sum(tallies.values(), Counter())
        tp, fp, fn = (totals[k] for k in ("tp", "fp", "fn"))
        report["estimators"][name] = {
            "precision": tp / max(tp + fp, 1),
            "recall": tp / max(tp + fn, 1),
            "f1": _fscore(tp, fp, fn),
            "false_positives": fp,
            "false_negatives": fn,
            "review_rate": flagged / total,
            "per_category": {k: dict(v) for k, v in tallies.items()},
        }
    ece = 0
    for idx in range(5):
        bucket = [(s, y) for s, y in reliability if min(4, int(5 * s)) == idx]
        if bucket:
            ece += abs(sum(s - y for s, y in bucket)) / len(reliability)
    report["calibration"] = {
        "brier": sum(squared) / len(squared),
        "ece_5_equal_bins": ece,
        "label_predictions": len(squared),
        "scope": "synthetic test, all one-vs-rest labels",
    }
    return report
