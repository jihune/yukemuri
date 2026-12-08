#!/usr/bin/env python3
# ruff: noqa  (C11: the file is kept as the recount ran it; only this line was added)
"""C11 다시 세기 (독립 검산). 표준 라이브러리만. 실행: python3 -I recount_c11.py [--out DIR]
로그는 읽기 전용. 대조(통제)용 사본은 scratch 아래 ctrl/ 에 만든다."""
import argparse
import datetime as dt
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys

SCR = "/tmp/claude-0/s/468063003109/scratchpad/recount-c11"
ROOT1 = "/tmp/claude-0/s/468063003109/scratchpad/c11"
ROOT2 = "/tmp/claude-0/s/468063003109/scratchpad/c11-usage-early"

DAYS = ["2026-12-02", "2026-12-03", "2026-12-04", "2026-12-05", "2026-12-06", "2026-12-07", "2026-12-08"]
EARLY_DAYS = ["2026-11-%02d" % d for d in range(16, 31)] + ["2026-12-%02d" % d for d in range(1, 9)]
READS_PER_PAGE = 6100
SNAP_READS = 169000
L_CUT = 330000
O_CUT = 4500000
WIN_START = dt.time(0, 13, 0)
WIN_END = dt.time(0, 20, 0)

DEFAULT_OPT = dict(
    same_day=True,       # S_next must be on the same UTC day as S_i
    within="le",         # S_next - end <= gap_limit ('lt' : < gap_limit)
    gap_limit=1800,      # seconds ('30분'); other values only for what-if runs, not a rule reading
    next_cmp="gt",       # S_next is first Size line strictly after end ('ge': >=)
    other_start="size",  # 'other run started in (S_i,S_next)' measured by its Size line ('job_start' / 'created')
    snap_time="start",   # snapshot position = line ts - T ms ('line' : line ts)
    median="avg",        # even-count median: 'avg' / 'low' / 'high'
    nmax_days="range",   # days used for Nmax: whole V1 range ('with_intervals': only days that hold used intervals)
    r0_source="all",     # R0 from every Size line ('p1' : only runs with p>=1)
    window="open",       # backup window overlap: strict ('closed' : touching counts)
    day_of_run="size",   # run's day by Size line UTC day ('created' : created_at UTC day)
)


# ---------- parsing ----------
LINE_RE = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d+)?Z (.*)$")
SIZE_RE = re.compile(r"^reason=today (\d+) rows written, (\d+) read(?:;|$)")
SNAP_RE = re.compile(
    r"^Search snapshot ([0-9a-f]{16}): (\d+) hotels, (?:(published again from .+? \(same inputs\)), )?"
    r"(\d+) queries, (\d+) rows read, (\d+)ms$")


def pt(s):
    """ISO 'YYYY-MM-DDTHH:MM:SS[.fff]Z' -> naive UTC datetime (microsecond)"""
    s = s.rstrip("Z")
    if "." in s:
        a, f = s.split(".")
        return dt.datetime.strptime(a + "." + (f + "000000")[:6], "%Y-%m-%dT%H:%M:%S.%f")
    return dt.datetime.strptime(s, "%Y-%m-%dT%H:%M:%S")


def iso(d):
    return None if d is None else d.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def day_of(d):
    return d.strftime("%Y-%m-%d")


def read_lines(path):
    with open(path, encoding="utf-8-sig") as f:
        txt = f.read()
    out = []
    for ln in txt.split("\n"):
        ln = ln.rstrip("\r")
        m = LINE_RE.match(ln)
        if m:
            ts = pt(m.group(1) + (m.group(2) or "") + "Z")
            out.append((ts, m.group(3)))
    return out


def load_manifest(root):
    with open(os.path.join(root, "manifest.json"), encoding="utf-8") as f:
        return json.load(f)["runs"]


def page_counts(lines):
    c = {"done": 0, "retry": 0, "failed": 0}
    for ts, c_ in lines:
        if c_.startswith("{") and '"url"' in c_:
            try:
                d = json.loads(c_)
            except Exception:
                continue
            if not isinstance(d, dict) or "sourceDiagnostic" in d:
                continue
            if "url" in d and d.get("status") in c:
                c[d["status"]] += 1
    return c


def parse_usage_rows(lines):
    rows = []
    for ts, c in lines:
        if c.startswith("| 20"):
            cells = c.split("|")
            if len(cells) < 10:
                continue
            def num(x):
                x = x.strip().split(" ")[0].replace(",", "")
                return float(x) if "." in x else int(x)
            rows.append(dict(date=cells[1].strip(), worker_req_this=num(cells[3]), errors=num(cells[4]),
                             cpu_p50=num(cells[5]), cpu_p99=num(cells[6]), exceeded=num(cells[7]),
                             other=cells[8].strip(), d1_read=num(cells[9])))
    return rows


