"""
TEMPO Phase 09 Evaluation & Causal Estimand Package.

Separates spatial control, uncalibrated xT-like proximity proxy, calibrated shot
probability (blocked when multi-match data is insufficient), conditional xG (blocked),
formal causal intervention estimands, match-split leakage guards, and readiness gates.
"""

from tempo.eval.predictive_causal import (
    EVAL_HARNESS_VERSION,
    BinaryMetricsResult,
    CausalEstimandSpec,
    CausalSensitivityEvaluation,
    EmpiricalReadinessReport,
    NonCausalTrainingLeakageError,
    QuantityAssessment,
    assert_causal_training_provenance,
    build_scenario_estimand_report,
    compute_binary_probability_metrics,
    compute_xt_proximity_proxy,
    evaluate_quantities_snapshot,
    fit_logistic_threat_baseline,
    get_system_evaluation_readiness,
)
from tempo.eval.benchmark_stream import (
    BENCHMARK_STREAM_VERSION,
    BenchmarkInterval,
    BenchmarkLabelType,
    BenchmarkStreamConfig,
    FullMatchBenchmarkMetrics,
    FullMatchBenchmarkResult,
    evaluate_prospective_stream_matches,
)

__all__ = [
    "EVAL_HARNESS_VERSION",
    "BENCHMARK_STREAM_VERSION",
    "BenchmarkInterval",
    "BenchmarkLabelType",
    "BenchmarkStreamConfig",
    "BinaryMetricsResult",
    "CausalEstimandSpec",
    "CausalSensitivityEvaluation",
    "EmpiricalReadinessReport",
    "FullMatchBenchmarkMetrics",
    "FullMatchBenchmarkResult",
    "NonCausalTrainingLeakageError",
    "QuantityAssessment",
    "assert_causal_training_provenance",
    "build_scenario_estimand_report",
    "compute_binary_probability_metrics",
    "compute_xt_proximity_proxy",
    "evaluate_prospective_stream_matches",
    "evaluate_quantities_snapshot",
    "fit_logistic_threat_baseline",
    "get_system_evaluation_readiness",
]
