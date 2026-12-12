"""TEMPO R10-C synthetic-only end-to-end pipeline composition (exclusive pipeline_040)."""

from v3.rton.empirical.pipeline_040.fixtures_040 import (
    OWNED_PIPELINE_DIR,
    build_empty_candidate_11v11_npz_fixture,
    build_joint_vs_relaxed_witness_11v11_npz_fixture,
    build_reachable_11v11_npz_fixture,
)
from v3.rton.empirical.pipeline_040.metrics_040 import (
    PILOT_CEILINGS,
    PipelineResourceCapExceeded,
    ResourceLimits,
    check_resource_caps,
    measure_process_memory,
)
from v3.rton.empirical.pipeline_040.pipeline_040 import (
    PILOT_DEFAULT_HORIZONS,
    PIPELINE_SCHEMA_VERSION,
    REPORT_SCHEMA_VERSION,
    AnchorSpec,
    SyntheticApprovalContext,
    build_pipeline_report,
    format_markdown_report,
    run_anchor_horizon,
    run_synthetic_pilot,
)
from v3.rton.empirical.pipeline_040.translation_040 import (
    WORLD_PROVENANCE_TRANSLATION_SCHEMA_VERSION,
    WorldProvenanceTranslationError,
    translate_world_bundle_for_provenance_039,
    verify_prefix_digest_compatibility,
)

__all__ = [
    "AnchorSpec",
    "OWNED_PIPELINE_DIR",
    "PILOT_CEILINGS",
    "PILOT_DEFAULT_HORIZONS",
    "PIPELINE_SCHEMA_VERSION",
    "PipelineResourceCapExceeded",
    "REPORT_SCHEMA_VERSION",
    "ResourceLimits",
    "SyntheticApprovalContext",
    "WORLD_PROVENANCE_TRANSLATION_SCHEMA_VERSION",
    "WorldProvenanceTranslationError",
    "build_empty_candidate_11v11_npz_fixture",
    "build_joint_vs_relaxed_witness_11v11_npz_fixture",
    "build_pipeline_report",
    "build_reachable_11v11_npz_fixture",
    "check_resource_caps",
    "format_markdown_report",
    "measure_process_memory",
    "run_anchor_horizon",
    "run_synthetic_pilot",
    "translate_world_bundle_for_provenance_039",
    "verify_prefix_digest_compatibility",
]
