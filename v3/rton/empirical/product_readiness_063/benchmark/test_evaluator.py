"""Analytically specified tests for the synthetic Stage B evaluator."""

from copy import deepcopy
import math

import pytest

from tempo.causal.domino_eval import MatchSplitLeakageError
from tempo.data.world_state import FeatureMode
from tempo.eval.predictive_causal import NonCausalTrainingLeakageError
from v3.rton.empirical.product_readiness_063.benchmark import evaluator


def window(index=0, **changes):
    return {
        "window_id": str(index), "match_id": "holdout", "period": 1,
        "start_sec": 20 * index, "end_sec": 20 * index + 12,
        "label": {"state": "observed", "has_shot": True, "event_sec": 20 * index + 10,
                  "source": "synthetic_independent"},
        **changes,
    }


def prediction(index=0, score=.5, alert=9, **changes):
    return {"window_id": str(index), "score": score, "alert_sec": alert, **changes}


def evaluate(windows, candidate, baseline=None, **changes):
    return evaluator.evaluate(
        windows=windows, candidate=candidate, baseline=candidate if baseline is None else baseline,
        splits={"train": ["train"], "validation": ["validation"], "test": ["holdout"]},
        feature_mode=FeatureMode.PAST_ONLY_CAUSAL, time_unit="seconds", **changes,
    )


def negative(index):
    return window(index, label={"state": "observed", "has_shot": False, "source": "synthetic_independent"})


@pytest.mark.parametrize("order", ([0, 1, 2, 3], [1, 0, 3, 2]))
def test_grouped_ap_and_calibration(order):
    labels = [1, 0, 1, 0]
    scores = [.8, .8, .5, .1]
    result = evaluator.probability_metrics([labels[i] for i in order], [scores[i] for i in order])
    assert result["average_precision"] == pytest.approx((.5 + 2/3)/2)
    assert result["brier_score"] == pytest.approx(.235)
    assert result["log_loss"] == pytest.approx(-sum(math.log(x) for x in [.8,.2,.5,.9])/4, abs=1e-6)
    assert result["ece_calibration"] == pytest.approx(.3)


def test_probability_availability_and_strict_inputs():
    assert evaluator.probability_metrics([], [])["sample_count"] == 0
    single = evaluator.probability_metrics([1], [1.0])
    assert single["average_precision"] is None
    assert single["ece_calibration"] is None
    assert single["brier_score"] == 0
    for labels, scores in [([None], [.5]), ([1], [None]), ([.5], [.5]), ([True], [.5]),
                           ([1], [True]), ([1], [1.1]), ([1], [float("nan")]), ([1], [])]:
        with pytest.raises(ValueError):
            evaluator.probability_metrics(labels, scores)


def test_measured_lead_and_window_denominators():
    windows = [window(), negative(1)]
    candidate = [prediction(alert=7), prediction(1, alert=26)]
    baseline = [prediction(alert=9), prediction(1, alert=None)]
    report = evaluate(windows, candidate, baseline)
    assert report["empirical_validation_status"] == "BLOCKED_SINGLE_EMPIRICAL_MATCH"
    assert report["model_registered"] is False
    assert report["coverage"]["eligible_seconds"] == 24
    assert report["paired_window_ids"] == ["0", "1"]
    assert report["candidate"]["detection"] == {
        "tp": 1, "fp": 1, "fn": 0, "tn": 0, "precision": .5, "recall": 1.0,
        "false_alerts_per_90_min": 225.0, "mean_lead_sec": 3.0, "matched_leads_sec": {"0": 3.0},
    }
    assert report["baseline"]["detection"]["mean_lead_sec"] == 1.0
    assert report["baseline"]["detection"]["tn"] == 1
    assert report["candidate"]["probability"]["average_precision"] == .5


def test_censoring_unknown_and_paired_abstention():
    labels = [
        None, {"state": "censored"}, {"state": "ambiguous"},
        {"state": "observed", "source": "synthetic_independent"},
        {"state": "observed", "source": "synthetic_independent", "has_shot": None},
        {"state": "observed", "source": "heuristic", "has_shot": False},
        {"state": "observed", "source": "synthetic_independent", "has_shot": True, "event_sec": None},
        {"state": "unknown"},
    ]
    windows = [window(index, label=label) for index, label in enumerate(labels)]
    del windows[0]["label"]
    windows += [window(8, label=None), window(9), negative(10), window(11), negative(12),
                window(13, label={})]
    candidate = [prediction(index, alert=None) for index in range(len(windows))]
    baseline = deepcopy(candidate[:12] + candidate[13:])
    candidate[9]["score"] = None
    del baseline[10]["alert_sec"]
    candidate[11]["abstained"] = True
    report = evaluate(windows, candidate, baseline)
    assert report["paired_window_ids"] == []
    assert report["coverage"]["eligible_seconds"] == 0
    assert report["coverage"]["label_exclusions"] == {
        "missing_label": 1, "null_label": 1, "missing_label_state": 1, "censored": 1, "ambiguous": 1,
        "missing_outcome": 1, "null_outcome": 1, "nonindependent_label": 1,
        "missing_event_time": 1, "unknown": 1,
    }
    assert report["coverage"]["paired_exclusions"] == {
        "9": {"candidate": "missing_score"},
        "10": {"baseline": "missing_alert_state"},
        "11": {"candidate": "abstained"},
        "12": {"baseline": "missing_prediction"},
    }
    assert all(report["candidate"]["detection"][x] is None for x in
               ("mean_lead_sec", "precision", "recall", "false_alerts_per_90_min"))


