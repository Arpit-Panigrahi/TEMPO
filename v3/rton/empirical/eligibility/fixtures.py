"""Deterministic synthetic indexed fixture builder for R08-B tests and examples.

All fixtures created by this module carry ``source_kind="synthetic_fixture"``
and are restricted to paths inside ``v3/rton/empirical/eligibility/``.
"""

from __future__ import annotations

import hashlib
import json
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from v3.rton.empirical.eligibility.backend import OWNED_ELIGIBILITY_DIR, _ensure_owned_synthetic_path
from v3.rton.empirical.eligibility.rationals import format_canonical_rational, parse_exact_rational


def make_default_11v11_roster() -> List[Dict[str, str]]:
    """Return a clean deterministic 11v11 synthetic roster (22 players)."""
    roster: List[Dict[str, str]] = []
    for idx in range(1, 12):
        roster.append(
            {
                "player_id": f"home_{idx:02d}",
                "team_id": "home",
                "source_label": f"H{idx}",
                "jersey_number": str(idx),
            }
        )
    for idx in range(1, 12):
        roster.append(
            {
                "player_id": f"away_{idx:02d}",
                "team_id": "away",
                "source_label": f"A{idx}",
                "jersey_number": str(idx),
            }
        )
    return roster


def make_clean_synthetic_frame(
    *,
    period: int,
    source_frame_id: int,
    t_s: Fraction,
    roster: Sequence[Mapping[str, str]],
    on_pitch_value: Optional[bool] = None,
    ball_x: Fraction = Fraction(10, 1),
    ball_y: Fraction = Fraction(20, 1),
    ball_z: Optional[Fraction] = Fraction(1, 10),
    ball_z_valid: bool = True,
    ball_in_play: Optional[bool] = True,
    ball_observed: bool = True,
    ball_conflict: bool = False,
    holder_id: Optional[str] = "home_01",
    omitted_players: Sequence[str] = (),
    unobserved_players: Sequence[str] = (),
    extra_players: Optional[Mapping[str, Tuple[Fraction, Fraction]]] = None,
    player_overrides: Optional[Mapping[str, Tuple[Fraction, Fraction]]] = None,
) -> Dict[str, Any]:
    """Construct one canonical exact-rational synthetic frame dict."""
    players: Dict[str, Dict[str, Any]] = {}
    dt_offset = t_s  # deterministic gentle CV motion across frames

    for idx, desc in enumerate(roster):
        pid = desc["player_id"]
        if pid in omitted_players:
            continue
        if pid in unobserved_players:
            players[pid] = {"x_m": None, "y_m": None, "xy_valid": False, "on_pitch": on_pitch_value}
            continue
        if player_overrides and pid in player_overrides:
            px, py = player_overrides[pid]
        elif pid == holder_id:
            # Proximal to ball (0.2 m offset)
            px = ball_x - Fraction(1, 5)
            py = ball_y
        else:
            team_offset = Fraction(0, 1) if desc["team_id"] == "home" else Fraction(30, 1)
            px = Fraction(15, 1) + team_offset + Fraction(idx % 6, 1) * Fraction(4, 1) + dt_offset * Fraction(1, 2)
            py = Fraction(5, 1) + Fraction((idx // 6) + 1, 1) * Fraction(8, 1)
        players[pid] = {
            "x_m": format_canonical_rational(px),
            "y_m": format_canonical_rational(py),
            "xy_valid": True,
            "on_pitch": on_pitch_value,
        }

    if extra_players:
        for pid, (px, py) in extra_players.items():
            players[pid] = {
                "x_m": format_canonical_rational(px),
                "y_m": format_canonical_rational(py),
                "xy_valid": True,
                "on_pitch": on_pitch_value,
            }

    ball_dict = {
        "x_m": format_canonical_rational(ball_x) if (ball_observed and not ball_conflict) else None,
        "y_m": format_canonical_rational(ball_y) if (ball_observed and not ball_conflict) else None,
        "xy_valid": bool(ball_observed and not ball_conflict),
        "z_m": format_canonical_rational(ball_z) if (ball_z_valid and ball_z is not None and ball_observed and not ball_conflict) else None,
        "z_valid": bool(ball_z_valid and ball_z is not None and ball_observed and not ball_conflict),
        "in_play": ball_in_play,
        "conflict": ball_conflict,
    }

    return {
        "period": period,
        "source_frame_id": source_frame_id,
        "t_s": format_canonical_rational(t_s),
        "row_present": {"home": True, "away": True},
        "ball": ball_dict,
        "players": players,
    }


def write_synthetic_indexed_fixture(
    *,
    output_dir: Path,
    fixture_name: str,
    match_id: str,
    provider: str,
    pitch_status: str,
    pitch_dimensions_m: Tuple[Fraction, Fraction] = (Fraction(105, 1), Fraction(68, 1)),
    roster: Optional[Sequence[Mapping[str, str]]] = None,
    frames: Sequence[Mapping[str, Any]] = (),
    future_sentinel_frames: Sequence[Mapping[str, Any]] = (),
    future_sentinel_raw_bytes: Optional[bytes] = None,
    events_payload: Optional[Sequence[Mapping[str, Any]]] = None,
    allowed_roots: Optional[Sequence[Path]] = None,
) -> Path:
    """Write ``<fixture_name>.index.json`` and ``<fixture_name>.frames.ndjson`` safely inside owned dir."""
    roots = tuple(allowed_roots) if allowed_roots is not None else (OWNED_ELIGIBILITY_DIR,)
    out_dir = _ensure_owned_synthetic_path(Path(output_dir), roots)
    out_dir.mkdir(parents=True, exist_ok=True)

    roster_list = list(roster) if roster is not None else make_default_11v11_roster()
    frames_path = out_dir / f"{fixture_name}.frames.ndjson"
    index_path = out_dir / f"{fixture_name}.index.json"

    frames_index: List[Dict[str, Any]] = []
    offset = 0
    buf = bytearray()

    for fr in frames:
        line_bytes = (json.dumps(fr, separators=(",", ":"), sort_keys=True) + "\n").encode("utf-8")
        t_q = parse_exact_rational(fr["t_s"], name="frame.t_s")
        frames_index.append(
            {
                "period": int(fr["period"]),
                "source_frame_id": int(fr["source_frame_id"]),
                "t_s": format_canonical_rational(t_q),
                "byte_offset": offset,
                "byte_length": len(line_bytes),
            }
        )
        buf.extend(line_bytes)
        offset += len(line_bytes)

    future_start = offset
    for fr in future_sentinel_frames:
        line_bytes = (json.dumps(fr, separators=(",", ":"), sort_keys=True) + "\n").encode("utf-8")
        t_q = parse_exact_rational(fr["t_s"], name="future_frame.t_s")
        frames_index.append(
            {
                "period": int(fr["period"]),
                "source_frame_id": int(fr["source_frame_id"]),
                "t_s": format_canonical_rational(t_q),
                "byte_offset": offset,
                "byte_length": len(line_bytes),
            }
        )
        buf.extend(line_bytes)
        offset += len(line_bytes)
    if future_sentinel_raw_bytes:
        buf.extend(future_sentinel_raw_bytes)
        offset += len(future_sentinel_raw_bytes)
    future_end = offset

    events_start = offset
    if events_payload is not None:
        ev_bytes = (json.dumps({"events_canary": list(events_payload)}, separators=(",", ":")) + "\n").encode("utf-8")
        buf.extend(ev_bytes)
        offset += len(ev_bytes)
    events_end = offset

    frames_path.write_bytes(bytes(buf))
    fp_hex = hashlib.sha256(f"synthetic|{match_id}|{provider}".encode("utf-8")).hexdigest()
    raw_sha_pairs = [
        [f"{fixture_name}_home.synthetic", hashlib.sha256(b"synth_home").hexdigest()],
        [f"{fixture_name}_away.synthetic", hashlib.sha256(b"synth_away").hexdigest()],
        [f"{fixture_name}_events.synthetic", hashlib.sha256(b"synth_events").hexdigest()],
    ]

    index_obj = {
        "schema_version": "rton.synthetic_indexed_fixture.v1",
        "source_kind": "synthetic_fixture",
        "frames_file": frames_path.name,
        "provenance": {
            "contract_version": "v2-001b.1",
            "source_kind": "synthetic_fixture",
            "provider": provider,
            "match_id": match_id,
            "raw_sha256": raw_sha_pairs,
            "match_fingerprint_sha256": fp_hex,
            "official_checksum_verified": False,
            "license_status": "synthetic_fixture_internal_only",
            "pitch_status": pitch_status,
            "pitch_dimensions_m": [
                format_canonical_rational(pitch_dimensions_m[0]),
                format_canonical_rational(pitch_dimensions_m[1]),
            ],
            "source_convention": "synthetic_lower_left_metres",
            "cache_key": None,
            "impl_digest": None,
            "config_digest": None,
            "read_backend": "bounded_indexed_sidecar_slice",
        },
        "roster": roster_list,
        "frames_index": frames_index,
        "future_sentinel_byte_range": [future_start, future_end],
        "events_byte_range": [events_start, events_end],
    }
    index_path.write_text(json.dumps(index_obj, indent=2, sort_keys=True), encoding="utf-8")
    return index_path
