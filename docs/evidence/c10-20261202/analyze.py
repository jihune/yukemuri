#!/usr/bin/env python3
"""analyze.py WORKDIR [--logs DIR] [--out PREFIX] [--logs-only]

Counts the `<target>: not yet (try N), retrying` lines of scripts/cloudflare-smoke.mjs per smoke run.
  WORKDIR      folder holding meta/ (fetch_meta.py), fetch-status.json (fetch_logs.py) and logs/ (fetch_logs.py)
  --logs DIR   folder with <job_id>.log (default WORKDIR/logs)
  --out PREFIX writes PREFIX.json and PREFIX.md (default WORKDIR/try-distribution)
  --logs-only  job list = the *.log files of DIR (control copies); default = every job named *deploy* of the
               collect.yml / deploy.yml runs in meta/ (a job without a usable log is counted as excluded, with its reason)
A smoke run starts at the log line `##[group]Run node scripts/cloudflare-smoke.mjs` and ends at the next `##[group]`
(or `Post job cleanup.` / end of file). Lines are read only inside such a block."""
import json, os, re, sys, glob, statistics, collections, datetime as dt

args = sys.argv[1:]
work = args[0]
def opt(name, default=None):
    return args[args.index(name) + 1] if name in args else default
logs_dir = opt('--logs', os.path.join(work, 'logs'))
out_prefix = opt('--out', os.path.join(work, 'try-distribution'))
logs_only = '--logs-only' in args

TS = re.compile(r'^\ufeff?(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d+))?Z (.*)$')
START = re.compile(r'##\[group\]Run node scripts/cloudflare-smoke\.mjs')
NOTYET = re.compile(r'^(\S+): not yet \(try (\d+)\), retrying$')
PASSED = re.compile(r'^Smoke passed: .*? snapshot (\w+) with (\d+) hotels and (\d+) files')
ASSERT = re.compile(r'^AssertionError \[ERR_ASSERTION\]: (.*)$')
MAXTRY = 5  # try 1..5 print `not yet`; the 6th read is final

def ts(m):
    base = dt.datetime.strptime(m.group(1), '%Y-%m-%dT%H:%M:%S').replace(tzinfo=dt.timezone.utc)
    frac = (m.group(2) or '0')[:6].ljust(6, '0')
    return base + dt.timedelta(microseconds=int(frac))

def kind_of(label):
    if label == '/snapshot/manifest.json': return 'manifest'
    if label == '/': return 'page'
    return 'file'

def failing_target(msg):
    """Which retried target an assertion message names (None = an assertion after the retries)."""
    if msg.startswith('served snapshot is not the one this run built'): return '/snapshot/manifest.json'
    m = re.match(r'^(/snapshot/manifest\.json) status \d+', msg)
    if m: return m.group(1)
    m = re.match(r'^(\S+) is not JSON', msg)
    if m: return m.group(1)
    if msg.startswith('/ is not the static page this run built'): return '/'
    m = re.match(r'^(\S+) status \d+$', msg)
    if m and m.group(1).startswith('/') and m.group(1) not in ('/api/hotels/<id>', '/api/collector-release') and 'with key' not in msg: return m.group(1)
    return None

