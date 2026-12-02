#!/usr/bin/env python3
"""fetch_logs.py WORKDIR : download the log of every job whose name contains 'deploy' (collect.yml, deploy.yml runs
listed by fetch_meta.py) into WORKDIR/logs/<job_id>.log. Writes WORKDIR/fetch-status.json (job_id -> status)."""
import json, subprocess, sys, os, time
work = sys.argv[1]
logs = os.path.join(work, 'logs'); os.makedirs(logs, exist_ok=True)
REPO = 'jihune/yukemuri'
status = {}
sp = os.path.join(work, 'fetch-status.json')
if os.path.exists(sp): status = json.load(open(sp))
jobs = []
for wf in ['collect.yml', 'deploy.yml']:
    for r in json.load(open(f'{work}/meta/runs-{wf}.json')):
        for j in json.load(open(f"{work}/meta/jobs-{r['id']}.json")):
            if 'deploy' in j['name'].lower():
                jobs.append((wf, r['id'], j['id'], j['name']))
print('jobs to fetch', len(jobs))
for wf, rid, jid, name in jobs:
    fn = os.path.join(logs, f'{jid}.log')
    if status.get(str(jid), {}).get('ok') and os.path.exists(fn):
        continue
    for attempt in range(4):
        p = subprocess.run(['gh', 'api', f'repos/{REPO}/actions/jobs/{jid}/logs'], capture_output=True)
        if p.returncode == 0 and p.stdout:
            open(fn, 'wb').write(p.stdout)
            status[str(jid)] = {'ok': True, 'bytes': len(p.stdout), 'run_id': rid, 'wf': wf}
            break
        err = p.stderr.decode('utf8', 'replace')[:300]
        status[str(jid)] = {'ok': False, 'rc': p.returncode, 'err': err, 'run_id': rid, 'wf': wf}
        if 'HTTP 410' in err or 'HTTP 404' in err:
            break
        time.sleep(2 ** (attempt + 1))
    json.dump(status, open(sp, 'w'))
json.dump(status, open(sp, 'w'))
print('ok', sum(1 for v in status.values() if v['ok']), 'failed', sum(1 for v in status.values() if not v['ok']))
