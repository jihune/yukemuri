# C11: download only the daily-check runs (usage.yml) created from <first day> to <last day> (UTC), for the
# exceededResources column of the day before (docs/C11-20261208.md, V5). Public GET only (api.github.com).
# Usage: python3 -I docs/evidence/c11-20261208/fetch-usage.py <out dir> <first day> <last day>
# Writes <out dir>/manifest.json (the same shape as c07r-20261123/fetch-logs.py) and <out dir>/logs/<run id>/<job id>.log.
import json
import re
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

REPO = 'jihune/yukemuri'
OUT = Path(sys.argv[1])
FIRST, LAST = date.fromisoformat(sys.argv[2]), date.fromisoformat(sys.argv[3])


def get(path, dest=None):
    # -f: an HTTP error (rate limit, 404) fails here instead of leaving the error body as a log.
    cmd = ['curl', '-sf', '-m', '120', '-L', 'https://api.github.com' + path]
    if dest:
        cmd += ['-o', str(dest)]
    out = subprocess.run(cmd, capture_output=True, check=True)
    return out.stdout if not dest else None


manifest = {'runs': []}
day = FIRST
while day <= LAST:
    page, found = 1, []
    while True:
        q = f'/repos/{REPO}/actions/workflows/usage.yml/runs?created={day}T00:00:00Z..{day}T23:59:59Z&per_page=100&page={page}'
        d = json.loads(get(q))
        found += d.get('workflow_runs', [])
        if len(found) >= d.get('total_count', 0) or not d.get('workflow_runs'):
            break
        page += 1
    for r in found:
        rec = {'workflow': 'usage.yml', 'run_id': r['id'], 'created_at': r['created_at'], 'event': r['event'],
               'conclusion': r['conclusion'], 'title': r['display_title'], 'jobs': []}
        for j in json.loads(get(f"/repos/{REPO}/actions/runs/{r['id']}/jobs?per_page=100")).get('jobs', []):
            (OUT / 'logs' / str(r['id'])).mkdir(parents=True, exist_ok=True)
            log = OUT / 'logs' / str(r['id']) / f"{j['id']}.log"
            if j['status'] == 'completed' and j['conclusion'] != 'skipped':
                get(f"/repos/{REPO}/actions/jobs/{j['id']}/logs", log)
                head = log.read_text(encoding='utf-8', errors='replace').lstrip('﻿')[:12]
                if not re.match(r'\d{4}-\d\d-\d\dT', head):
                    raise SystemExit(f'not a job log: {log}')
            rec['jobs'].append({'job_id': j['id'], 'name': j['name'], 'conclusion': j['conclusion'],
                                'started_at': j['started_at'], 'completed_at': j['completed_at'],
                                'log_file': str(log.relative_to(OUT)) if log.exists() else None})
        manifest['runs'].append(rec)
    day += timedelta(days=1)
(OUT / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding='utf-8')
print(len(manifest['runs']), 'runs')
