#!/usr/bin/env python3
"""What does it cost an innocent program that sits in the lowered group? (see PROTOCOL.md)

Foreground: a CPU-bound burst loop in /app/fg. Jobs: 8 x 2 threads in /batchK/jobN. Bystander:
2 ms of work every 20 ms in /batch0/by. Latency = completion time minus scheduled start.
"""
import json, os, random, signal, subprocess, sys, tempfile, time
import importlib.util
OUT, BIN, BLOCKS = sys.argv[1], sys.argv[2], int(sys.argv[3])
sys.argv = ["study.py", "--bin-main", BIN, "--bin", BIN, "--out", OUT]
spec = importlib.util.spec_from_file_location("study", os.path.join(os.path.dirname(os.path.abspath(__file__)), "study.py"))
S = importlib.util.module_from_spec(spec); spec.loader.exec_module(S)
FG = """
import time,sys
warm=time.time()+12; end=warm+15; xs=[]
while time.time()<end:
    t=time.perf_counter(); s=0
    for i in range(600000): s+=i*i
    d=(time.perf_counter()-t)*1000
    if time.time()>warm: xs.append(d)
    time.sleep(0.05)
print(xs)
"""
BY = """
import time
t=time.perf_counter()
while time.perf_counter()-t<0.5:
    a=time.perf_counter(); s=0
    for i in range(20000): s+=i
    d=time.perf_counter()-a
n=max(1000,int(20000*0.002/d)); time.sleep(0.1)
warm=time.perf_counter()+11.5; end=warm+15; due=time.perf_counter(); xs=[]
while due<end:
    due+=0.02
    w=due-time.perf_counter()
    if w>0: time.sleep(w)
    s=0
    for i in range(n): s+=i
    if due>warm: xs.append((time.perf_counter()-due)*1000)
    due=max(due,time.perf_counter()-0.02)
print(xs)
"""
os.makedirs(OUT, exist_ok=True)
tmp = tempfile.mkdtemp(prefix="rf-by-")
with open(os.path.join(OUT, "raw.jsonl"), "a") as raw:
    for block in range(1, BLOCKS + 1):
        arms = ["off", "leaf", "cp"]
        random.Random(7000 + block).shuffle(arms)
        for arm in arms:
            _, groups, points = S.layout("nested")
            by = f"{S.RF}/batch0/by"
            S.make_groups([f"{S.RF}/app/fg", by, *groups])
            fg = S.spawn_in(f"{S.RF}/app/fg", [S.PY, "-c", FG], stdout=subprocess.PIPE, text=True)
            # Its own name: a program named like the foreground counts as part of it.
            link = os.path.join(tmp, "rfbystander")
            os.path.exists(link) or os.symlink(S.PY, link)
            b = S.spawn_in(by, [link, "-c", BY], stdout=subprocess.PIPE, text=True)
            jobs = S.Jobs(tmp, f"{block}{arm}", groups)
            daemon = None
            if arm != "off":
                conf = os.path.join(tmp, "c")
                S.wr(conf, f"dry_run = false\ninterval_ms = 500\nconfirm = 2\nforeground_cmd = echo {fg.pid}\n"
                     + "".join(f"yield = comm:{n}\n" for n in jobs.names) + ("cgroup_scope = leaf\n" if arm == "leaf" else ""))
                daemon = subprocess.Popen([BIN, "run", "--config", conf, "--state-dir", os.path.join(tmp, "s")],
                                          stdout=open(os.path.join(OUT, f"b{block}-{arm}.log"), "w"), start_new_session=True)
            f, y = json.loads(fg.communicate()[0]), json.loads(b.communicate()[0])
            if daemon:
                daemon.send_signal(signal.SIGTERM); daemon.wait()
            jobs.close(); S.remove_groups()
            raw.write(json.dumps({"block": block, "arm": arm, "fg": f, "by": y}) + "\n"); raw.flush()
            print(block, arm, f"fg p95 {S.p95(f):.0f} ms, bystander p95 {S.p95(y):.1f} ms", flush=True)
