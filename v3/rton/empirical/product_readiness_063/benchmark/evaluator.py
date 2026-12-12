"""Synthetic Stage B evaluation using the frozen TEMPO calibration and leakage harness."""

from collections import Counter
from decimal import Decimal
from itertools import groupby
from math import isfinite
from numbers import Real
from statistics import fmean

from tempo.causal.domino_eval import validate_match_splits, validate_non_overlapping_windows
from tempo.data.world_state import FeatureMode
from tempo.eval.predictive_causal import (
    assert_causal_training_provenance,
    compute_binary_probability_metrics,
    get_system_evaluation_readiness,
)

MIN_LEAD_SEC = 0.4
MAX_LEAD_SEC = 10.0
_UNAVAILABLE_LABEL_STATES = {"censored", "ambiguous", "unknown"}


def _number(value, lower, upper):
    return isinstance(value, Real) and not isinstance(value, bool) and isfinite(value) and lower <= value <= upper


def _identifier(value):
    return isinstance(value, str) and bool(value) and value == value.strip()


def probability_metrics(labels, scores):
    """Use frozen Brier, log loss and 10-bin ECE, and group AP by raw score."""
    labels, scores = list(labels), list(scores)
    if len(labels) != len(scores):
        raise ValueError("A score is required for every label")
    if any(not _number(label, 0, 1) or label not in (0, 1) for label in labels):
        raise ValueError("Probability evaluation requires explicit binary labels")
    if any(not _number(score, 0, 1) for score in scores):
        raise ValueError("Probability evaluation requires finite scores in [0, 1]")
    result = compute_binary_probability_metrics(labels, scores).model_dump()
    if result["available"]:
        result["average_precision"] = _grouped_ap(labels, scores)
    return result


def _grouped_ap(labels, scores):
    positives = sum(labels)
    ranked = sorted(zip(scores, labels), key=lambda row: row[0], reverse=True)
    seen = true_positives = 0
    ap = 0.0
    for _, group in groupby(ranked, key=lambda row: row[0]):
        members = list(group)
        new_positives = sum(label for _, label in members)
        seen += len(members)
        true_positives += new_positives
        ap += (new_positives / positives) * (true_positives / seen)
    return ap


def _window_index(windows, splits):
    if set(splits) != {"train", "validation", "test"} or any(
        not isinstance(ids, (list, tuple)) or not ids or any(not _identifier(mid) for mid in ids)
        or len(ids) != len(set(ids)) for ids in splits.values()
    ):
        raise ValueError("Supply nonempty, unique canonical match IDs for train, validation and test")
    validate_match_splits(splits)
    index = {}
    spans = []
    for row in windows:
        key, match, period = (row.get(field) for field in ("window_id", "match_id", "period"))
        start, end = row.get("start_sec"), row.get("end_sec")
        if not _identifier(key) or key in index or match not in splits["test"]:
            raise ValueError("Windows require unique canonical IDs and an assigned held-out match")
        if type(period) is not int or period < 1:
            raise ValueError("Window period must be a positive integer")
        if not _number(start, 0, float("inf")) or not _number(end, start, float("inf")) or start == end:
            raise ValueError("Window bounds must be finite, nonnegative and increasing")
        index[key] = row
        spans.append((match, period, start, end))
    validate_non_overlapping_windows(spans)
    return index


def _label(row):
    if "label" not in row:
        return None, "missing_label"
    label = row["label"]
    if label is None:
        return None, "null_label"
    if not isinstance(label, dict):
        raise ValueError("Label must be a mapping or null")
    state = label.get("state")
    if state is None:
        return None, "missing_label_state"
    if not isinstance(state, str):
        raise ValueError("Invalid label state")
    if state in _UNAVAILABLE_LABEL_STATES:
        return None, state
    if state != "observed":
        raise ValueError("Invalid label state")
    if label.get("source") != "synthetic_independent":
        return None, "nonindependent_label"
    if "has_shot" not in label:
        return None, "missing_outcome"
    outcome = label["has_shot"]
    if outcome is None:
        return None, "null_outcome"
    if type(outcome) is not bool:
        raise ValueError("Observed has_shot must be a boolean")
    event = label.get("event_sec")
    if outcome and event is None:
        return None, "missing_event_time"
    if outcome and not _number(event, row["start_sec"], row["end_sec"]):
        raise ValueError("Event timestamp falls outside its window")
    if not outcome and event is not None:
        raise ValueError("Negative windows cannot have a target event")
    return (int(outcome), event), None