def parse_log(path):
    """-> (runs, anomalies). runs: list of dict per smoke run."""
    lines = open(path, encoding='utf8', errors='replace').read().split('\n')
    parsed = []
    for i, l in enumerate(lines):
        m = TS.match(l.rstrip('\r'))
        parsed.append((ts(m), m.group(3)) if m else (None, l))
    starts = [i for i, (_, t) in enumerate(parsed) if START.search(t)]
    anomalies = []
    runs = []
    notyet_total = sum(1 for _, t in parsed if NOTYET.match(t))
    inside = 0
    for si, s in enumerate(starts):
        e = len(parsed)
        for j in range(s + 1, len(parsed)):
            t = parsed[j][1]
            if t.startswith('##[group]') or t.startswith('Post job cleanup.'):
                e = j; break
        run = {'start_ts': parsed[s][0], 'events': [], 'passed': None, 'assert': None, 'error_line': False}
        for j in range(s + 1, e):
            t_, t = parsed[j]
            m = NOTYET.match(t)
            if m:
                run['events'].append((t_, m.group(1), int(m.group(2)))); inside += 1; continue
            m = PASSED.match(t)
            if m:
                run['passed'] = {'ts': t_, 'snapshot': m.group(1), 'hotels': int(m.group(2)), 'files': int(m.group(3))}; continue
            m = ASSERT.match(t)
            if m and run['assert'] is None:
                run['assert'] = {'ts': t_, 'message': m.group(1)}; continue
            if t.startswith('##[error]'):
                run['error_line'] = True
        runs.append(run)
    if inside != notyet_total:
        anomalies.append(f'{notyet_total - inside} not-yet line(s) outside any smoke block')
    return runs, anomalies, notyet_total, len(starts)

def analyse_run(run):
    out = {}
    targets = collections.OrderedDict()
    anomalies = []
    for t_, label, n in run['events']:
        targets.setdefault(label, []).append((t_, n))
    tinfo = {}
    for label, evs in targets.items():
        nums = [n for _, n in evs]
        if nums != list(range(1, len(nums) + 1)): anomalies.append(f'{label}: try numbers {nums} are not 1..k')
        if max(nums) > MAXTRY: anomalies.append(f'{label}: try {max(nums)} is above {MAXTRY} (the script prints try 1..{MAXTRY} only)')
        tinfo[label] = {'kind': kind_of(label), 'max_try': max(nums), 'times': [e[0] for e in evs], 'tries': nums}
    outcome = 'passed' if run['passed'] else ('assertion_failed' if run['assert'] else ('error_other' if run['error_line'] else 'unfinished'))
    fail_target, fail_msg = None, None
    if outcome == 'assertion_failed':
        fail_msg = run['assert']['message']
        fail_target = failing_target(fail_msg)
    out.update(outcome=outcome, targets=tinfo, anomalies=anomalies, fail_target=fail_target, fail_message=fail_msg)
    # which kinds the run reached
    if outcome == 'passed': reached = {'manifest', 'file', 'page'}
    elif outcome == 'assertion_failed':
        if fail_target is None: reached = {'manifest', 'file', 'page'}   # an assertion after every retried read
        else:
            k = kind_of(fail_target)
            reached = {'manifest'} if k == 'manifest' else ({'manifest', 'file'} if k == 'file' else {'manifest', 'file', 'page'})
    else: reached = None  # unknown
    out['reached'] = sorted(reached) if reached else None
    end = run['passed']['ts'] if run['passed'] else (run['assert']['ts'] if run['assert'] else None)
    out['end_ts'] = end
    return out

# ---------- job list ----------
jobs = []   # dicts: wf, run_id, job_id, name, conclusion, started_at, smoke_steps
other_jobs = collections.Counter()
runs_meta = {}
if logs_only:
    for p in sorted(glob.glob(os.path.join(logs_dir, '*.log'))):
        jid = int(os.path.basename(p)[:-4])
        jobs.append({'wf': None, 'run_id': None, 'job_id': jid, 'name': None, 'conclusion': None, 'started_at': None, 'smoke_steps': None})
    # look metadata up when it exists
    idx = {}
    for wf in ['collect.yml', 'deploy.yml']:
        for r in json.load(open(f'{work}/meta/runs-{wf}.json')):
            for j in json.load(open(f"{work}/meta/jobs-{r['id']}.json")):
                idx[j['id']] = (wf, r['id'], j)
    for jb in jobs:
        if jb['job_id'] in idx:
            wf, rid, j = idx[jb['job_id']]
            jb.update(wf=wf, run_id=rid, name=j['name'], conclusion=j['conclusion'], started_at=j['started_at'],
                      smoke_steps=[(s['number'], s['conclusion']) for s in j['steps'] if 'cloudflare-smoke' in s['name']])
