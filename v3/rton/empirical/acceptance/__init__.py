"""RTON Empirical Acceptance & Reconciliation Package (v3/rton/empirical/acceptance).

Strictly scoped to synthetic acceptance verification, cross-module acceptance
planning, and reconciliation of R07-B/C/D preparatory specifications with the
frozen RTON-toy.1.1 stack and R06-C supervisor reconciliation.

No eager imports of concurrent/moving R08-B/C modules.
No raw tracking data reads, network access, or real-match execution.
"""

__all__ = [
    "ACCEPTANCE_CONTRACT_VERSION",
    "ADDITIVE_PREFIX_SCHEMA_VERSION",
]

ACCEPTANCE_CONTRACT_VERSION = "rton.empirical.acceptance.v1"
ADDITIVE_PREFIX_SCHEMA_VERSION = "rton.empirical.prefix.v1"
