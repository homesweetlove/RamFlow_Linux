#!/usr/bin/env python3
"""Exploratory (added after the protocol was fixed): raise the foreground instead of lowering the jobs.

`boost` statically multiplies the weight of every group on Chrome's own path by 1024/15, the
same ratio `cp` reaches at its strongest level. This is the direction taken by static
"active application gets a bigger share" policies; it is not a run of any particular daemon.
"""
import json, os, random, shutil, subprocess, sys, tempfile, time
import importlib.util
OUT, BIN, BLOCKS = sys.argv[1], sys.argv[2], int(sys.argv[3])
sys.argv = ["study.py", "--bin-main", BIN, "--bin", BIN, "--out", OUT]
spec = importlib.util.spec_from_file_location("study", os.path.join(os.path.dirname(os.path.abspath(__file__)), "study.py"))
S = importlib.util.module_from_spec(spec); spec.loader.exec_module(S)
os.makedirs(os.path.join(OUT, "logs"), exist_ok=True)
tmp = tempfile.mkdtemp(prefix="rf-boost-")
with open(os.path.join(OUT, "raw.jsonl"), "a") as raw:
    for block in range(1, BLOCKS + 1):
        rng = random.Random(9000 + block)
        lays = ["sibling", "nested"]; rng.shuffle(lays)
        for lay in lays:
            arms = ["off", "boost", "cp"]; rng.shuffle(arms)
            fg, groups, points = S.layout(lay)
            S.make_groups([fg, *groups])
            watched = sorted(set(groups) | set(points))
            path = [f"{S.RF}/app", fg]
            chrome, pid, _ = S.start_chrome(tmp, f"{block}{lay}", fg)
            jobs = S.Jobs(tmp, f"{block}{lay[:2]}", groups)
            try:
                time.sleep(4)
                for k, arm in enumerate(arms):
                    if arm == "boost":
                        for p in path:
                            S.wr(S.cg(p, S.WEIGHT), S.DEFAULT * 1024 // 15 if not S.V2 else 6827)
                    r = S.trial(tmp, 1000 + block, lay, "off" if arm == "boost" else arm, pid, jobs, points, watched)
                    for p in path:
                        S.wr(S.cg(p, S.WEIGHT), S.DEFAULT)
                    r.update(block=block, arm=arm, order=k)
                    raw.write(json.dumps(r) + "\n"); raw.flush()
                    print(f"b{block} {lay:8s}{arm:6s} search {S.p95(r['search']):6.0f} sort {S.p95(r['sort']):6.0f} bg {r['bg_rate']:.0f}", flush=True)
            finally:
                jobs.close(); chrome.terminate(); chrome.wait(20); S.remove_groups()
shutil.rmtree(tmp, ignore_errors=True)