else:
    for wf in ['collect.yml', 'deploy.yml']:
        for r in json.load(open(f'{work}/meta/runs-{wf}.json')):
            runs_meta[(wf, r['id'])] = r
            for j in json.load(open(f"{work}/meta/jobs-{r['id']}.json")):
                if 'deploy' in j['name'].lower():
                    jobs.append({'wf': wf, 'run_id': r['id'], 'job_id': j['id'], 'name': j['name'], 'conclusion': j['conclusion'],
                                 'started_at': j['started_at'], 'smoke_steps': [(s['number'], s['conclusion']) for s in j['steps'] if 'cloudflare-smoke' in s['name']]})
                else:
                    other_jobs[(wf, j['name'], j['conclusion'])] += 1
fs_path = os.path.join(work, 'fetch-status.json')
fstatus = json.load(open(fs_path)) if os.path.exists(fs_path) else {}

excluded = []   # (job, reason, detail)
smoke_runs = []  # one record per smoke run
log_anoms = []
totals = {'notyet_lines_in_logs': 0, 'smoke_start_lines': 0}
for jb in jobs:
    p = os.path.join(logs_dir, f"{jb['job_id']}.log")
    if not os.path.exists(p):
        st = fstatus.get(str(jb['job_id']), {})
        err = st.get('err', '')
        reason = 'log_expired' if re.search(r'HTTP 410|expired|Gone', err or '') else ('download_failed' if st else 'log_file_missing')
        excluded.append({'job_id': jb['job_id'], 'run_id': jb['run_id'], 'reason': reason, 'detail': err[:200]})
        continue
    runs, anoms, notyet_total, n_starts = parse_log(p)
    totals['notyet_lines_in_logs'] += notyet_total
    totals['smoke_start_lines'] += n_starts
    for a in anoms: log_anoms.append({'job_id': jb['job_id'], 'anomaly': a})
    steps = jb['smoke_steps']
    ran_by_meta = None if steps is None else any(c not in ('skipped', None) for _, c in steps)
    if not runs:
        if notyet_total or ran_by_meta:
            excluded.append({'job_id': jb['job_id'], 'run_id': jb['run_id'], 'reason': 'smoke_start_line_not_in_log', 'detail': f'not-yet lines={notyet_total}, smoke step conclusions={steps}'})
        else:
            excluded.append({'job_id': jb['job_id'], 'run_id': jb['run_id'], 'reason': 'smoke_step_absent_or_skipped', 'detail': f'job conclusion={jb["conclusion"]}, smoke step conclusions={steps}'})
        continue
    if ran_by_meta is False:
        log_anoms.append({'job_id': jb['job_id'], 'anomaly': f'log has {len(runs)} smoke start line(s) but metadata says smoke steps {steps}'})
    for k, run in enumerate(runs, 1):
        a = analyse_run(run)
        rec = {'wf': jb['wf'], 'run_id': jb['run_id'], 'job_id': jb['job_id'], 'job_name': jb['name'], 'smoke_index_in_job': k,
               'job_started_at': jb['started_at'], 'smoke_start_utc': run['start_ts'].strftime('%Y-%m-%dT%H:%M:%SZ'),
               'date_utc': run['start_ts'].strftime('%Y-%m-%d'),
               'outcome': a['outcome'], 'fail_target': a['fail_target'], 'fail_message': a['fail_message'], 'reached': a['reached'],
               'n_files': run['passed']['files'] if run['passed'] else None, 'snapshot_passed': run['passed']['snapshot'] if run['passed'] else None,
               'anomalies': a['anomalies'], 'targets': {}}
        for label, ti in a['targets'].items():
            rec['targets'][label] = {'kind': ti['kind'], 'max_try': ti['max_try'], 'tries': ti['tries'],
                                     'times': [t.strftime('%H:%M:%S.%f') for t in ti['times']], '_t': ti['times']}
        rec['_end'] = a['end_ts']; rec['_start'] = run['start_ts']
        smoke_runs.append(rec)
        for an in a['anomalies']: log_anoms.append({'job_id': jb['job_id'], 'anomaly': an})

