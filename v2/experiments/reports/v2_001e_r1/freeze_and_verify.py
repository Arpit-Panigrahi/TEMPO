"""Pre-audit freeze of V2 source hashes & predeclared R1B/R1E criteria."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import platform
import sys

ROOT = Path(__file__).resolve().parents[4]
OUT = Path(__file__).resolve().parent / 'audit_criteria_and_frozen_hashes.json'


def sha256_file(p: Path) -> str:
    with p.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def main() -> None:
    src_hashes = {
        p.relative_to(ROOT).as_posix(): sha256_file(p)
        for p in sorted((ROOT / 'v2').rglob('*'))
        if p.is_file() and 'experiments' not in p.parts and p.suffix != '.pyc' and '__pycache__' not in p.parts
    }
    doc = {
        'frozen_at_ticket': 'V2-001E-R1',
        'machine': {
            'platform': platform.platform(),
            'python': sys.version.split()[0],
            'machine': platform.machine(),
        },
        'frozen_source_hashes': src_hashes,
        'predeclared_r1b_criteria': {
            'metrica_pitch_m_assumed': [105.0, 68.0],
            'idsse_pitch_m_documented': [105.0, 68.0],
            'pad_ratio_x': 0.045,
            'pad_ratio_y': 0.06,
            'max_center_error_css_px': 1.0,
            'max_jersey_label_offset_css_px': 2.0,
            'metrica_golden_source_keys': [
                [1, 1], [1, 101], [1, 617], [1, 1001], [1, 2289],
                [1, 48980], [1, 71268], [2, 71269], [2, 72135], [2, 145006],
            ],
            'idsse_golden_source_keys': [
                [1, 10000], [1, 10061], [1, 11008], [1, 15000], [1, 30000],
                [1, 80707], [2, 100000], [2, 100001], [2, 101001], [2, 175258],
            ],
            'min_flipped_per_provider': 2,
            'viewports_checked': ['1440x900@dpr1', '820x1180@dpr1', '640x720@dpr2'],
            'metrica_resolved_events_sample': ['row:2', 'row:35', 'row:893'],
            'metrica_unresolved_events_sample': ['row:1'],
            'idsse_resolved_events_sample': ['18226500000007', '18226500000017', '18226500000878', '18226500000905'],
            'idsse_unresolved_events_sample': ['18226500000006', '18226500000028'],
            'idsse_event_sync_tolerance_s': 0.02 + 1e-9,
        },
        'predeclared_r1e_criteria': {
            'manual_step_exact_delta': 1,
            'manual_step_max_skipped': 0,
            'realtime_1x_duration_s': 600.0,
            'realtime_1x_max_wall_error_pct': 1.0,
            'realtime_1x_max_skipped_source_transitions': 0,
            'realtime_1x_max_duplicate_renders': 0,
            'realtime_1x_max_buffering_pauses': 0,
            'realtime_half_2x_max_skipped_source_transitions': 0,
            'desktop_1280x720_transport_max_bottom_px': 720.0,
            'max_browser_chunk_count': 5,
            'max_browser_frame_count': 1000,
        },
    }
    OUT.write_text(json.dumps(doc, indent=2), encoding='utf-8')
    print('FROZEN_HASHES_AND_CRITERIA_WRITTEN:', len(src_hashes))


if __name__ == '__main__':
    main()