def _prediction_index(rows, windows):
    index = {}
    for row in rows:
        key = row.get("window_id")
        if not _identifier(key) or key not in windows or key in index:
            raise ValueError("Predictions require a unique known window ID per model")
        score, alert = row.get("score"), row.get("alert_sec")
        window = windows[key]
        if type(row.get("abstained", False)) is not bool:
            raise ValueError("Abstention must be a boolean")
        if score is not None and not _number(score, 0, 1):
            raise ValueError("Probability must be finite and in [0, 1]")
        if alert is not None and not _number(alert, window["start_sec"], window["end_sec"]):
            raise ValueError("Alert timestamp falls outside its window")
        index[key] = row
    return index


def _prediction_exclusion(row):
    if row is None:
        return "missing_prediction"
    if row.get("abstained"):
        return "abstained"
    if row.get("score") is None:
        return "missing_score"
    if "alert_sec" not in row:
        return "missing_alert_state"
    return None


def _paired_windows(windows, predictions):
    labels, excluded_labels, excluded_pairs = {}, {}, {}
    for key, window in sorted(windows.items()):
        label, reason = _label(window)
        if reason:
            excluded_labels[key] = reason
            continue
        pair_reasons = {
            name: reason for name, index in predictions.items()
            if (reason := _prediction_exclusion(index.get(key))) is not None
        }
        if pair_reasons:
            excluded_pairs[key] = pair_reasons
        else:
            labels[key] = label
    return labels, excluded_labels, excluded_pairs


def _detection(labels, predictions, duration):
    matched = {}
    alerts = positives = 0
    for key, (outcome, event) in labels.items():
        alert = predictions[key]["alert_sec"]
        positives += outcome
        alerts += alert is not None
        if event is not None and alert is not None:
            lead = float(Decimal(str(float(event))) - Decimal(str(float(alert))))
            if MIN_LEAD_SEC <= lead <= MAX_LEAD_SEC:
                matched[key] = lead
    tp = len(matched)
    fp = alerts - tp
    fn = positives - tp
    return {
        "tp": tp, "fp": fp, "fn": fn,
        "tn": sum(not outcome and predictions[key]["alert_sec"] is None
                  for key, (outcome, _) in labels.items()),
        "precision": tp / alerts if alerts else None,
        "recall": tp / positives if positives else None,
        "false_alerts_per_90_min": fp * 5400 / duration if duration else None,
        "mean_lead_sec": fmean(matched.values()) if matched else None,
        "matched_leads_sec": matched,
    }


def evaluate(*, windows, candidate, baseline, splits, feature_mode, time_unit):
    """Compare two past-only predictors on a shared, preassigned synthetic holdout."""
    if not isinstance(feature_mode, FeatureMode):
        raise ValueError("Feature provenance must use the FeatureMode enum")
    assert_causal_training_provenance(feature_mode)
    if time_unit != "seconds":
        raise ValueError("Time unit must be seconds")
    windows = _window_index(windows, splits)
    predictions = {
        "candidate": _prediction_index(candidate, windows),
        "baseline": _prediction_index(baseline, windows),
    }
    labels, excluded_labels, excluded_pairs = _paired_windows(windows, predictions)
    duration = sum(windows[key]["end_sec"] - windows[key]["start_sec"] for key in labels)
    positive_count = sum(outcome for outcome, _ in labels.values())
    return {
        "scope": "synthetic_engineering_only",
        "empirical_validation_status": get_system_evaluation_readiness(1).empirical_validation_status,
        "model_registered": False,
        "cluster_ci_available": False,
        "time_unit": time_unit,
        "lead_bounds_sec": [MIN_LEAD_SEC, MAX_LEAD_SEC],
        "paired_window_ids": list(labels),
        "coverage": {
            "planned_windows": len(windows),
            "independently_labeled_windows": len(windows) - len(excluded_labels),
            "eligible_windows": len(labels),
            "eligible_positive_windows": positive_count,
            "eligible_negative_windows": len(labels) - positive_count,
            "eligible_matches": len({windows[key]["match_id"] for key in labels}),
            "planned_seconds": sum(row["end_sec"] - row["start_sec"] for row in windows.values()),
            "eligible_seconds": duration,
            "label_exclusions": dict(Counter(excluded_labels.values())),
            "label_exclusions_by_window": excluded_labels,
            "paired_exclusions": excluded_pairs,
        },
        **{
            name: {
                "probability": probability_metrics(
                    [outcome for outcome, _ in labels.values()], [index[key]["score"] for key in labels]
                ),
                "detection": _detection(labels, index, duration),
            }
            for name, index in predictions.items()
        },
    }


