# C11: what docs/C11-20261208.md ("판정 규칙") counts on the Actions logs of 2026-12-02 .. 2026-12-08. The rules were
# committed (4dc188b) before any of these logs were opened. The C07R measure is not copied: this script runs
# docs/evidence/c07r-20261123/measure-reads.py unchanged (its stdout is captured) and adds what the C11 rules add:
# R0 / late-backup days (L), over-90% days (O), the stage-3 exclusion, V1/V2 with the C11 baselines, the V3 verdict,
# and the daily-check columns of V5.
# Usage: python3 -I docs/evidence/c11-20261208/measure-c11.py <logs dir> <first day> <last day> <readsPerPage now> [<usage-only dir> ...] > measure-c11.json
# <logs dir> is what c07r-20261123/fetch-logs.py wrote; each <usage-only dir> is what fetch-usage.py wrote (earlier daily checks).
# The last line printed to stderr is "VERDICT ...".
import contextlib
import importlib.util
import io
import json
import math
import statistics
import sys
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location('measure_reads', HERE.parent / 'c07r-20261123' / 'measure-reads.py')
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)  # reads sys.argv[2..4] the same way the C07R script does (first day, last day, readsPerPage)

SNAPSHOT_READS_NOW = 169000
LATE_BACKUP_BELOW = 330_000  # docs/C11-20261208.md, 3rd-stage exclusion
OVER_90 = 4_500_000  # 90% of the free 5,000,000 rows read; scripts/daily-check.mjs FAIL=0.9
V5_FIRST_DAY = '2026-11-16'


def is_late(r0):
    return r0 < LATE_BACKUP_BELOW


def decide_v2(nmax, old=SNAPSHOT_READS_NOW):
    if nmax is None:
        return 'ERROR', None
    if nmax * 1.05 <= old:
        return 'KEEP', old
    return 'RAISE', math.ceil(nmax * 1.05 / 1000) * 1000


def decide_v3(v1, over, late):
    """over: days with T >= 90%; late: days with R0 < 330,000."""
    if not over:
        return 'NONE'
    if v1 == 'RAISE':
        return 'RAISE'
    if v1 == 'OUTLIER':
        return 'OUTLIER'
    if set(over) <= set(late):
        return 'BACKUP'
    return 'UNEXPLAINED'


def v1_of(pool, all_days, baseline):
    """The C07R widening (last 3, 5, then all days until 10 intervals) and V1 on a pool of intervals."""
    days = all_days[-3:]
    for n in (3, 5, len(all_days)):
        days = all_days[-n:]
        used = [x for x in pool if x['day'] in days]
        if len(used) >= 10:
            break
    values = [x['reads_per_page'] for x in used]
    verdict, value = ('ERROR', None) if len(pool) < 10 else M.decide_v1(values, baseline)
    return {'verdict': verdict, 'readsPerPage': value, 'A': max(values) if values else None,
            'median': statistics.median(values) if values else None, 'n': len(values), 'days': [days[0], days[-1]],
            'qualifying_all_days': len(pool)}


def usage_rows(lines):
    """{UTC date: row} of the daily-check table (docs: scripts/cloudflare-usage.mjs report())."""
    def num(cell):
        head = cell.split(' ')[0].replace(',', '')
        return int(head) if head.isdigit() else None

    def flo(cell):
        try:
            return float(cell)
        except ValueError:
            return None
    out = {}
    for raw in lines:
        m = M.STAMP.match(raw)
        if not m or not m[2].startswith('| 20'):
            continue
        c = [x.strip() for x in m[2].split('|')]
        if len(c) > 9 and M.re.match(r'^\d{4}-\d\d-\d\d$', c[1]):
            out[c[1]] = {'account_requests': num(c[2]), 'worker_requests': num(c[3]), 'errors': num(c[4]), 'cpu_p50_ms': flo(c[5]),
                         'cpu_p99_ms': flo(c[6]), 'exceeded': num(c[7]), 'others': c[8], 'account_reads': num(c[9])}
    return out


