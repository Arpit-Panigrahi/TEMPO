"""Load every available real match into the canonical V2 world state and build pass tables (P2).

    python -m v2.data.matches summary                   # all matches present in TEMPO_DATA_DIR
    python -m v2.data.matches summary --match metrica_game_2
    python -m v2.data.matches export --out <dir>        # one CSV pass table per match

Matches whose files are absent are reported as ``missing``; run ``scripts/get_data.py``.
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import sys
import time
from typing import Dict, Iterable, List, Optional, Tuple

from v2.data import passes as P
from v2.data.sources import MATCHES, MatchSource, data_dir, get_source, verify_inputs


def load(source: MatchSource, base: Optional[Path] = None, verify: bool = True):
    """Load one match with the existing V2 provider adapter for its format.

    With ``verify`` (the default), every raw file is hashed and checked against
    data/checksums.json before any parser sees it.
    """
    if verify:
        verify_inputs(source, base)
    d = source.directory(base)
    if source.provider == 'idsse':
        from v2.data.providers.idsse import load_match
        return load_match(d, match_id=source.match_id)
    if source.provider == 'metrica_csv':
        from v2.data.providers.metrica import load_match
        return load_match(d, match_id=source.match_id, game=source.game)
    if source.provider == 'metrica_epts':
        from v2.data.providers.metrica_epts import load_match
        return load_match(d, match_id=source.match_id, game=source.game)
    raise ValueError(f'unsupported provider {source.provider!r}')


def candidates(source: MatchSource, match, base: Optional[Path] = None,
               tolerance_s: float = P.DEFAULT_TOLERANCE_S) -> List[P.PassCandidate]:
    if source.provider == 'idsse':
        from v2.data.providers.idsse import discover_idsse_files, parse_match_information
        info = parse_match_information(discover_idsse_files(source.directory(base), source.match_id).match_info)
        return P.idsse_candidates(match, {'home': info['home_team_id'], 'away': info['away_team_id']},
                                  tolerance_s)
    if source.provider == 'metrica_csv':
        return P.metrica_candidates(match)
    if source.provider == 'metrica_epts':
        from v2.data.providers.metrica_epts import epts_csv_fields
        home = match.provenance['home_team_id']
        return P.metrica_candidates(match, lambda ev: epts_csv_fields(ev, home))
    raise ValueError(f'unsupported provider {source.provider!r}')


def pass_table(source: MatchSource, base: Optional[Path] = None,
               tolerance_s: float = P.DEFAULT_TOLERANCE_S) -> Tuple[object, Tuple[P.PassRow, ...]]:
    match = load(source, base)
    return match, P.build_pass_table(match, candidates(source, match, base, tolerance_s), tolerance_s)


def direction_check(match) -> Optional[bool]:
    """Whether period-start inference agrees with provider-declared directions (None if none)."""
    declared = {k: v for k, v in match.directions.items() if v != 'unknown'}
    if not declared:
        return None
    stripped = type('M', (), {'players': match.players, 'keys': match.keys, 'valid': match.valid,
                              'xy': match.xy, 'directions': {}})
    inferred = P.infer_directions(stripped)
    return all(inferred.get(k, ('unknown',))[0] == v for k, v in declared.items())


def summarize_match(source: MatchSource, base: Optional[Path], tolerance_s: float) -> Dict[str, object]:
    t0 = time.time()
    match, rows = pass_table(source, base, tolerance_s)
    s = P.summarize(rows)
    s.update({'match_id': source.match_id, 'provider': source.provider, 'label': source.label,
              'frames': len(match.keys), 'periods': sorted({k[0] for k in match.keys}),
              'events': len(match.events), 'direction_check': direction_check(match),
              'load_s': round(time.time() - t0, 1), 'status': 'loaded'})
    return s


def _fmt(x, nd=1):
    return '-' if x is None else (f'{x:.{nd}f}' if isinstance(x, float) else str(x))


def print_table(results: Iterable[Dict[str, object]], out=sys.stdout) -> None:
    head = ('match_id', 'frames', 'passes', 'complete', 'incomplete', 'unknown', 'exact',
            'nearest', 'failed', 'fail_rate', 'end_fail', 'ball_d_med_m')
    print(' | '.join(head), file=out)
    print(' | '.join('-' * len(h) for h in head), file=out)
    tot = {k: 0 for k in ('frames', 'passes', 'complete', 'incomplete', 'unknown', 'failed')}
    for r in results:
        if r['status'] != 'loaded':
            print(f"{r['match_id']} | {r['status']}: {r.get('detail', '')}", file=out)
            continue
        sync = r['sync']
        print(' | '.join(str(x) for x in (
            r['match_id'], r['frames'], r['passes'], r['complete'], r['incomplete'], r['unknown'],
            sync['exact'], sync['nearest_within_tolerance'], sync['failed'],
            f"{100 * r['sync_failure_rate']:.2f}%", r['end_sync_failed'],
            _fmt(r['median_release_ball_dist_m']))), file=out)
        for k in tot:
            tot[k] += r[k] if k != 'failed' else sync['failed']
    if tot['passes']:
        print(f"TOTAL | {tot['frames']} | {tot['passes']} | {tot['complete']} | {tot['incomplete']} | "
              f"{tot['unknown']} | | | {tot['failed']} | {100 * tot['failed'] / tot['passes']:.2f}% | |", file=out)


def _select(ids: Optional[List[str]]) -> List[MatchSource]:
    return [get_source(i) for i in ids] if ids else list(MATCHES)


def cmd_summary(args) -> int:
    base = data_dir()
    print(f'TEMPO_DATA_DIR = {base}  (sync tolerance {args.tolerance} s, exact {P.EXACT_TOLERANCE_S} s)')
    results = []
    for src in _select(args.match):
        if not src.present(base):
            results.append({'match_id': src.match_id, 'status': 'missing',
                            'detail': 'run python scripts/get_data.py'})
        else:
            try:
                results.append(summarize_match(src, base, args.tolerance))
            except Exception as exc:  # report every match, then fail
                results.append({'match_id': src.match_id, 'status': 'error', 'detail': repr(exc)})
        r = results[-1]
        print(f"  {r['match_id']}: {r['status']}"
              + (f" ({r['load_s']} s)" if r['status'] == 'loaded' else f" - {r.get('detail')}"),
              file=sys.stderr, flush=True)
    print_table(results)
    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=2, default=str), encoding='utf-8')
    return 0 if any(r['status'] == 'loaded' for r in results) and not any(r['status'] == 'error' for r in results) else 1


def write_csv(rows: Iterable[P.PassRow], path: Path) -> None:
    dicts = P.rows_as_dicts(rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    cols = list(P.PassRow.__dataclass_fields__)
    with path.open('w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for d in dicts:
            w.writerow({k: ('' if v is None else (';'.join(f'{x:.3f}' for x in v) if isinstance(v, tuple) else v))
                        for k, v in d.items()})


def cmd_export(args) -> int:
    base = data_dir()
    out = Path(args.out) if args.out else base / 'derived' / 'passes'
    code = 0
    for src in _select(args.match):
        if not src.present(base):
            print(f'{src.match_id}: missing')
            code = 1
            continue
        _, rows = pass_table(src, base, args.tolerance)
        write_csv(rows, out / f'{src.match_id}_passes.csv')
        print(f'{src.match_id}: {len(rows)} passes -> {out / (src.match_id + "_passes.csv")}')
    return code


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog='python -m v2.data.matches', description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    for name in ('summary', 'export'):
        sp = sub.add_parser(name)
        sp.add_argument('--match', action='append', choices=[m.match_id for m in MATCHES],
                        metavar='MATCH_ID', help='match id (repeatable); default all. One of: '
                        + ', '.join(m.match_id for m in MATCHES))
        sp.add_argument('--tolerance', type=float, default=P.DEFAULT_TOLERANCE_S,
                        help=f'sync tolerance in seconds (default {P.DEFAULT_TOLERANCE_S})')
        if name == 'summary':
            sp.add_argument('--json', help='also write per-match results to this JSON file')
        else:
            sp.add_argument('--out', help='output directory (default TEMPO_DATA_DIR/derived/passes)')
    args = ap.parse_args(argv)
    return cmd_summary(args) if args.cmd == 'summary' else cmd_export(args)


if __name__ == '__main__':
    sys.exit(main())