# ---------- aggregate ----------
KINDS = ['manifest', 'file', 'page']
TRIES = list(range(0, MAXTRY + 1))
def bucket(n): return n if n in TRIES else f'>{MAXTRY}'
def bucket_keys(): return [str(t) for t in TRIES] + [f'>{MAXTRY}', 'unreached', 'unknown']

per_run_kind = {k: collections.Counter() for k in KINDS}   # smoke run -> max try among the targets of that kind
overall = collections.Counter()
per_target = {k: collections.Counter() for k in KINDS}    # every individual target instance
final_after = {k: collections.Counter() for k in KINDS}   # (max_try, 'passed'/'failed') for targets that printed >=1 not yet
file_basename = collections.Counter(); file_basename_runs = collections.Counter()
for r in smoke_runs:
    reached = r['reached']
    allmax = 0; anyunk = False
    for k in KINDS:
        ts_ = [t for t in r['targets'].values() if t['kind'] == k]
        if reached is None: key = 'unknown'
        elif k not in reached: key = 'unreached'
        else:
            key = str(bucket(max([t['max_try'] for t in ts_] or [0])))
        per_run_kind[k][key] += 1
    mx = max([t['max_try'] for t in r['targets'].values()] or [0])
    overall[str(bucket(mx))] += 1
    r['overall_max_try'] = mx
    # per target
    for label, t in r['targets'].items():
        is_fail = (r['outcome'] == 'assertion_failed' and r['fail_target'] == label)
        final_after[t['kind']][(t['max_try'], 'failed' if is_fail else ('passed' if r['outcome'] in ('passed', 'assertion_failed') else 'unknown'))] += 1
        if t['kind'] == 'file':
            b = label.rsplit('/', 1)[-1]; file_basename[(b, t['max_try'])] += 1
    # zero instances: manifest 1, page 1, files n_files (only where known)
    for k in KINDS:
        ts_ = [t for t in r['targets'].values() if t['kind'] == k]
        if reached is not None and k not in reached: continue
        if k == 'file':
            nf = r['n_files']
            if nf is None: per_target[k]['unknown_zero_count(run without Smoke passed line)'] += 1
            else: per_target[k]['0'] += nf - len(ts_)
        else:
            if not ts_: per_target[k]['0'] += 1
    for t in r['targets'].values(): per_target[t['kind']][str(bucket(t['max_try']))] += 1

# timing
gaps_same, gaps_diff = [], []
dur_end, dur_last, per_target_span = [], [], []
dur_end_by = collections.defaultdict(list); dur_last2 = []
for r in smoke_runs:
    evs = sorted([(t, label, n) for label, ti in r['targets'].items() for t, n in zip(ti['_t'], ti['tries'])])
    for (t1, l1, n1), (t2, l2, n2) in zip(evs, evs[1:]):
        g = (t2 - t1).total_seconds()
        (gaps_same if l1 == l2 and n2 == n1 + 1 else gaps_diff).append((g, r['job_id'], l1, n1, l2, n2))
    if evs:
        first, last = evs[0][0], evs[-1][0]
        r['first_notyet'] = first.strftime('%H:%M:%S.%f'); 
        if r['_end'] is not None:
            r['sec_first_notyet_to_end'] = round((r['_end'] - first).total_seconds(), 3)
            dur_end.append((r['sec_first_notyet_to_end'], r['job_id'], r['outcome']))
            dur_end_by[r['outcome']].append((r['sec_first_notyet_to_end'], r['job_id'], r['outcome']))
        r['sec_first_to_last_notyet'] = round((last - first).total_seconds(), 3)
        dur_last.append((r['sec_first_to_last_notyet'], r['job_id'], r['outcome']))
        if len(evs) >= 2: dur_last2.append((r['sec_first_to_last_notyet'], r['job_id'], r['outcome']))
        r['n_notyet_lines'] = len(evs)
    for label, ti in r['targets'].items():
        if len(ti['_t']) >= 2: per_target_span.append(((ti['_t'][-1] - ti['_t'][0]).total_seconds(), r['job_id'], label))
