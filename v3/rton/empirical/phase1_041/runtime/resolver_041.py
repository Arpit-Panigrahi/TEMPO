"""Lazy sibling READY_041.json verification, dynamic function resolution, and legacy R10-C adapters."""

from __future__ import annotations

import copy
import hashlib
import importlib
import inspect
import re
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional, Sequence, Tuple

from v3.rton.baselines.production_adapter import compare_production
from v3.rton.empirical.acceptance.provenance_039 import load_json_no_duplicate_keys
from v3.rton.empirical.phase1_041.runtime.policy_041 import REPO_ROOT
from v3.rton.empirical.scenarios.candidates_040 import (
    RANKING_SEED,
    build_candidates as legacy_build_candidates_040,
    digest as candidate_sha256_digest,
)
from v3.rton.integration.certified_v1_1 import evaluate_network

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$", re.ASCII)

SIBLING_SPECS: Dict[str, Dict[str, Any]] = {
    "evaluation": {
        "module": "v3.rton.empirical.phase1_041.evaluation.optimized_041",
        "attr": "evaluate_matched",
        "target_file": "v3/rton/empirical/phase1_041/evaluation/optimized_041.py",
        "required_params": ("plans", "worlds", "config", "max_pair_checks", "max_block_checks", "checkpoint", "emit"),
    },
    "candidates": {
        "module": "v3.rton.empirical.phase1_041.candidates.optimized_041",
        "attr": "build_candidates",
        "target_file": "v3/rton/empirical/phase1_041/candidates/optimized_041.py",
        "required_params": ("bundle", "max_candidates", "exclusion_sink", "rank_fn", "checkpoint"),
    },
}


class SiblingNotReadyError(RuntimeError):
    """Raised when a required sibling READY_041.json marker is absent or not READY."""

    def __init__(self, reason_code: str, detail: str) -> None:
        super().__init__(f"{reason_code}: {detail}")
        self.reason_code = reason_code
        self.detail = detail


class SiblingTamperError(RuntimeError):
    """Raised when a sibling READY_041.json or its hashed deliverables fail integrity verification."""

    def __init__(self, reason_code: str, detail: str) -> None:
        super().__init__(f"{reason_code}: {detail}")
        self.reason_code = reason_code
        self.detail = detail


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _extract_file_hash_map(ready_obj: Mapping[str, Any]) -> Dict[str, str]:
    raw_map = None
    for key in ("files_sha256", "owned_files_sha256", "files", "file_hashes", "hashes"):
        if key in ready_obj and isinstance(ready_obj[key], Mapping):
            raw_map = ready_obj[key]
            break
    if raw_map is None or not raw_map:
        raise SiblingTamperError(
            "SIBLING_READY_MISSING_HASH_MAP",
            "READY_041.json must contain a non-empty files SHA-256 mapping",
        )
    out: Dict[str, str] = {}
    for rel, val in raw_map.items():
        if type(rel) is not str or not rel.strip():
            raise SiblingTamperError("SIBLING_READY_INVALID_PATH", f"Invalid file path key: {rel!r}")
        if isinstance(val, Mapping):
            digest_val = val.get("sha256")
        else:
            digest_val = val
        if type(digest_val) is not str or not _HEX64_RE.fullmatch(digest_val):
            raise SiblingTamperError(
                "SIBLING_READY_INVALID_HASH",
                f"Invalid SHA-256 value for {rel!r}: {digest_val!r}",
            )
        out[rel] = digest_val
    return out