def self_test():
    assert is_late(329_999) and not is_late(330_000) and is_late(224_105) and not is_late(344_824)
    assert M.decide_v1([6101, 3000, 3500, 4000], 6100) == ('RAISE', 6200)
    assert M.decide_v1([6100, 3000, 3500, 4000], 6100) == ('KEEP', 6100)
    assert M.decide_v1([3000, 3100, 3200, 13000], 6100) == ('OUTLIER', None)
    assert decide_v2(160_952) == ('KEEP', 169000) and decide_v2(160_953) == ('RAISE', 170000)
    assert decide_v3('KEEP', [], ['x']) == 'NONE'
    assert decide_v3('RAISE', ['a'], ['a']) == 'RAISE'
    assert decide_v3('KEEP', ['a'], ['a', 'b']) == 'BACKUP' and decide_v3('ERROR', ['a', 'b'], ['a', 'b']) == 'BACKUP'
    assert decide_v3('KEEP', ['a', 'c'], ['a', 'b']) == 'UNEXPLAINED' and decide_v3('OUTLIER', ['a'], ['a']) == 'OUTLIER'
    pool = [{'day': d, 'reads_per_page': 5000.0 + i} for i, d in enumerate(['2026-12-02'] * 12)]
    assert v1_of(pool, ['2026-12-02'], 6100)['verdict'] == 'KEEP'
    assert v1_of(pool[:9], ['2026-12-02'], 6100)['verdict'] == 'ERROR'
    rows = usage_rows(['2026-12-06T01:41:00.0Z | 2026-12-05 | 90,000 (90.0%) | 80,000 | 3 | 1.20 | 9.80 | 1 | scriptThrewException 2 | 4,693,712 (93.9%) | 80,000 (80.0%) | 70,000 | 4,000,000 | 50,000 | 읽기 |'])
    assert rows['2026-12-05'] == {'account_requests': 90000, 'worker_requests': 80000, 'errors': 3, 'cpu_p50_ms': 1.2, 'cpu_p99_ms': 9.8,
                                  'exceeded': 1, 'others': 'scriptThrewException 2', 'account_reads': 4693712}, rows
    assert usage_rows(['2026-12-06T01:41:00.0Z | 2026-12-05 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 기록 없음 | 8'])['2026-12-05']['account_reads'] is None
    assert usage_rows(['2026-12-06T01:41:00.0Z | 한도 | 1 | 2']) == {}