def stats(vals):
    v = [x[0] if isinstance(x, tuple) else x for x in vals]
    if not v: return {'n': 0}
    return {'n': len(v), 'min': round(min(v), 3), 'median': round(statistics.median(v), 3), 'max': round(max(v), 3)}
def hist(vals, edges):
    c = collections.OrderedDict()
    names = [f'<{edges[0]}'] + [f'{a}-{b}' for a, b in zip(edges, edges[1:])] + [f'>={edges[-1]}']
    for n in names: c[n] = 0
    for x in vals:
        g = x[0] if isinstance(x, tuple) else x
        i = sum(1 for e in edges if g >= e)
        c[names[i]] += 1
    return c
gap_edges = [5.0, 5.5, 6.0, 8.0]

# failed runs
failed = [r for r in smoke_runs if r['outcome'] != 'passed']
excl_by_reason = collections.Counter(e['reason'] for e in excluded)
for r in smoke_runs:
    for k in ('_start', '_end'): pass
result = {
    'generated_at': '{now}',
    'command': f'python3 -I analyze.py {work} --logs {logs_dir} --out {out_prefix}' + (' --logs-only' if logs_only else ''),
    'scope': {'workflows': ['collect.yml', 'deploy.yml'], 'created_from': '2026-11-01',
              'runs': {f'{wf}': sum(1 for k in runs_meta if k[0] == wf) for wf in ['collect.yml', 'deploy.yml']} if runs_meta else None},
    'jobs': {'deploy_named_jobs_listed': len(jobs), 'counted_jobs': len({r['job_id'] for r in smoke_runs}), 'excluded_jobs': len(excluded),
             'excluded_by_reason': dict(excl_by_reason), 'excluded_detail': excluded,
             'jobs_not_named_deploy': [{'workflow': k[0], 'name': k[1], 'conclusion': k[2], 'count': v} for k, v in sorted(other_jobs.items(), key=str)]},
    'smoke_runs_total': len(smoke_runs),
    'smoke_runs_by_outcome': dict(collections.Counter(r['outcome'] for r in smoke_runs)),
    'smoke_start_lines_in_logs': totals['smoke_start_lines'],
    'notyet_lines_in_logs': totals['notyet_lines_in_logs'],
    'notyet_lines_in_smoke_runs': sum(len(t['tries']) for r in smoke_runs for t in r['targets'].values()),
    'per_run_kind_max_try': {k: {b: per_run_kind[k].get(b, 0) for b in bucket_keys() if per_run_kind[k].get(b, 0) or b in [str(t) for t in TRIES]} for k in KINDS},
    'overall_max_try_per_smoke_run': {b: overall.get(b, 0) for b in bucket_keys() if overall.get(b, 0) or b in [str(t) for t in TRIES]},
    'per_target_instance_max_try': {k: dict(per_target[k]) for k in KINDS},
    'targets_after_last_notyet': {k: {f'try{t}_{o}': c for (t, o), c in sorted(final_after[k].items())} for k in KINDS},
    'file_name_max_try': {f'{b}|try{t}': c for (b, t), c in sorted(file_basename.items())},
    'gaps_same_target_sec': {'stats': stats(gaps_same), 'hist': hist(gaps_same, gap_edges)},
    'gaps_between_targets_sec': {'stats': stats(gaps_diff), 'hist': hist(gaps_diff, gap_edges)},
    'sec_first_notyet_to_end_of_smoke': {'stats': stats(dur_end), 'note': 'first not-yet line to the Smoke passed line (passed) or the AssertionError line (failed); passed runs include the checks after the retries'},
    'sec_first_notyet_to_end_by_outcome': {o: stats(v) for o, v in sorted(dur_end_by.items())},
    'sec_first_to_last_notyet': {'stats': stats(dur_last)},
    'sec_first_to_last_notyet_runs_with_2plus_lines': {'stats': stats(dur_last2)},
    'sec_first_to_last_notyet_per_target': {'stats': stats(per_target_span)},
    'failed_smoke_runs': [{k: r[k] for k in ('run_id', 'job_id', 'wf', 'job_name', 'date_utc', 'smoke_start_utc', 'outcome', 'fail_target', 'fail_message', 'reached')} |
                          {'last_try_of_fail_target': (r['targets'][r['fail_target']]['max_try'] if r['fail_target'] in r['targets'] else None),
                           'is_served_snapshot_mismatch': bool(r['fail_message'] and r['fail_message'].startswith('served snapshot is not the one this run built')),
                           'sec_first_notyet_to_end': r.get('sec_first_notyet_to_end')} for r in failed],
    'anomalies': log_anoms,
    'runs_with_notyet': [{k: r[k] for k in ('run_id', 'job_id', 'date_utc', 'outcome', 'overall_max_try', 'n_files', 'n_notyet_lines')} |
                         {'targets': {l: {'max_try': t['max_try'], 'times': t['times']} for l, t in r['targets'].items()},
                          'sec_first_notyet_to_end': r.get('sec_first_notyet_to_end'), 'sec_first_to_last_notyet': r.get('sec_first_to_last_notyet')}
                         for r in smoke_runs if r['targets']],
    'smoke_runs_without_notyet': [r['job_id'] for r in smoke_runs if not r['targets']],
}
json.dump(result, open(out_prefix + '.json', 'w'), indent=1, ensure_ascii=False)