# ---------- load everything ----------
def load_all(root1, root2):
    data = dict(runs=[], snaps=[], usage={})
    for run in load_manifest(root1):
        wf = run["workflow"]
        if wf == "usage.yml":
            for j in run["jobs"]:
                if j["log_file"]:
                    rows = parse_usage_rows(read_lines(os.path.join(root1, j["log_file"])))
                    data["usage"].setdefault(day_of(pt(run["created_at"])), []).append(
                        dict(run_id=run["run_id"], created=run["created_at"], rows=rows, folder=1))
            continue
        # snapshot lines in every job log of collect/deploy/lifecycle
        for j in run["jobs"]:
            if not j["log_file"]:
                continue
            lines = read_lines(os.path.join(root1, j["log_file"]))
            for ts, c in lines:
                m = SNAP_RE.match(c)
                if m:
                    sid, hot, again, q, n, t = m.groups()
                    data["snaps"].append(dict(
                        id=sid, run_id=run["run_id"], workflow=wf, job=j["name"], line_ts=ts,
                        hotels=int(hot), again=bool(again), queries=int(q), N=int(n), T_ms=int(t),
                        start=ts - dt.timedelta(milliseconds=int(t))))
        if wf != "collect.yml":
            continue
        cj = [j for j in run["jobs"] if j["name"] == "collect"]
        sj = [j for j in run["jobs"] if j["name"] == "snapshot / deploy"]
        assert len(cj) == 1, run["run_id"]
        cj = cj[0]
        sj = sj[0] if sj else None
        rec = dict(run_id=run["run_id"], created=pt(run["created_at"]), conclusion=run["conclusion"],
                   job_started=pt(cj["started_at"]), collect_end=pt(cj["completed_at"]),
                   snap_conclusion=(sj["conclusion"] if sj else None),
                   snap_end=(pt(sj["completed_at"]) if sj else None), size=None, p=None, counts=None,
                   collect_log=None)
        if cj["log_file"]:
            lines = read_lines(os.path.join(root1, cj["log_file"]))
            rec["collect_log"] = os.path.join(root1, cj["log_file"])
            sizes = [(ts, SIZE_RE.match(c)) for ts, c in lines if SIZE_RE.match(c)]
            assert len(sizes) <= 1, (run["run_id"], len(sizes))
            if sizes:
                ts, m = sizes[0]
                rec["size"] = dict(S=ts, written=int(m.group(1)), R=int(m.group(2)))
            rec["counts"] = page_counts(lines)
            rec["p"] = sum(rec["counts"].values())
        if sj is not None and sj["conclusion"] == "success":
            rec["end"] = rec["snap_end"]
            rec["end_src"] = "snapshot / deploy"
        else:
            rec["end"] = rec["collect_end"]
            rec["end_src"] = "collect"
        data["runs"].append(rec)
    for run in load_manifest(root2):
        for j in run["jobs"]:
            if j["log_file"]:
                rows = parse_usage_rows(read_lines(os.path.join(root2, j["log_file"])))
                data["usage"].setdefault(day_of(pt(run["created_at"])), []).append(
                    dict(run_id=run["run_id"], created=run["created_at"], rows=rows, folder=2))
    return data