def test_late_or_outside_lead_never_matches_and_no_alert_is_valid():
    data = [window(), window(1), negative(2)]
    all_predictions = [prediction(alert=11), prediction(1, alert=None), prediction(2, alert=None)]
    detection = evaluate(data, all_predictions)["candidate"]["detection"]
    assert (detection["tp"], detection["fp"], detection["fn"], detection["tn"]) == (0, 1, 2, 1)
    assert detection["mean_lead_sec"] is None


def test_inclusive_measured_lead_bounds():
    data = [window(), window(1), window(2), window(3)]
    alerts = [9.6, 20, 49.600001, 70]
    detection = evaluate(data, [prediction(i, alert=alert) for i, alert in enumerate(alerts)])["candidate"]["detection"]
    assert detection["matched_leads_sec"] == {"0": .4, "1": 10.0}
    assert detection["mean_lead_sec"] == 5.2
    assert detection["fp"] == detection["fn"] == 2


def test_guard_rails():
    options = dict(windows=[window()], candidate=[prediction()], baseline=[prediction()],
                   splits={"train": ["train"], "validation": ["validation"], "test": ["holdout"]},
                   feature_mode=FeatureMode.PAST_ONLY_CAUSAL, time_unit="seconds")
    bad_options = [
        ({"time_unit": "frames"}, ValueError),
        ({"feature_mode": "RETROSPECTIVE"}, ValueError),
        ({"feature_mode": FeatureMode.RETROSPECTIVE_CENTERED}, NonCausalTrainingLeakageError),
        ({"splits": {"train": ["holdout"], "validation": ["validation"], "test": ["holdout"]}},
         MatchSplitLeakageError),
        ({"splits": {"train": ["train"], "test": ["holdout"]}}, ValueError),
        ({"splits": {"train": ["train"], "validation": [" "], "test": ["holdout"]}}, ValueError),
        ({"windows": [window(match_id="train")]}, ValueError),
        ({"windows": [window(), window()]}, ValueError),
        ({"windows": [window(), window(1, start_sec=11)]}, MatchSplitLeakageError),
        ({"windows": [window(end_sec=0)]}, ValueError),
        ({"windows": [window(period=True)]}, ValueError),
        ({"windows": [window(start_sec=math.inf)]}, ValueError),
        ({"windows": [window(label={"state": "other"})]}, ValueError),
        ({"windows": [window(label="observed")]}, ValueError),
        ({"windows": [window(label={"state": []})]}, ValueError),
        ({"windows": [window(label={"state": "observed", "source": "synthetic_independent",
                                    "has_shot": 1})]}, ValueError),
        ({"windows": [window(label={"state": "observed", "source": "synthetic_independent",
                                    "has_shot": False, "event_sec": 5})]}, ValueError),
        ({"windows": [window(label={"state": "observed", "source": "synthetic_independent",
                                    "has_shot": True, "event_sec": 13})]}, ValueError),
        ({"candidate": [prediction(), prediction()]}, ValueError),
        ({"candidate": [prediction(1)]}, ValueError),
        ({"candidate": [prediction(alert=15)]}, ValueError),
        ({"candidate": [prediction(score=5)]}, ValueError),
        ({"candidate": [prediction(abstained="yes")]}, ValueError),
    ]
    for changes, error in bad_options:
        with pytest.raises(error):
            evaluator.evaluate(**(options | changes))


def test_train_only_baseline_fit():
    report = evaluator.synthetic_report()
    assert report == evaluator.synthetic_report()
    assert report["baseline_fit"]["registered"] is False
    assert report["baseline_fit"]["optimizer_converged"] is True
    assert report["baseline_fit"]["support"] == {"train_matches": 2, "test_matches": 1}
    assert report["paired_window_ids"] == ["0", "1", "2", "3"]
    assert report["candidate"]["probability"]["sample_count"] == report["baseline"]["probability"]["sample_count"] == 4
