"""Independent CSV/Decimal oracle. Does not import any V2 implementation."""
import csv
from decimal import Decimal
from collections import Counter
import math


def scan_tracking(path, length, width):
    records = {}
    with path.open(newline='', encoding='utf-8-sig') as stream:
        reader = csv.reader(stream)
        next(reader)
        jerseys = next(reader)
        header = next(reader)
        names = tuple(header[3:-2:2])
        for row in reader:
            key = (int(row[0]), int(row[1]))
            if key in records:
                raise ValueError('oracle duplicate key')
            mask = tuple(all(x.strip().lower() not in ('', 'nan') for x in row[j:j+2])
                         for j in range(3, len(row), 2))
            ball = None if not mask[-1] else (float(Decimal(row[-2])*Decimal(str(length))),
                                             float((1-Decimal(row[-1]))*Decimal(str(width))))
            records[key] = (float(row[2]), mask, ball)
    return names, tuple(jerseys[3:-2:2]), records


def golden_coordinates(path, selected, length, width):
    result = {}
    with path.open(newline='', encoding='utf-8-sig') as stream:
        reader = csv.reader(stream)
        for _ in range(3):
            next(reader)
        for row in reader:
            key = int(row[0]), int(row[1])
            if key not in selected:
                continue
            points = []
            for j in range(3, len(row), 2):
                if any(v.strip().lower() in ('', 'nan') for v in row[j:j+2]):
                    points.append(None)
                else:
                    points.append((float(Decimal(row[j])*Decimal(str(length))),
                                   float((1-Decimal(row[j+1]))*Decimal(str(width)))))
            result[key] = points
    return result


def raw_events(path):
    with path.open(newline='', encoding='utf-8-sig') as stream:
        return list(csv.DictReader(stream))


def raw_quality(base, length, width):
    """Raw-only quality audit; denominators are observations/frames, not active play."""
    counts, ball_sources, groups = {}, {}, {}
    def accumulate(group, point):
        entry = groups.setdefault(group, dict(observed=0, out_of_bounds=0, within_0_5m=0, within_2m=0, beyond_2m=0, max_axis_excursion_m=0.))
        entry['observed'] += 1
        x,y = point
        excursion = max(0., -x, x-length, -y, y-width)
        if excursion > 0:
            entry['out_of_bounds'] += 1
            entry['within_0_5m'] += int(excursion <= .5)
            entry['within_2m'] += int(excursion <= 2.)
            entry['beyond_2m'] += int(excursion > 2.)
            entry['max_axis_excursion_m'] = max(entry['max_axis_excursion_m'], excursion)
    for team in ('Home','Away'):
        with (base/f'Sample_Game_1_RawTrackingData_{team}_Team.csv').open(newline='') as stream:
            reader = csv.reader(stream)
            for _ in range(3): next(reader)
            for row in reader:
                key = int(row[0]),int(row[1])
                count = 0
                for j in range(3,len(row),2):
                    x,y = (float(v) if v else math.nan for v in row[j:j+2])
                    point = (x*length,(1-y)*width) if math.isfinite(x) and math.isfinite(y) else None
                    if j == len(row)-2:
                        ball_sources.setdefault(key,[]).append(point)
                    elif point is not None:
                        count += 1
                        accumulate(f'{team}:P{key[0]}',point)
                counts[key] = counts.get(key,0)+count
    ball_valid = {}
    for key, points in ball_sources.items():
        observed = [p for p in points if p is not None]
        good = bool(observed) and all(max(abs(a-b) for a,b in zip(observed[0],p)) <= 1e-6 for p in observed)
        ball_valid[key] = good
        if good: accumulate(f'Ball:P{key[0]}',observed[0])
    periods = []
    for period in sorted({k[0] for k in counts}):
        keys = sorted(k for k in counts if k[0] == period)
        runs, current = [], []
        for key in keys:
            if not ball_valid[key]: current.append(key[1])
            elif current:
                runs.append(current); current = []
        if current: runs.append(current)
        longest = max(runs,key=len,default=[])
        periods.append({'period':period,'frames':len(keys),'missing_ball_frames':sum(len(r) for r in runs),
                        'missing_ball_runs':len(runs),'longest_missing_ball_frames':len(longest),
                        'longest_missing_ball_start_frame':longest[0] if longest else None,
                        'gap_definition':'consecutive absent observations within period; no play-state inference'})
    return {'observed_player_count_histogram':dict(Counter(str(n) for n in counts.values())),
            'boundary_groups':groups,'periods':periods,
            'denominators':'player/ball observed coordinate pairs for boundaries; source frames for gaps/counts',
            'interpretation':'unobserved roster slots are not known tracking failures; active membership/play state unverified'}
