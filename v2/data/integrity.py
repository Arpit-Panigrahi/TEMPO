"""Independent checks on a possibly malformed object; no contract-validator imports."""
import numpy as np


def check_columns(m, sources, labels):
    keys = tuple(sorted(set(sources[0]) | set(sources[1])))
    n, players = len(keys), sum(len(x) for x in labels)
    specs = {'xy': ((n,players+1,2),'f'), 'velocity': ((n,players+1,2),'f'),
             'valid': ((n,players+1),'b'), 'velocity_valid': ((n,players+1),'b'),
             'row_present': ((n,2),'b'), 'source_timestamps': ((n,2),'f'),
             'timestamps': ((n,),'f'), 'ball_conflict': ((n,),'b'),
             'on_pitch': ((n,players),'i')}
    failures = []
    if tuple(m.keys) != keys:
        failures.append('raw/canonical key identity or order')
    for name,(shape,kind) in specs.items():
        a = getattr(m,name,None)
        if not isinstance(a,np.ndarray) or a.shape != shape or a.dtype.kind != kind:
            failures.append(f'{name}: shape/dtype')
    if failures:
        return failures
    for name,mask in [('xy',m.valid),('velocity',m.velocity_valid)]:
        a = getattr(m,name)
        if not np.isfinite(a[mask]).all() or not np.isnan(a[~mask]).all():
            failures.append(f'{name}: finite observed / missing invalid invariant')
    if len(m.players) != players:
        failures.append('roster shape')
    for i,key in enumerate(keys):
        present = [key in s for s in sources]
        clocks = [s[key][0] if key in s else np.nan for s in sources]
        masks = [(s[key][1][:-1] if key in s else (False,)*len(labels[j])) for j,s in enumerate(sources)]
        if not np.array_equal(m.row_present[i],present) or not np.array_equal(m.source_timestamps[i],clocks,equal_nan=True):
            failures.append('source presence/clock identity')
            break
        expected_time = clocks[0] if present[0] else clocks[1]
        if not np.isfinite(m.timestamps[i]) or abs(m.timestamps[i]-expected_time) > 1e-6:
            failures.append('canonical clock identity')
            break
        if tuple(m.valid[i,:-1]) != tuple(masks[0])+tuple(masks[1]):
            failures.append('raw/canonical player masks')
            break
    expected_vm = np.zeros_like(m.valid)
    dt = np.diff(m.timestamps)
    same = np.array([a[0] == b[0] for a,b in zip(keys,keys[1:])], dtype=bool)
    expected_vm[1:] = m.valid[1:] & m.valid[:-1] & (same & (dt > 0) & (dt <= .25))[:,None]
    if not np.array_equal(expected_vm,m.velocity_valid):
        failures.append('velocity validity/history')
    if not (m.on_pitch == -1).all():
        failures.append('Metrica membership must be unknown without authoritative roster')
    return failures
