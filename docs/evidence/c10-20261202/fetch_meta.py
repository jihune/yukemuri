#!/usr/bin/env python3
"""fetch_meta.py WORKDIR : list runs (collect.yml, deploy.yml, lifecycle.yml) created >= 2026-11-01 and their jobs.
Writes WORKDIR/meta/runs-<wf>.json and WORKDIR/meta/jobs-<run_id>.json. Only `gh api` (REST)."""
import json, subprocess, sys, os, time
work = sys.argv[1]
meta = os.path.join(work, 'meta')
os.makedirs(meta, exist_ok=True)
REPO = 'jihune/yukemuri'
def gh(path, retries=4):
    for i in range(retries):
        p = subprocess.run(['gh', 'api', path], capture_output=True, text=True)
        if p.returncode == 0:
            return json.loads(p.stdout)
        time.sleep(2 ** (i + 1))
    raise RuntimeError('gh api failed: %s: %s' % (path, p.stderr[:300]))
for wf in ['collect.yml', 'deploy.yml', 'lifecycle.yml']:
    runs, page = [], 1
    while True:
        d = gh(f'repos/{REPO}/actions/workflows/{wf}/runs?per_page=100&page={page}&created=>=2026-11-01')
        got = d['workflow_runs']
        runs += got
        if len(got) < 100 or len(runs) >= d['total_count']:
            break
        page += 1
    ids = [r['id'] for r in runs]
    print(wf, 'total_count', d['total_count'], 'fetched', len(runs), 'unique', len(set(ids)), 'pages', page)
    json.dump(runs, open(os.path.join(meta, f'runs-{wf}.json'), 'w'))
    for r in runs:
        fn = os.path.join(meta, f"jobs-{r['id']}.json")
        if os.path.exists(fn):
            continue
        jobs, pg = [], 1
        while True:
            d = gh(f"repos/{REPO}/actions/runs/{r['id']}/jobs?per_page=100&page={pg}")
            jobs += d['jobs']
            if len(d['jobs']) < 100 or len(jobs) >= d['total_count']:
                break
            pg += 1
        json.dump(jobs, open(fn, 'w'))
print('done')