# ---------- markdown ----------
def table(rows, header):
    out = ['| ' + ' | '.join(header) + ' |', '|' + '|'.join(['---'] * len(header)) + '|']
    for r in rows: out.append('| ' + ' | '.join(str(x) for x in r) + ' |')
    return '\n'.join(out)
md = []
md.append(f'# not yet 재시도 분포 (생성 시각 {{now}})\n')
md.append(f'명령: `{result["command"]}`\n')
j = result['jobs']
md.append('## 1. 센 job / 뺀 job\n')
md.append(f'- deploy가 이름에 들어간 job: {j["deploy_named_jobs_listed"]}, 센 job: {j["counted_jobs"]}, 뺀 job: {j["excluded_jobs"]}')
md.append(f'- 뺀 까닭별: {j["excluded_by_reason"] or "없음"}')
for e in excluded: md.append(f'  - job {e["job_id"]} (run {e["run_id"]}): {e["reason"]} / {e["detail"]}')
md.append(f'- 이름에 deploy가 없는 job(대상 아님): {j["jobs_not_named_deploy"]}')
md.append(f'- smoke 실행 {result["smoke_runs_total"]}번, 결과 {result["smoke_runs_by_outcome"]}, 로그의 smoke 시작 줄 {result["smoke_start_lines_in_logs"]}개')
md.append(f'- not yet 줄: 로그 전체 {result["notyet_lines_in_logs"]}개 / smoke 블록 안 {result["notyet_lines_in_smoke_runs"]}개\n')
md.append('## 2. smoke 실행 한 번 단위, 대상 종류별 최대 try (열 = 최대 try, 값 = smoke 실행 수)\n')
hdr = ['대상 종류'] + [str(t) for t in TRIES] + [f'>{MAXTRY}', '도달 못함(unreached)', 'unknown']
md.append(table([[k] + [per_run_kind[k].get(b, 0) for b in [str(t) for t in TRIES] + [f'>{MAXTRY}', 'unreached', 'unknown']] for k in KINDS], hdr))
md.append('\n(파일 종류는 한 실행 안의 파일 중 가장 늦은 try. 실패한 실행에서 실패 대상 뒤의 종류는 읽히지 않아 unreached.)\n')
md.append('smoke 실행 전체에서 어느 대상이든 가장 늦은 try:\n')
md.append(table([[b, overall.get(b, 0)] for b in [str(t) for t in TRIES] + [f'>{MAXTRY}']], ['가장 늦은 try', 'smoke 실행 수']))
md.append('\n## 2b. 개별 대상 단위 (참고)\n')
md.append(table([[k] + [per_target[k].get(b, 0) for b in [str(t) for t in TRIES] + [f'>{MAXTRY}']] + [per_target[k].get('unknown_zero_count(run without Smoke passed line)', 0)] for k in KINDS], ['대상 종류'] + [str(t) for t in TRIES] + [f'>{MAXTRY}', 'zero_count_unknown']))
md.append('\n(0열은 대상 수에서 not yet 있는 대상 수를 뺀 값: manifest·`/`는 도달한 실행마다 1, 파일은 Smoke passed 줄의 `N files`.)\n')
md.append('not yet가 한 번이라도 찍힌 대상의 마지막 try 뒤 읽기 결과:\n')
rows = []
for k in KINDS:
    for (t, o), c in sorted(final_after[k].items()): rows.append([k, t, o, c])
