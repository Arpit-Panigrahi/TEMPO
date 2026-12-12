"""Phase 1 (R11 / 041) additive evaluation optimization and parity package."""

from v3.rton.empirical.phase1_041.evaluation.optimized_041 import (
    BASELINE_RAW_SCHEMA_TYPE,
    EVALUATION_SCHEMA_VERSION,
    JOINT_RAW_SCHEMA_TYPE,
    evaluate_matched,
    normalize_for_parity,
    reconstruct_partial_results,
)

__all__ = [
    "BASELINE_RAW_SCHEMA_TYPE",
    "EVALUATION_SCHEMA_VERSION",
    "JOINT_RAW_SCHEMA_TYPE",
    "evaluate_matched",
    "normalize_for_parity",
    "reconstruct_partial_results",
]