def verify_sibling_ready(
    sibling_name: str,
    *,
    repo_root: Path = REPO_ROOT,
    ready_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Verify sibling ``READY_041.json`` status == 'READY' and all declared file SHA-256 hashes."""
    if sibling_name not in SIBLING_SPECS:
        raise ValueError(f"Unknown sibling {sibling_name!r}")
    spec = SIBLING_SPECS[sibling_name]
    root = Path(repo_root).resolve()
    sibling_dir = (root / "v3" / "rton" / "empirical" / "phase1_041" / sibling_name).resolve()
    marker_path = Path(ready_path).resolve() if ready_path is not None else (sibling_dir / "READY_041.json")

    if not marker_path.is_file():
        raise SiblingNotReadyError(
            f"SIBLING_READY_MISSING:{sibling_name}",
            f"Missing sibling READY marker at {str(marker_path)!r}",
        )

    raw_bytes = marker_path.read_bytes()
    ready_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    try:
        ready_obj = load_json_no_duplicate_keys(raw_bytes.decode("utf-8"))
    except Exception as exc:
        raise SiblingTamperError(
            f"SIBLING_READY_CORRUPT:{sibling_name}",
            f"Failed to parse READY_041.json: {exc}",
        ) from exc

    if not isinstance(ready_obj, Mapping):
        raise SiblingTamperError(
            f"SIBLING_READY_CORRUPT:{sibling_name}",
            "READY_041.json root must be a JSON object",
        )

    status = ready_obj.get("status")
    if status != "READY":
        raise SiblingNotReadyError(
            f"SIBLING_NOT_READY:{sibling_name}:{status}",
            f"Sibling {sibling_name!r} READY_041.json status is {status!r}, expected 'READY'",
        )

    declared_hashes = _extract_file_hash_map(ready_obj)
    verified_files: Dict[str, str] = {}
    target_rel_posix = spec["target_file"]
    target_basename = Path(target_rel_posix).name
    target_verified = False

    for rel, expected_sha in declared_hashes.items():
        norm_rel = rel.replace("\\", "/")
        # Allow either repo-relative ("v3/rton/empirical/phase1_041/<sib>/...") or sibling-dir-relative
        if norm_rel.startswith("v3/"):
            candidate_path = (root / norm_rel).resolve()
        else:
            candidate_path = (sibling_dir / norm_rel).resolve()

        try:
            candidate_path.relative_to(sibling_dir)
        except ValueError as exc:
            raise SiblingTamperError(
                f"SIBLING_PATH_ESCAPE:{sibling_name}",
                f"Declared path {rel!r} escapes {str(sibling_dir)!r}",
            ) from exc

        if not candidate_path.is_file():
            raise SiblingTamperError(
                f"SIBLING_FILE_MISSING:{sibling_name}",
                f"Declared file {rel!r} missing at {str(candidate_path)!r}",
            )

        actual_sha = _sha256_file(candidate_path)
        if actual_sha != expected_sha:
            raise SiblingTamperError(
                f"SIBLING_HASH_MISMATCH:{sibling_name}",
                f"SHA-256 mismatch on {rel!r}: expected {expected_sha}, got {actual_sha}",
            )
        rel_from_root = candidate_path.relative_to(root).as_posix()
        verified_files[rel_from_root] = actual_sha
        if rel_from_root == target_rel_posix or candidate_path.name == target_basename:
            target_verified = True

    if not target_verified:
        raise SiblingTamperError(
            f"SIBLING_TARGET_NOT_HASHED:{sibling_name}",
            f"Target deliverable {target_rel_posix!r} missing from READY_041.json hash map",
        )

    return {
        "sibling": sibling_name,
        "status": status,
        "ready_path": str(marker_path),
        "ready_sha256": ready_sha256,
        "verified_files_sha256": verified_files,
        "target_file": target_rel_posix,
    }


def _resolve_verified_callable(
    sibling_name: str,
    *,
    repo_root: Path = REPO_ROOT,
    ready_path: Optional[Path] = None,
) -> Tuple[Callable[..., Any], Dict[str, Any]]:
    verification = verify_sibling_ready(sibling_name, repo_root=repo_root, ready_path=ready_path)
    spec = SIBLING_SPECS[sibling_name]
    mod = importlib.import_module(spec["module"])
    fn = getattr(mod, spec["attr"], None)
    if not callable(fn):
        raise SiblingTamperError(
            f"SIBLING_SYMBOL_MISSING:{sibling_name}",
            f"{spec['module']}:{spec['attr']} is missing or not callable",
        )
    sig = inspect.signature(fn)
    params = sig.parameters
    has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    if not has_var_kw:
        missing = [req for req in spec["required_params"] if req not in params]
        if missing:
            raise SiblingTamperError(
                f"SIBLING_SIGNATURE_MISMATCH:{sibling_name}",
                f"{spec['module']}:{spec['attr']} missing parameters {missing}",
            )
    return fn, verification


def resolve_optimized_evaluator(
    *,
    repo_root: Path = REPO_ROOT,
    ready_path: Optional[Path] = None,
) -> Tuple[Callable[..., Any], Dict[str, Any]]:
    """Lazily resolve A's ``evaluate_matched`` after READY_041.json hash verification."""
    return _resolve_verified_callable("evaluation", repo_root=repo_root, ready_path=ready_path)


def resolve_optimized_candidates_builder(
    *,
    repo_root: Path = REPO_ROOT,
    ready_path: Optional[Path] = None,
) -> Tuple[Callable[..., Any], Dict[str, Any]]:
    """Lazily resolve B's ``build_candidates`` after READY_041.json hash verification."""
    return _resolve_verified_callable("candidates", repo_root=repo_root, ready_path=ready_path)


def legacy_build_candidates_adapter(
    bundle: Mapping[str, Any],
    *,
    max_candidates: int = 64,
    exclusion_sink: Optional[Callable[[Dict[str, Any]], None]] = None,
    rank_fn: Optional[Callable[[str, str], str]] = None,
    checkpoint: Optional[Callable[..., None]] = None,
) -> Dict[str, Any]:
    """Legacy R10-C candidates_040 adapter honoring B's agreed interface for selftests/parity."""
    counter = 0

    def _wrapped_rank(ak: str, serial: str) -> str:
        nonlocal counter
        counter += 1
        if checkpoint is not None and (counter & 31) == 0:
            checkpoint(stage="stage3_candidates_rank", count=counter)
        if rank_fn is not None:
            return rank_fn(ak, serial)
        return candidate_sha256_digest(f"{RANKING_SEED}|{ak}|{serial}")

    def _wrapped_sink(rec: Dict[str, Any]) -> None:
        nonlocal counter
        counter += 1
        if checkpoint is not None and (counter & 127) == 0:
            checkpoint(stage="stage3_candidates_excl", count=counter)
        if exclusion_sink is not None:
            exclusion_sink(rec)

    if checkpoint is not None:
        checkpoint(stage="stage3_candidates_start")
    res = legacy_build_candidates_040(
        bundle,
        max_candidates=max_candidates,
        exclusion_sink=_wrapped_sink if (checkpoint is not None or exclusion_sink is not None) else None,
        rank_fn=_wrapped_rank,
    )
    if checkpoint is not None:
        checkpoint(stage="stage3_candidates_end")
    return res


def legacy_evaluate_matched_adapter(
    plans: Sequence[Mapping[str, Any]],
    worlds: Sequence[Mapping[str, Any]],
    config: Mapping[str, Any],
    *,
    max_pair_checks: Optional[int] = None,
    max_block_checks: Optional[int] = None,
    checkpoint: Optional[Callable[..., None]] = None,
    emit: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """Legacy R10-C certified_v1_1 + production_adapter matched runner honoring A's agreed interface."""
    cfg = copy.deepcopy(dict(config))
    if max_pair_checks is not None and max_pair_checks != cfg.get("max_pair_checks"):
        cfg["max_pair_checks"] = max(1, int(max_pair_checks))

    if checkpoint is not None:
        checkpoint(stage="stage5a_before_joint")
    joint = evaluate_network(
        copy.deepcopy(list(plans)),
        copy.deepcopy(list(worlds)),
        copy.deepcopy(cfg),
    )
    if emit is not None:
        for plan_row in joint["plans"]:
            pid = plan_row["id"]
            for pair in plan_row["pairs"]:
                emit(
                    {
                        "type": "pair_result",
                        "plan_id": pid,
                        "world_id": pair["world_id"],
                        "status": pair["status"],
                        "reason": pair.get("reason", ""),
                    }
                )
    if checkpoint is not None:
        checkpoint(stage="stage5b_before_baseline")
    baseline = compare_production(
        copy.deepcopy(list(plans)),
        copy.deepcopy(list(worlds)),
        copy.deepcopy(cfg),
        max_pair_checks=cfg["max_pair_checks"],
        max_block_checks=max_block_checks,
    )
    if emit is not None:
        for pid, brow in baseline["plans"].items():
            for wkey, wrec in brow["worlds"].items():
                wid = wkey[1] if isinstance(wkey, (tuple, list)) and len(wkey) >= 2 else str(wkey)
                for bi, blk in enumerate(wrec["blocks"]):
                    emit(
                        {
                            "type": "block_result",
                            "plan_id": pid,
                            "world_id": wid,
                            "block_index": bi,
                            "status": blk["status"],
                            "reason": blk.get("reason", ""),
                        }
                    )
    if checkpoint is not None:
        checkpoint(stage="stage5_after_baseline")
    return {
        "joint": joint,
        "baseline": baseline,
        "metrics": {
            "adapter": "legacy_r10c",
            "certified_pairs_checked": joint["pairs_checked"],
            "baseline_pairs_attempted": baseline["pairs_attempted"],
            "baseline_blocks_attempted": baseline["blocks_attempted"],
        },
    }


__all__ = [
    "SIBLING_SPECS",
    "SiblingNotReadyError",
    "SiblingTamperError",
    "legacy_build_candidates_adapter",
    "legacy_evaluate_matched_adapter",
    "resolve_optimized_candidates_builder",
    "resolve_optimized_evaluator",
    "verify_sibling_ready",
]