md.append(table(rows, ['대상 종류', '마지막 not yet try', '그 다음 읽기', '대상 수']))
md.append('\n## 3. 실패한 smoke 실행\n')
if failed:
    md.append(table([[r['run_id'], r['job_id'], r['date_utc'], r['smoke_start_utc'], r['fail_target'] or '(재시도 대상 아님/불명)', (r['targets'][r['fail_target']]['max_try'] if r['fail_target'] in r['targets'] else '-'),
                      'served snapshot is not the one this run built' if (r['fail_message'] or '').startswith('served snapshot is not the one') else '아님', r['fail_message'], r['outcome']] for r in failed],
                    ['run id', 'job id', '날짜(UTC)', 'smoke 시작(UTC)', '끝내 안 맞은 대상', '마지막 try', 'served snapshot 불일치', '메시지', '결과']))
else: md.append('없음')
md.append('\n## 4. 간격과 걸린 시간\n')
md.append(f'- 같은 대상의 연속 try 간격(초): {result["gaps_same_target_sec"]["stats"]}, 구간별 {dict(result["gaps_same_target_sec"]["hist"])}')
md.append(f'- 다른 대상 사이 인접 not yet 간격(초): {result["gaps_between_targets_sec"]["stats"]}, 구간별 {dict(result["gaps_between_targets_sec"]["hist"])}')
md.append(f'- 첫 not yet부터 smoke 끝(Smoke passed 줄 또는 AssertionError 줄)까지(초), not yet가 있는 smoke 실행: {result["sec_first_notyet_to_end_of_smoke"]["stats"]}')
md.append(f'  - 결과별: {result["sec_first_notyet_to_end_by_outcome"]}')
md.append(f'- 첫 not yet부터 마지막 not yet까지(초), 같은 실행(not yet 줄이 하나뿐인 실행은 0): {result["sec_first_to_last_notyet"]["stats"]}')
md.append(f'- 같은 값, not yet 줄이 2개 이상인 실행만: {result["sec_first_to_last_notyet_runs_with_2plus_lines"]["stats"]}')
md.append(f'- 한 대상의 첫 try부터 마지막 try까지(초), try가 2개 이상인 대상: {result["sec_first_to_last_notyet_per_target"]["stats"]}')
md.append('\n## 5. 이상한 점\n')
md.append(('\n'.join(f'- job {a["job_id"]}: {a["anomaly"]}' for a in log_anoms)) if log_anoms else '- 없음')
open(out_prefix + '.md', 'w').write('\n'.join(md) + '\n')
print(open(out_prefix + '.md').read())