# ---------- analysis ----------
def med(vals, how):
    s = sorted(vals)
    n = len(s)
    if n == 0:
        return None
    if how == "avg":
        return statistics.median(s)
    if how == "low":
        return s[(n - 1) // 2]
    return s[n // 2]


def v1_eval(pool, opt):
    """pool: list of used intervals. windows: last 3 / 5 / 7 days."""
    res = dict(pool_count=len(pool))
    chosen = None
    for k in (3, 5, 7):
        days = DAYS[-k:]
        q = [x for x in pool if x["day"] in days]
        if len(q) >= 10:
            chosen = (k, days, q)
            break
    if chosen is None:
        k, days = 7, DAYS
        q = [x for x in pool if x["day"] in days]
        error = True
    else:
        k, days, q = chosen
        error = False
    res.update(window_days=k, days_range=[days[0], days[-1]], widened=(k > 3), n_used=len(q))
    if q:
        A = max(x["a"] for x in q)
        M = med([x["a"] for x in q], opt["median"])
        argmax = [x["run_id"] for x in q if x["a"] == A]
        res.update(A=A, median=M, twoM=2 * M, A_run_ids=argmax)
        if A <= READS_PER_PAGE:
            ver = ("KEEP", None)
        elif A <= 2 * M:
            ver = ("RAISE", math.ceil(A / 100) * 100)
        else:
            ver = ("OUTLIER", None)
        res["would_be"] = ver[0]
        res["would_be_value"] = ver[1]
    else:
        res.update(A=None, median=None, twoM=None, A_run_ids=[], would_be=None, would_be_value=None)
        ver = ("ERROR", None)
    if error:
        res["verdict"] = "ERROR"
        res["value"] = None
    else:
        res["verdict"], res["value"] = ver
    return res


def analyze(root1, root2, opt=None, detail=True):
    opt = dict(DEFAULT_OPT, **(opt or {}))
    data = load_all(root1, root2)
    runs = data["runs"]
    snaps = data["snaps"]
    for r in runs:
        r["day"] = day_of(r["size"]["S"]) if (r["size"] and opt["day_of_run"] == "size") else day_of(r["created"])
    sized = [r for r in runs if r["size"]]
    sized.sort(key=lambda r: r["size"]["S"])

    # --- daily R0
    days_out = {}
    for D in DAYS:
        rs = [r for r in sized if day_of(r["size"]["S"]) == D and (opt["r0_source"] == "all" or r["p"] >= 1)]
        days_out[D] = dict(R0=(rs[0]["size"]["R"] if rs else None),
                           R0_time=(iso(rs[0]["size"]["S"]) if rs else None),
                           R0_run=(rs[0]["run_id"] if rs else None))
        days_out[D]["in_L"] = bool(rs) and rs[0]["size"]["R"] < L_CUT
    L = [D for D in DAYS if days_out[D]["in_L"]]

    # --- intervals
    cands = []
    for r in sized:
        if r["p"] < 1:
            continue
        S_i, R_i, end = r["size"]["S"], r["size"]["R"], r["end"]
        if opt["next_cmp"] == "gt":
            nxt = next((x for x in sized if x["size"]["S"] > end), None)
        else:
            nxt = next((x for x in sized if x["size"]["S"] >= end), None)
        reasons = []
        rec = dict(run_id=r["run_id"], day=day_of(S_i), S_i=S_i, R_i=R_i, p=r["p"], counts=r["counts"],
                   end=end, end_src=r["end_src"], S_next=None, R_next=None, next_run_id=None, gap_s=None,
                   snap_sum=None, snap_lines=[], dR=None, a=None, collect_log=r["collect_log"])
        if nxt is not None:
            rec.update(S_next=nxt["size"]["S"], R_next=nxt["size"]["R"], next_run_id=nxt["run_id"])
            rec["gap_s"] = (nxt["size"]["S"] - end).total_seconds()
            if opt["same_day"] and day_of(nxt["size"]["S"]) != day_of(S_i):
                reasons.append("S_next가 다른 UTC 날(%s)" % day_of(nxt["size"]["S"]))
        else:
            reasons.append("다음 Size 줄 없음")
        if nxt is not None and not (opt["same_day"] and day_of(nxt["size"]["S"]) != day_of(S_i)):
            g = rec["gap_s"]
            ok30 = (g <= opt["gap_limit"]) if opt["within"] == "le" else (g < opt["gap_limit"])
            if not ok30:
                reasons.append("끝난 뒤 %.1f초(%.1f분)에 다음 Size 줄: 30분 초과" % (g, g / 60))
            # other run with pages started inside (S_i, S_next)
            for o in sized:
                if o is r or o["p"] < 1 or o["run_id"] == nxt["run_id"]:
                    continue
                if opt["other_start"] == "size":
                    st = o["size"]["S"]
                elif opt["other_start"] == "job_start":
                    st = o["job_started"]
                else:
                    st = o["created"]
                if S_i < st < nxt["size"]["S"]:
                    reasons.append("사이에 쪽 받은 다른 실행 %s" % o["run_id"])
            # snapshots, dR, a
            lo, hi = S_i, nxt["size"]["S"]
            sl = []
            for s in snaps:
                pos = s["start"] if opt["snap_time"] == "start" else s["line_ts"]
                if lo <= pos < hi:
                    sl.append(s)
            rec["snap_lines"] = [dict(id=s["id"], run_id=s["run_id"], workflow=s["workflow"], again=s["again"],
                                      N=s["N"], start=iso(s["start"]), line_ts=iso(s["line_ts"])) for s in sl]
            rec["snap_sum"] = sum(s["N"] for s in sl)
            rec["dR"] = nxt["size"]["R"] - R_i
            rec["a"] = (rec["dR"] - rec["snap_sum"]) / r["p"]
        if r["p"] < 20:
            reasons.append("p=%d < 20" % r["p"])
        rec["reasons"] = reasons
        rec["used1"] = not reasons
        # stage 2
        rec["backup_overlap"] = False
        if rec["S_next"] is not None:
            ws = dt.datetime.combine(S_i.date(), WIN_START)
            we = dt.datetime.combine(S_i.date(), WIN_END)
            if opt["window"] == "open":
                rec["backup_overlap"] = S_i < we and rec["S_next"] > ws
            else:
                rec["backup_overlap"] = S_i <= we and rec["S_next"] >= ws
        rec["in_L_day"] = rec["day"] in L
        rec["used2"] = rec["used1"] and not rec["backup_overlap"]
        rec["used3"] = rec["used2"] and not rec["in_L_day"]
        cands.append(rec)

    pool1 = [x for x in cands if x["used1"]]
    pool2 = [x for x in cands if x["used2"]]
    pool3 = [x for x in cands if x["used3"]]
    v1 = {"stage1": v1_eval(pool1, opt), "stage2": v1_eval(pool2, opt), "stage3": v1_eval(pool3, opt)}

    # --- usage tables (T, E)
    usage_rows = {}
    for D in EARLY_DAYS:
        nxt_day = (dt.datetime.strptime(D, "%Y-%m-%d") + dt.timedelta(days=1)).strftime("%Y-%m-%d")
        found = None
        for u in data["usage"].get(nxt_day, []):
            for row in u["rows"]:
                if row["date"] == D:
                    found = dict(row, usage_run=u["run_id"], folder=u["folder"])
        usage_rows[D] = found
    for D in DAYS:
        u = usage_rows.get(D)
        days_out[D]["T"] = u["d1_read"] if u else None
        days_out[D]["in_O"] = bool(u) and u["d1_read"] >= O_CUT and D != "2026-12-08"
        days_out[D]["E"] = u["exceeded"] if u else None
        days_out[D]["cpu_p99"] = u["cpu_p99"] if u else None
        days_out[D]["worker_req_this"] = u["worker_req_this"] if u else None
    O = [D for D in DAYS if days_out[D]["in_O"]]

    # --- per-day pages / snapshots
    for D in DAYS:
        rs = [r for r in runs if r["size"] and r["day"] == D]
        days_out[D]["runs_with_size"] = len(rs)
        days_out[D]["pages_sum"] = sum(r["p"] for r in rs)
        days_out[D]["runs_with_pages"] = sum(1 for r in rs if r["p"] >= 1)
        sd = [s for s in snaps if day_of(s["start"]) == D]
        new = [s for s in sd if not s["again"]]
        again = [s for s in sd if s["again"]]
        days_out[D]["new_snap_count"] = len(new)
        days_out[D]["new_snap_reads_sum"] = sum(s["N"] for s in new)
        days_out[D]["new_snap_Nmax"] = max((s["N"] for s in new), default=None)
        days_out[D]["again_snap_count"] = len(again)
        days_out[D]["again_snap_N"] = [s["N"] for s in again]
        for st, pool in (("stage1", pool1), ("stage2", pool2), ("stage3", pool3)):
            av = [x["a"] for x in pool if x["day"] == D]
            days_out[D]["used_%s_count" % st] = len(av)
            days_out[D]["used_%s_a_median" % st] = med(av, opt["median"]) if av else None
            days_out[D]["used_%s_a_max" % st] = max(av) if av else None

    # --- V2 (stage 3 days; also per stage)
    def v2_for(v1res, pool):
        k = v1res["window_days"]
        days = DAYS[-k:]
        if opt["nmax_days"] == "with_intervals":
            days = [d for d in days if any(x["day"] == d for x in pool)]
        elif opt["nmax_days"] == "last3":
            days = DAYS[-3:]
        new = [s for s in snaps if day_of(s["start"]) in days and not s["again"]]
        if not new:
            return dict(days_range=None, Nmax=None, verdict=None, value=None)
        Nmax = max(s["N"] for s in new)
        keep = Nmax * 1.05 <= SNAP_READS
        return dict(days_range=[days[0], days[-1]], days=days, Nmax=Nmax, Nmax_times_1_05=Nmax * 1.05,
                    Nmax_snapshot_ids=[s["id"] for s in new if s["N"] == Nmax],
                    verdict="KEEP" if keep else "RAISE",
                    value=None if keep else math.ceil(Nmax * 1.05 / 1000) * 1000)
    v2 = {"stage1": v2_for(v1["stage1"], pool1), "stage2": v2_for(v1["stage2"], pool2),
          "stage3": v2_for(v1["stage3"], pool3)}
    again_all = [dict(id=s["id"], run_id=s["run_id"], workflow=s["workflow"], N=s["N"], start=iso(s["start"]))
                 for s in snaps if s["again"]]
    flag = [a for a in again_all if a["N"] > 1000]

    # --- V3
    v1s3 = v1["stage3"]["verdict"]
    notL = [D for D in O if D not in L]
    if len(O) == 0:
        v3 = "NONE"
    elif v1s3 == "RAISE":
        v3 = "RAISE"
    elif v1s3 in ("KEEP", "ERROR") and not notL:
        v3 = "BACKUP"
    elif notL:
        v3 = "UNEXPLAINED"
    else:
        v3 = "OUTLIER"
    v3d = dict(verdict=v3, O=O, L=L, O_and_L=[D for D in O if D in L], O_not_L=notL, v1_stage3=v1s3)
    if v3 == "UNEXPLAINED":
        v3d["unexplained_detail"] = {}
        for D in notL:
            ints = [x for x in cands if x["day"] == D and x["dR"] is not None]
            sdR = sum(x["dR"] for x in ints)
            v3d["unexplained_detail"][D] = dict(T=days_out[D]["T"], R0=days_out[D]["R0"], sum_dR=sdR,
                                                T_minus_R0_minus_sum_dR=days_out[D]["T"] - days_out[D]["R0"] - sdR)

    out = dict(opt=opt, days=days_out, L=L, O=O, v1=v1, v2=v2, v3=v3d,
               again_snapshots=again_all, again_over_1000=flag,
               n_cands=len(cands), n_stage1=len(pool1), n_stage2=len(pool2), n_stage3=len(pool3),
               usage_rows=usage_rows, n_runs_sized=len(sized), n_runs_total=len(runs),
               n_snaps=len(snaps), n_snaps_new=sum(1 for s in snaps if not s["again"]))
    if detail:
        out["runs"] = [dict(run_id=r["run_id"], day=r["day"], created=iso(r["created"]),
                            conclusion=r["conclusion"], S=(iso(r["size"]["S"]) if r["size"] else None),
                            R=(r["size"]["R"] if r["size"] else None), p=r["p"], counts=r["counts"],
                            end=iso(r["end"]), end_src=r["end_src"]) for r in runs]
        out["intervals"] = [dict(x, S_i=iso(x["S_i"]), end=iso(x["end"]), S_next=iso(x["S_next"]))
                            for x in cands]
        out["snapshots"] = [dict(id=s["id"], run_id=s["run_id"], workflow=s["workflow"], job=s["job"],
                                 again=s["again"], N=s["N"], hotels=s["hotels"], queries=s["queries"],
                                 start=iso(s["start"]), line_ts=iso(s["line_ts"])) for s in snaps]
    return out


# ---------- brief view of a result (for comparisons) ----------
def brief(res):
    b = {}
    for st in ("stage1", "stage2", "stage3"):
        v = res["v1"][st]
        b[st] = dict(n_pool=v["pool_count"], days=v["days_range"], widened=v["widened"], n_used=v["n_used"],
                     A=v["A"], M=v["median"], verdict=v["verdict"], value=v["value"])
    b["V2_stage3"] = {k: res["v2"]["stage3"].get(k) for k in ("days_range", "Nmax", "verdict", "value")}
    b["V3"] = res["v3"]["verdict"]
    b["L"] = res["L"]
    b["O"] = res["O"]
    return b


def diff_dict(a, b, path=""):
    out = []
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                out.append((path + "/" + str(k), a.get(k, "<없음>"), b.get(k, "<없음>")))
            else:
                out += diff_dict(a[k], b[k], path + "/" + str(k))
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            out.append((path + "[len]", len(a), len(b)))
        for i, (x, y) in enumerate(zip(a, b)):
            out += diff_dict(x, y, "%s[%d]" % (path, i))
    else:
        if a != b:
            out.append((path, a, b))
    return out


# ---------- controls ----------
def copy_logs(dst):
    if os.path.exists(dst):
        shutil.rmtree(dst)
    shutil.copytree(ROOT1, dst)


def sh_diff(a, b):
    p = subprocess.run(["diff", a, b], capture_output=True, text=True)
    lines = p.stdout.split("\n")
    changed = [l for l in lines if l.startswith("<") or l.startswith(">")]
    hunks = [l for l in lines if l and l[0].isdigit()]
    return dict(exit=p.returncode, hunk_headers=hunks, hunk_count=len(hunks), changed_line_count_lt_gt=len(changed),
                diff_head=[l[:200] for l in changed[:6]])


def replace_one_line(path, line_pred, old, new):
    """Replace `old` by `new` in exactly one line (the first line satisfying line_pred). Bytes mode."""
    with open(path, "rb") as f:
        raw = f.read()
    lines = raw.split(b"\n")
    hit = None
    for i, ln in enumerate(lines):
        if line_pred(ln) and old in ln:
            hit = i
            break
    assert hit is not None, "no target line"
    assert lines[hit].count(old) == 1, lines[hit].count(old)
    lines[hit] = lines[hit].replace(old, new)
    with open(path, "wb") as f:
        f.write(b"\n".join(lines))
    return hit + 1


def control_a(base, tgt_run_id=None, tag="a"):
    tgt = None
    for x in base["intervals"]:
        if (tgt_run_id is None and x["used3"]) or x["run_id"] == tgt_run_id:
            tgt = x
            break
    d = os.path.join(SCR, "ctrl", tag, "c11")
    copy_logs(d)
    rel = os.path.relpath(tgt["collect_log"], ROOT1)
    newlog = os.path.join(d, rel)
    # break the status key of the first done-page line (non-diagnostic)
    def is_page(ln):
        return b'{"url"' in ln and b"sourceDiagnostic" not in ln and b'"status": "done"' in ln
    lineno = replace_one_line(newlog, is_page, b'"status": "done"', b'"statuX": "done"')
    dif = sh_diff(tgt["collect_log"], newlog)
    res = analyze(d, ROOT2)
    ints = {x["run_id"]: x for x in res["intervals"]}
    moved = []
    unmoved_ok = True
    for rid, x in {x["run_id"]: x for x in base["intervals"]}.items():
        y = ints[rid]
        dd = diff_dict(x, y)
        dd = [t for t in dd if not t[0].startswith("/collect_log")]
        if rid == tgt["run_id"]:
            moved = dd
        elif dd:
            unmoved_ok = False
            moved.append(("OTHER " + str(rid), dd))
    tgt_after = ints[tgt["run_id"]]
    out = dict(
        target_run_id=tgt["run_id"], target_day=tgt["day"], target_log=tgt["collect_log"], copy_log=newlog,
        broken_line_number=lineno, diff_vs_original=dif,
        p_before=tgt["p"], p_after=tgt_after["p"], a_before=tgt["a"], a_after=tgt_after["a"],
        a_expected_after=(tgt["dR"] - tgt["snap_sum"]) / (tgt["p"] - 1),
        a_delta=tgt_after["a"] - tgt["a"],
        target_field_changes=[dict(path=t[0], before=t[1], after=t[2]) for t in moved if not str(t[0]).startswith("OTHER")],
        other_intervals_all_identical=unmoved_ok,
        other_intervals_changes=[t for t in moved if str(t[0]).startswith("OTHER")],
        n_intervals_compared=len(base["intervals"]),
        day_pages_sum_before=base["days"][tgt["day"]]["pages_sum"], day_pages_sum_after=res["days"][tgt["day"]]["pages_sum"],
        other_days_pages_sum_identical=all(base["days"][D]["pages_sum"] == res["days"][D]["pages_sum"] for D in DAYS if D != tgt["day"]),
        brief_before=brief(base), brief_after=brief(res),
    )
    return out


def control_b(base):
    """Edit earliest Size line read of a day. cases: (day, new_read)."""
    cases = []
    first = {}
    for D in DAYS:
        first[D] = base["days"][D]["R0_run"]
    runs_by_id = {r["run_id"]: r for r in base["runs"]}
    # collect log path of a run
    m = load_manifest(ROOT1)
    logp = {}
    for run in m:
        if run["workflow"] == "collect.yml":
            for j in run["jobs"]:
                if j["name"] == "collect":
                    logp[run["run_id"]] = os.path.join(ROOT1, j["log_file"])
    results = []
    for D, newv in [("2026-12-02", 340000), ("2026-12-02", 320000), ("2026-12-04", 340000), ("2026-12-04", 320000),
                    ("2026-12-06", 340000), ("2026-12-06", 320000)]:
        rid = first[D]
        r0 = base["days"][D]["R0"]
        d = os.path.join(SCR, "ctrl", "b_%s_%d" % (D, newv), "c11")
        copy_logs(d)
        rel = os.path.relpath(logp[rid], ROOT1)
        newlog = os.path.join(d, rel)
        old = (" %d read" % r0).encode()
        new = (" %d read" % newv).encode()
        lineno = replace_one_line(newlog, lambda ln: ln.split(b"Z ", 1)[-1].startswith(b"reason=today "), old, new)
        dif = sh_diff(logp[rid], newlog)
        res = analyze(d, ROOT2)
        n3_before = sum(1 for x in base["intervals"] if x["day"] == D and x["used3"])
        n3_after = sum(1 for x in res["intervals"] if x["day"] == D and x["used3"])
        n1_before = sum(1 for x in base["intervals"] if x["day"] == D and x["used1"])
        n1_after = sum(1 for x in res["intervals"] if x["day"] == D and x["used1"])
        # which other days change at all in L / stage3 membership
        other_days_same = all(
            sum(1 for x in base["intervals"] if x["day"] == E and x["used3"]) ==
            sum(1 for x in res["intervals"] if x["day"] == E and x["used3"]) and
            base["days"][E]["R0"] == res["days"][E]["R0"] and base["days"][E]["in_L"] == res["days"][E]["in_L"]
            for E in DAYS if E != D)
        results.append(dict(
            day=D, run_id=rid, original_R0=r0, new_R0=newv, edited_line_number=lineno, diff_vs_original=dif,
            copy_log=newlog,
            R0_after=res["days"][D]["R0"], in_L_before=base["days"][D]["in_L"], in_L_after=res["days"][D]["in_L"],
            L_before=base["L"], L_after=res["L"],
            stage1_used_intervals_day_before=n1_before, stage1_used_intervals_day_after=n1_after,
            stage3_used_intervals_day_before=n3_before, stage3_used_intervals_day_after=n3_after,
            other_days_unchanged=other_days_same,
            brief_before=brief(base)["stage3"], brief_after=brief(res)["stage3"], V3_after=res["v3"]["verdict"]))
    return results


# ---------- ambiguity re-runs ----------
SENS = [
    ("same_day", False, "다음 Size 줄이 다른 UTC 날이어도 S_next로 쓰기(규칙은 '같은 UTC 날'이라고 적음)"),
    ("within", "lt", "'30분 이내'를 1800초 미만으로 읽기(기본은 1800초 이하)"),
    ("next_cmp", "ge", "'끝난 시각보다 뒤'를 이상(>=)으로 읽기(기본은 초과)"),
    ("other_start", "job_start", "'사이에 시작한 다른 실행'을 collect job started_at 으로 읽기(기본은 그 실행의 Size 줄 시각)"),
    ("other_start", "created", "'사이에 시작한 다른 실행'을 실행 created_at 으로 읽기"),
    ("snap_time", "line", "스냅숏 위치를 줄의 시각(끝난 시각)으로 읽기(기본은 줄 시각에서 T ms를 뺀 시작 시각)"),
    ("median", "low", "짝수 개일 때 중앙값을 아래쪽 값으로 읽기(기본은 두 값의 평균)"),
    ("median", "high", "짝수 개일 때 중앙값을 위쪽 값으로 읽기"),
    ("nmax_days", "with_intervals", "Nmax 날을 '값으로 쓰인 구간이 있는 날'로만 좁혀 읽기(기본은 V1이 쓴 날 범위 전체)"),
    ("r0_source", "p1", "R0를 쪽 받은 실행의 Size 줄에서만 잡기(규칙은 쪽 0인 실행도 센다고 적음)"),
    ("nmax_days", "last3", "Nmax 날을 마지막 사흘(12-06~12-08)로 읽기"),
    ("window", "closed", "백업 창 겹침에서 경계가 맞닿는 것도 겹침으로 읽기"),
    ("day_of_run", "created", "실행의 날을 created_at 의 UTC 날로 읽기(기본은 Size 줄의 UTC 날)"),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=SCR)
    a = ap.parse_args()
    base = analyze(ROOT1, ROOT2)
    sens = []
    bb = brief(base)
    base_ints = {x["run_id"]: x for x in base["intervals"]}
    for key, val, desc in SENS:
        r = analyze(ROOT1, ROOT2, {key: val}, detail=True)
        br = brief(r)
        d = diff_dict(bb, br)
        # interval-level difference in used flags
        ints = {x["run_id"]: x for x in r["intervals"]}
        flag_diff = [rid for rid in base_ints if rid in ints and
                     (base_ints[rid]["used1"], base_ints[rid]["used2"], base_ints[rid]["used3"]) !=
                     (ints[rid]["used1"], ints[rid]["used2"], ints[rid]["used3"])]
        a_diff = [rid for rid in base_ints if rid in ints and base_ints[rid]["a"] != ints[rid]["a"]]
        day_diff = [D for D in DAYS if r["days"][D]["R0"] != base["days"][D]["R0"] or r["days"][D]["pages_sum"] != base["days"][D]["pages_sum"]]
        sens.append(dict(key=key, value=val, meaning=desc, same_result=(not d),
                         verdicts_same_ignoring_M_and_day_labels=all(t[0].endswith("/M") or t[0].endswith("days_range[0]") for t in d),
                         brief_differences=[dict(path=t[0], base=t[1], alt=t[2]) for t in d],
                         intervals_whose_used_flags_changed=flag_diff, intervals_whose_a_changed=a_diff,
                         days_whose_R0_or_pages_changed=day_diff))
    ca = control_a(base)
    ca2 = control_a(base, tgt_run_id=base["v1"]["stage3"]["A_run_ids"][0], tag="a_Aint")
    cb = control_b(base)

    # early period table
    early = []
    for D in EARLY_DAYS:
        u = base["usage_rows"][D]
        early.append(dict(day=D, E=(u["exceeded"] if u else None), T=(u["d1_read"] if u else None),
                          cpu_p99=(u["cpu_p99"] if u else None), worker_req_this=(u["worker_req_this"] if u else None),
                          usage_run=(u["usage_run"] if u else None)))
    over = dict(E_positive=[e["day"] for e in early if e["E"] is not None and e["E"] > 0],
                T_ge_4_5M=[e["day"] for e in early if e["T"] is not None and e["T"] >= O_CUT],
                both=[e["day"] for e in early if e["E"] and e["E"] > 0 and e["T"] is not None and e["T"] >= O_CUT],
                E_positive_only=[e["day"] for e in early if e["E"] and e["E"] > 0 and not (e["T"] is not None and e["T"] >= O_CUT)],
                T_only=[e["day"] for e in early if (e["E"] in (0, None)) and e["T"] is not None and e["T"] >= O_CUT])
    base["early_period"] = dict(days=early, over=over)

    # what-if (NOT a rule reading): looser 30-minute limit, to show how close the ERROR verdict sits
    whatif = []
    for lim in (1900, 2100):
        r = analyze(ROOT1, ROOT2, {"gap_limit": lim})
        whatif.append(dict(gap_limit_s=lim, brief=brief(r),
                           added_to_stage1=[x["run_id"] for x in r["intervals"] if x["used1"] and not base_ints[x["run_id"]]["used1"]],
                           added_to_stage3=[x["run_id"] for x in r["intervals"] if x["used3"] and not base_ints[x["run_id"]]["used3"]],
                           V3=r["v3"]["verdict"]))
    base["what_if_looser_30min"] = whatif
    near = [dict(run_id=x["run_id"], day=x["day"], S_i=x["S_i"], gap_s=x["gap_s"], p=x["p"], a=x["a"], in_L_day=x["in_L_day"])
            for x in base["intervals"] if x["gap_s"] is not None and 1800 < x["gap_s"] <= 2100 and x["p"] >= 20]
    base["near_miss_30min"] = near

    # compact lists
    def row(x, why=None):
        return dict(run_id=x["run_id"], day=x["day"], S_i=x["S_i"], S_next=x["S_next"], next_run_id=x["next_run_id"],
                    p=x["p"], dR=x["dR"], snap_sum=x["snap_sum"], a=x["a"], gap_s=x["gap_s"], why=why)
    base["pool"] = dict(
        stage1_used=[row(x) for x in base["intervals"] if x["used1"]],
        stage1_excluded=[row(x, x["reasons"]) for x in base["intervals"] if not x["used1"]],
        stage2_excluded_backup=[row(x, "00:13-00:20Z 창과 겹침") for x in base["intervals"] if x["used1"] and x["backup_overlap"]],
        stage3_excluded_L_day=[row(x, "백업 미완료 날(R0<330,000)") for x in base["intervals"] if x["used2"] and x["in_L_day"]],
        stage3_used=[row(x) for x in base["intervals"] if x["used3"]],
        L_day_intervals_already_excluded_at_stage1=[row(x, x["reasons"]) for x in base["intervals"] if x["in_L_day"] and not x["used1"]],
    )
    again_in_interval = [x["run_id"] for x in base["intervals"] if any(l["again"] for l in x["snap_lines"])]
    sd = {(x["key"], x["value"]): x for x in sens}
    def same(key, val):
        return sd[(key, val)]["same_result"]
    base["rule_ambiguities"] = [
        dict(id=1, rule="'(S_i,S_next) 사이에 시작한 다른 실행 가운데 쪽을 받은 것이 없다'",
             reading="다른 실행의 Size 줄 시각이 (S_i,S_next) 안에 드는지(실행 하나는 한 점, p>=1인 실행만)",
             alternatives="collect job started_at, run created_at (S_next를 낳은 실행은 뺌)",
             same_result=same("other_start", "job_start") and same("other_start", "created"),
             note="S_next를 낳은 실행까지 세면 모든 구간이 빠지므로 규칙의 뜻이 아니라고 보고 돌리지 않았다"),
        dict(id=2, rule="'같은 UTC 날의 다음 Size 줄'", reading="다음 Size 줄이 다른 UTC 날이면 S_next 없음",
             alternatives="날 구분 없이 다음 Size 줄", same_result=same("same_day", False)),
        dict(id=3, rule="'30분 이내'", reading="S_next - 끝난 시각 <= 1800초, 끝난 시각은 manifest completed_at(초 단위)",
             alternatives="1800초 미만", same_result=same("within", "lt"),
             note="규칙 읽기와 무관하게 30분 바로 위에 있는 구간이 있다(12-02 03:47 실행 1804.8초). 규칙 밖 what-if로 한도를 1,900초로 넓히면 12-06 02:47 구간(1876.5초)이 들어와 3단계 풀이 10개가 되어 ERROR가 RAISE(8,900)로 바뀐다. 3단계 ERROR는 이 문턱에 민감하다.",
             what_if=whatif),
        dict(id=4, rule="'끝난 시각보다 뒤에 처음 나오는 Size 줄'", reading="엄격히 뒤(>)", alternatives="이상(>=)",
             same_result=same("next_cmp", "ge")),
        dict(id=5, rule="'시작 시각은 줄의 시각에서 T ms를 뺀 값'", reading="구간 판정에 시작 시각 사용",
             alternatives="줄의 시각(끝난 시각) 사용", same_result=same("snap_time", "line"),
             note="다시 쓴 스냅숏 줄(N=10)이 드는 구간 수: %d (포함·제외 어느 쪽이어도 같음)" % len(again_in_interval)),
        dict(id=6, rule="'중앙값'(짝수 개일 때)", reading="가운데 두 값의 평균", alternatives="아래쪽 값, 위쪽 값",
             same_result=(sd[("median", "low")]["verdicts_same_ignoring_M_and_day_labels"] and sd[("median", "high")]["verdicts_same_ignoring_M_and_day_labels"]),
             note="1·2단계 M만 8,722.65~8,723.61로 움직이고 판정(RAISE 9,500)은 같다. 3단계는 9개(홀수)라 영향 없음"),
        dict(id=7, rule="V2 'V1이 쓴 날들'", reading="V1 창의 날 범위 전체(ERROR이면 이레 전체)",
             alternatives="값으로 쓰인 구간이 있는 날만, 마지막 사흘만",
             same_result=(sd[("nmax_days", "with_intervals")]["brief_differences"][0]["path"] == "/V2_stage3/days_range[0]"
                          and len(sd[("nmax_days", "with_intervals")]["brief_differences"]) == 1
                          and len(sd[("nmax_days", "last3")]["brief_differences"]) == 1),
             note="날 범위 표기만 달라지고 Nmax=161,328, RAISE, 170,000은 같다"),
        dict(id=8, rule="R0 '쪽이 0인 실행의 줄도 센다'", reading="모든 Size 줄", alternatives="p>=1 실행의 줄만",
             same_result=same("r0_source", "p1")),
        dict(id=9, rule="2단계 창 겹침 경계", reading="S_i < 창 끝 이고 S_next > 창 시작", alternatives="맞닿아도 겹침",
             same_result=same("window", "closed"), note="이번 자료에서는 창과 겹친 구간이 없다(2단계 제외 0개)"),
        dict(id=10, rule="실행의 '날'", reading="Size 줄의 UTC 날", alternatives="created_at의 UTC 날",
             same_result=same("day_of_run", "created")),
        dict(id=11, rule="ERROR일 때 A_2", reading="2단계 V1이 쓴 5일 창(14개)의 최댓값 = 7일 풀(17개)의 최댓값",
             alternatives="7일 풀 전체", same_result=True, note="둘 다 9,474.9 (12-07 00:35 실행 47723346885)"),
        dict(id=12, rule="V3 '판정에는 3단계 값을 쓴다'", reading="3단계 V1 = ERROR, O ⊆ L 이므로 BACKUP",
             alternatives="1·2단계 V1(RAISE 9,500)을 쓰면 V3=RAISE", same_result=False,
             note="규칙이 3단계를 쓰라고 적어 모호하지는 않지만, 읽는 단계에 따라 결과가 갈린다"),
    ]
    base["sensitivity"] = sens
    base["control_a"] = ca
    base["control_a_second_target_A_interval"] = ca2
    base["control_b"] = cb
    path = os.path.join(a.out, "recount-values.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(base, f, ensure_ascii=False, indent=1, default=str)
    print("wrote", path, os.path.getsize(path))


if __name__ == "__main__":
    main()
