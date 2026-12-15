"""Demand planner: from several modules' option demands to the union the overnight run computes.

Each module declares its option demand as ``OptionKey``s (match, frame, holder, config hash) for the
moments it sampled (``R`` at t and at each lag with an attacking-team holder, for example). The
planner reports, per module and overall:

* ``requested``: the evaluations the modules would run if each ran alone without a cache, counted
  per (moment, lag) task as P6's own runner did;
* ``unique``: distinct keys after deduplication (within and across modules);
* ``cached``: unique keys already in the shared cache;
* ``to_compute``: what the run still has to compute, and the share of it each module triggers first
  (in queue order, so module 1 never waits for keys only module 2 needs).
"""
from __future__ import annotations

from typing import Dict, Iterable, List, Mapping, Optional, Sequence

from .cache import OptionCache
from .keys import OptionKey


def plan(demands: Mapping[str, Sequence[OptionKey]], cache: Optional[OptionCache] = None,
         order: Optional[Sequence[str]] = None) -> Dict[str, object]:
    """Union and savings for ``{module: [keys, one per task, duplicates allowed]}`` in queue ``order``."""
    order = list(order or demands)
    seen: set = set()
    per_module: Dict[str, Dict[str, object]] = {}
    schedule: List[OptionKey] = []
    for name in order:
        keys = list(demands[name])
        uniq = set(keys)
        new = sorted(uniq - seen)
        cached_new = [k for k in new if cache is not None and cache.has(k)]
        todo_new = [k for k in new if not (cache is not None and cache.has(k))]
        per_module[name] = {'requested': len(keys), 'unique': len(uniq), 'shared_with_earlier': len(uniq & seen),
                            'new': len(new), 'new_cached': len(cached_new), 'new_to_compute': len(todo_new)}
        schedule.extend(todo_new)
        seen |= uniq
    requested = sum(v['requested'] for v in per_module.values())
    cached = sum(v['new_cached'] for v in per_module.values())
    return {'order': order, 'per_module': per_module, 'requested': requested, 'unique': len(seen),
            'cached': cached, 'to_compute': len(schedule),
            'saved_by_dedup': requested - len(seen), 'saved_by_cache': cached,
            'schedule': schedule}


def by_match(keys: Iterable[OptionKey]) -> Dict[str, List[OptionKey]]:
    out: Dict[str, List[OptionKey]] = {}
    for k in keys:
        out.setdefault(k.match_id, []).append(k)
    return out


def summary_lines(p: Mapping[str, object], seconds_per_set: Optional[float] = None) -> List[str]:
    """Markdown table of a plan (optionally with wall-time hours at ``seconds_per_set``)."""
    def hrs(n):
        return '' if seconds_per_set is None else f' | {n * seconds_per_set / 3600:.1f} h'
    head = '| module | requested | unique | shared with earlier | new | new, cached | new, to compute' + (
        ' | wall time |' if seconds_per_set else ' |')
    lines = [head, '|' + ' --- |' * (8 if seconds_per_set else 7)]
    for name in p['order']:
        v = p['per_module'][name]
        lines.append(f"| {name} | {v['requested']:,} | {v['unique']:,} | {v['shared_with_earlier']:,} | {v['new']:,} | "
                     f"{v['new_cached']:,} | {v['new_to_compute']:,}{hrs(v['new_to_compute'])} |")
    lines.append(f"| **all** | {p['requested']:,} | {p['unique']:,} | | | {p['cached']:,} | "
                 f"{p['to_compute']:,}{hrs(p['to_compute'])} |")
    return lines