def main(root, extra_roots):
    baseline = M.OLD_READS_PER_PAGE
    all_days = M.ALL_DAYS
    buf, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
        M.main(root)
    old = json.loads(buf.getvalue())
    intervals = old['intervals']
    backup_run_ids = {(x['run_id'], x['size_at']) for x in old['stage2_excluded_backup']}
    pool2 = [x for x in intervals if (x['run_id'], x['size_at']) not in backup_run_ids]

    # R0(D): the earliest Size line of each UTC day, any run (a run of 0 pages too).
    manifest = json.loads((root / 'manifest.json').read_text(encoding='utf-8'))
    first_size, deploys = {}, {}
    for r in manifest['runs']:
        day = r['created_at'][:10]
        if r['workflow'] == 'deploy.yml' and r['conclusion'] == 'success':
            deploys[day] = deploys.get(day, 0) + 1
        if r['workflow'] != 'collect.yml':
            continue
        for j in r['jobs']:
            if j['name'] != 'collect':
                continue
            size, _ = M.parse_collect_log(M.read_lines(root, j['log_file']))
            if size:
                d = size['at'][:10]
                if d not in first_size or size['at'] < first_size[d]['at']:
                    first_size[d] = {'at': size['at'], 'read': size['read']}
    r0 = {d: {**first_size[d], 'late': is_late(first_size[d]['read'])} for d in all_days if d in first_size}
    late = [d for d in all_days if d in r0 and r0[d]['late']]
    pool3 = [x for x in pool2 if x['day'] not in late]
    stage3_excluded = [{'run_id': x['run_id'], 'day': x['day'], 'size_at': x['size_at'], 'pages': x['pages'], 'reads_per_page': x['reads_per_page']}
                       for x in pool2 if x['day'] in late]

    # T(D) and E(D): the row dated D in the log of a daily-check run created on D+1 (never the row of the day in progress).
    usage = {}
    for base in [root, *extra_roots]:
        mf = json.loads((base / 'manifest.json').read_text(encoding='utf-8'))
        for r in sorted((r for r in mf['runs'] if r['workflow'] == 'usage.yml'), key=lambda r: r['created_at']):
            want = (date.fromisoformat(r['created_at'][:10]) - timedelta(days=1)).isoformat()
            for j in r['jobs']:
                row = usage_rows(M.read_lines(base, j['log_file'])).get(want)
                if row:
                    usage[want] = {**row, 'run_id': r['run_id']}
    t_of = {d: usage[d]['account_reads'] for d in all_days if d in usage and usage[d]['account_reads'] is not None}
    over = [d for d in all_days if d in t_of and t_of[d] >= OVER_90]

    v1_1 = v1_of(intervals, all_days, baseline)
    v1_2 = v1_of(pool2, all_days, baseline)
    v1_3 = v1_of(pool3, all_days, baseline)
    days3 = [d for d in all_days if v1_3['days'][0] <= d <= v1_3['days'][1]]
    builds = [s for s in old['builds'] if s['started'][:10] in days3]
    nmax = max((s['rows'] for s in builds if s['rows'] is not None), default=None)
    v2, new_snap = decide_v2(nmax)
    v3 = decide_v3(v1_3['verdict'], over, late)
    flagged_rewrites = [s for s in old['rewrites'] if s['rows'] is None or s['rows'] > 1000]

    per_day = {}
    for d in all_days:
        xs = [x for x in pool3 if x['day'] == d]
        v = [x['reads_per_page'] for x in xs]
        pd = old['per_day'][d]
        sum_delta = sum(x['delta_read'] for x in intervals if x['day'] == d)
        per_day[d] = {'R0': r0.get(d), 'late_backup_day': d in late, 'pages': pd['pages'], 'runs_with_pages': pd['runs_with_pages'], 'builds': pd['builds'],
                      'build_rows': pd['build_rows'], 'rewrites': pd['rewrites'], 'deploys_success': deploys.get(d, 0),
                      'T': t_of.get(d), 'over_90': d in over, 'intervals_stage1': sum(1 for x in intervals if x['day'] == d),
                      'intervals_used_stage3': len(xs), 'a_median_stage3': statistics.median(v) if v else None, 'a_max_stage3': max(v) if v else None,
                      'sum_delta_read_stage1_intervals': sum_delta,
                      'T_minus_R0_minus_sum_delta': (t_of[d] - r0[d]['read'] - sum_delta) if d in t_of and d in r0 else None}
    v5 = {}
    d = date.fromisoformat(V5_FIRST_DAY)
    while d.isoformat() <= all_days[-1]:
        k = d.isoformat()
        if k in usage:
            u = usage[k]
            v5[k] = {x: u[x] for x in ('exceeded', 'cpu_p99_ms', 'cpu_p50_ms', 'worker_requests', 'account_requests', 'errors', 'others', 'account_reads', 'run_id')}
            v5[k]['over_90'] = u['account_reads'] is not None and u['account_reads'] >= OVER_90
            v5[k]['pages'] = old['per_day'][k]['pages'] if k in old['per_day'] else None
            v5[k]['late_backup_day'] = (k in late) if k in old['per_day'] else None
        d += timedelta(days=1)
    v5_summary = {'days_with_exceeded': [k for k, u in v5.items() if u['exceeded']],
                  'days_with_exceeded_and_over_90': [k for k, u in v5.items() if u['exceeded'] and u['over_90']],
                  'days_with_exceeded_under_90': [k for k, u in v5.items() if u['exceeded'] and not u['over_90']],
                  'days_over_90': [k for k, u in v5.items() if u['over_90']]}

    out = {'rule': 'docs/C11-20261208.md', 'days': all_days, 'readsPerPage_now': baseline,
           'R0': r0, 'L': late, 'O': over,
           'V1_stage1': v1_1, 'V1_stage2': v1_2, 'V1': v1_3, 'stage3_excluded': stage3_excluded,
           'stage2_excluded_backup': old['stage2_excluded_backup'], 'excluded_not_used': old['excluded'],
           'V2': {'verdict': v2, 'snapshotReads': new_snap, 'Nmax': nmax, 'days': [days3[0], days3[-1]], 'builds_in_days': len(builds), 'rewrites_flagged': flagged_rewrites,
                  'Nmax_all_builds': max((s['rows'] for s in old['builds'] if s['rows'] is not None), default=None)},
           'V3': {'verdict': v3, 'O': over, 'L': late, 'O_in_L': [d for d in over if d in late], 'O_not_in_L': [d for d in over if d not in late]},
           'per_day': per_day, 'V5': {'rows': v5, **v5_summary},
           'intervals_stage3': [x for x in pool3], 'builds': old['builds'], 'rewrites': old['rewrites'], 'V5_c07r': old['V5']}
    json.dump(out, sys.stdout, ensure_ascii=False, indent=1)
    print()
    print(f"VERDICT V1={v1_3['verdict']}:{v1_3['readsPerPage']} (A={v1_3['A']}, median={v1_3['median']}, n={v1_3['n']}, days={v1_3['days'][0]}..{v1_3['days'][1]}, "
          f"stage1 {v1_1['verdict']}:{v1_1['A']} n_all={v1_1['qualifying_all_days']}, stage2 {v1_2['verdict']}:{v1_2['A']} n_all={v1_2['qualifying_all_days']}, stage3 n_all={v1_3['qualifying_all_days']}) "
          f"V2={v2}:{new_snap} (Nmax={nmax}) V3={v3} L={late} O={over} E_days={v5_summary['days_with_exceeded']}", file=sys.stderr)


if __name__ == '__main__':
    M.self_test()
    self_test()
    main(Path(sys.argv[1]), [Path(p) for p in sys.argv[5:]])