def synthetic_report():
    """Run the shared harness's logistic baseline and score aligned synthetic windows."""
    import numpy as np

    from tempo.eval.predictive_causal import EVAL_HARNESS_VERSION, fit_logistic_threat_baseline
    from v3.rton.empirical.product_readiness_061.evaluate_readiness import check_binary_split

    x_train = np.tile([[-2.0], [-1.0], [1.0], [2.0]], (2, 1))
    x_test = np.array([[-1.5], [-0.5], [0.5], [1.5]])
    y_train = (x_train[:, 0] > 0).astype(int)
    y_test = (x_test[:, 0] > 0).astype(int)
    train_ids, test_ids = ["train-a"] * 4 + ["train-b"] * 4, ["holdout"] * 4
    support = check_binary_split((x_train, y_train, train_ids), (x_test, y_test, test_ids))
    mode = FeatureMode.PAST_ONLY_CAUSAL
    fitted = fit_logistic_threat_baseline(
        X_train=x_train, y_train=y_train, train_match_ids=train_ids,
        X_test=x_test, y_test=y_test, test_match_ids=test_ids,
        feature_mode=mode, is_synthetic_pipeline_check=True,
    )
    if fitted.registered or not fitted.optimizer_converged or not fitted.finite_parameters:
        raise RuntimeError("Synthetic baseline fit failed or changed registration state")
    probabilities = 1 / (1 + np.exp(-np.clip(x_test @ fitted.weights + fitted.intercept, -30, 30)))
    windows, candidate, baseline = _fixture_rows(y_test, probabilities)
    report = evaluate(
        windows=windows, candidate=candidate, baseline=baseline,
        splits={"train": sorted(set(train_ids)), "validation": ["validation"], "test": sorted(set(test_ids))},
        feature_mode=mode, time_unit="seconds",
    )
    return {
        **report,
        "harness_version": EVAL_HARNESS_VERSION,
        "baseline_fit": {
            "model": "L2-regularized logistic regression", "support": support,
            "registered": fitted.registered, "optimizer_converged": fitted.optimizer_converged,
            "weights": fitted.weights, "intercept": fitted.intercept,
            "training_fit_metrics_legacy": fitted.train_fit_metrics.model_dump(exclude={"average_precision"}),
        },
    }


def _fixture_rows(y_test, probabilities):
    windows, candidate, baseline = [], [], []
    for index, (label, probability) in enumerate(zip(y_test, probabilities, strict=True)):
        start, key = 20 * index, str(index)
        windows.append({
            "window_id": key, "match_id": "holdout", "period": 1, "start_sec": start, "end_sec": start + 12,
            "label": {"state": "observed", "source": "synthetic_independent",
                      "has_shot": bool(label), "event_sec": start + 10 if label else None},
        })
        candidate_score = (0.2, 0.5, 0.5, 0.8)[index]
        candidate.append({"window_id": key, "score": candidate_score,
                          "alert_sec": start + 7 if candidate_score >= .5 else None})
        baseline.append({"window_id": key, "score": float(probability),
                         "alert_sec": start + 9 if probability >= .5 else None})
    return windows, candidate, baseline


if __name__ == "__main__":
    import json

    print(json.dumps(synthetic_report(), indent=2, sort_keys=True, allow_nan=False))
