#!/usr/bin/env python3
"""Where must a priority be lowered? Real-Chrome study across CPU control-group layouts.

Same foreground workload as ../chrome-study (its driver.mjs and dashboard.html are reused): a
real Chrome gets trusted input events and the time to the second following frame is measured.
What varies is *where* Chrome and the background jobs sit in the CPU hierarchy:

  root     everything in the root group, each job in its own session (autogroup decides)
  shared   Chrome and all jobs in one control group (task priority decides)
  sibling  one group per program below one parent  (/app/chrome, /app/jobN)
  nested   jobs two levels deep below other parents (/app/chrome, /batchK/jobN)

Arms:
  off      nothing runs
  nice19   every job thread at nice 19, always: what a static rule daemon does
  main     RamFlow before this change (--bin-main)
  leaf     RamFlow, lowering the job's own (innermost) group
  cp       RamFlow, lowering the group at the contention point (the new default)
  alone    the jobs are stopped: the best this machine can do
  oracle   the strongest change at the right place, applied by hand before the trial

Needs root, Chrome, node, and a hierarchy with the CPU controller (v1 or v2). Stdlib only.
"""
import argparse, json, os, platform, random, shutil, signal, subprocess, sys, tempfile, threading, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CHROME_STUDY = os.path.join(HERE, "..", "chrome-study")
PLAN = {
    "root": ["off", "main", "cp", "oracle"],
    "shared": ["off", "nice19", "main", "cp"],
    "sibling": ["off", "nice19", "main", "cp", "oracle"],
    "nested": ["off", "alone", "nice19", "main", "leaf", "cp", "oracle"],
}
ap = argparse.ArgumentParser()
ap.add_argument("--blocks", type=int, default=10)
ap.add_argument("--first-block", type=int, default=1)
ap.add_argument("--seed", type=int, default=20261230)
ap.add_argument("--n", type=int, default=20, help="searches and sorts per trial")
ap.add_argument("--stabilize", type=int, default=12)
ap.add_argument("--bg", type=int, default=8)
ap.add_argument("--threads", type=int, default=2)
ap.add_argument("--layouts", default=",".join(PLAN))
ap.add_argument("--bin-main", required=True)
ap.add_argument("--bin", required=True)
ap.add_argument("--out", required=True)
A = ap.parse_args()
PORT = 9431
PY = os.path.realpath(shutil.which("python3"))
CHROME = shutil.which("google-chrome") or shutil.which("chromium")
RF = "/rfstudy"

BG = r"""
import hashlib, os, sys, threading, time
path = sys.argv[1]; counts = [0] * int(sys.argv[2])
def work(k):
    buf = os.urandom(65536)
    while True:
        hashlib.sha256(buf).digest(); counts[k] += 1
for k in range(len(counts)):
    threading.Thread(target=work, args=(k,), daemon=True).start()
while True:
    time.sleep(0.25)
    with open(path + ".tmp", "w") as f: f.write(f"{time.time()} {sum(counts)}")
    os.replace(path + ".tmp", path)
"""


def find_hierarchy():
    v2 = None
    for line in open("/proc/self/mountinfo"):
        left, right = line.split(" - ")
        r = right.split()
        if r[0] == "cgroup" and "cpu" in r[2].split(","):
            return left.split()[4], False
        if r[0] == "cgroup2":
            v2 = v2 or left.split()[4]
    return v2, True


MOUNT, V2 = find_hierarchy()
WEIGHT = "cpu.weight" if V2 else "cpu.shares"
DEFAULT, FLOOR = (100, 1) if V2 else (1024, 15)


def cg(path, name=""):
    return os.path.join(MOUNT + path, name)


def rd(p):
    try:
        with open(p) as f:
            return f.read().strip()
    except OSError:
        return None


def wr(p, v):
    with open(p, "w") as f:
        f.write(str(v))


def layout(name):
    """(chrome's group, each job's group, groups that compete with chrome's side)"""
    n = range(A.bg)
    if name == "root":
        return "/", ["/"] * A.bg, []
    if name == "shared":
        return f"{RF}/all", [f"{RF}/all"] * A.bg, []
    if name == "sibling":
        jobs = [f"{RF}/app/job{i}" for i in n]
        return f"{RF}/app/chrome", jobs, jobs
    jobs = [f"{RF}/batch{i % 4}/job{i}" for i in n]
    return f"{RF}/app/chrome", jobs, sorted({os.path.dirname(j) for j in jobs})


def make_groups(paths):
    for p in sorted(set(paths) - {"/"}):
        cur = ""
        for part in p.strip("/").split("/"):
            if V2:
                wr(cg(cur or "/", "cgroup.subtree_control"), "+cpu")
            cur += "/" + part
            os.makedirs(cg(cur), exist_ok=True)


def remove_groups():
    for _ in range(50):
        for d, _, _ in list(os.walk(cg(RF), topdown=False)):
            try:
                os.rmdir(d)
            except OSError:
                pass
        if not os.path.exists(cg(RF)):
            return
        time.sleep(0.1)
    raise RuntimeError("control groups still busy")


def spawn_in(path, argv, **kw):
    def pre():
        os.setsid()
        if path != "/":
            wr(cg(path, "cgroup.procs"), 0)
    return subprocess.Popen(argv, preexec_fn=pre, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)


def threads(pid):
    try:
        return [int(t) for t in os.listdir(f"/proc/{pid}/task")]
    except OSError:
        return []


def group_nice(pid):
    t = rd(f"/proc/{pid}/autogroup")
    return int(t.split()[2]) if t else 0


def set_group_nice(pid, v):
    for _ in range(20):
        try:
            return wr(f"/proc/{pid}/autogroup", v)
        except BlockingIOError:
            time.sleep(0.12)
    raise RuntimeError("autogroup write")


class Jobs:
    def __init__(self, tmp, tag, groups):
        self.dir = os.path.join(tmp, "bg" + tag)
        os.makedirs(self.dir)
        self.groups, self.procs, self.names = groups, [], []
        for i, g in enumerate(groups):
            name = f"rfs{os.getpid() % 10000}{tag}{i}"[:15]
            link = os.path.join(self.dir, name)
            os.symlink(PY, link)
            self.names.append(name)
            self.procs.append(spawn_in(g, [link, "-c", BG, os.path.join(self.dir, f"c{i}"), str(A.threads)]))

    def count(self):
        out = []
        for i in range(len(self.procs)):
            t = (rd(os.path.join(self.dir, f"c{i}")) or "0 0").split()
            out.append((float(t[0]), int(t[1])))
        return out

    def state(self, watched):
        return {"nice": sorted({os.getpriority(os.PRIO_PROCESS, t) for p in self.procs for t in threads(p.pid)}),
                "autogroup": sorted({group_nice(p.pid) for p in self.procs}),
                "weights": {g: int(rd(cg(g, WEIGHT))) for g in watched}}

    def close(self):
        for p in self.procs:
            p.kill()
            p.wait()


def start_chrome(tmp, tag, group):
    prof = os.path.join(tmp, "prof" + tag)
    proc = spawn_in(group, [CHROME, "--headless=new", "--no-sandbox", "--disable-gpu", f"--remote-debugging-port={PORT}",
                            f"--user-data-dir={prof}", "--no-first-run", "--disable-component-update", "--disable-background-networking", "about:blank"], stdout=subprocess.DEVNULL)
    for _ in range(120):
        try:
            v = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/version", timeout=1))["Browser"]
            break
        except OSError:
            time.sleep(0.5)
    else:
        raise RuntimeError("chrome did not start")
    for d in filter(str.isdigit, os.listdir("/proc")):
        c = (rd(f"/proc/{d}/cmdline") or "").split("\0")
        if f"--user-data-dir={prof}" in c and not any(x.startswith("--type=") for x in c):
            return proc, int(d), v
    raise RuntimeError("chrome pid")


def cpu_ticks(pid):
    t = rd(f"/proc/{pid}/stat")
    f = t.rsplit(")", 1)[1].split() if t else None
    return int(f[11]) + int(f[12]) if f else 0


def trial(tmp, block, lay, arm, chrome_pid, jobs, points, all_groups):
    tag = f"b{block:02d}-{lay}-{arm}"
    before = jobs.state(all_groups)
    assert before["nice"] == [0] and before["autogroup"] == [0] and set(before["weights"].values()) <= {DEFAULT}, before
    daemon, first = None, {}
    state = os.path.join(tmp, "st-" + tag)
    t0 = time.time()
    if arm == "nice19" or (arm == "oracle" and lay == "shared"):
        for p in jobs.procs:
            for t in threads(p.pid):
                os.setpriority(os.PRIO_PROCESS, t, 19)
    elif arm == "oracle" and lay == "root":
        for p in jobs.procs:
            set_group_nice(p.pid, 19)
    elif arm == "oracle":
        for g in points:
            wr(cg(g, WEIGHT), FLOOR)
    elif arm == "alone":
        for p in jobs.procs:
            p.send_signal(signal.SIGSTOP)
    elif arm != "off":
        conf = os.path.join(tmp, tag + ".conf")
        wr(conf, f"dry_run = false\ninterval_ms = 500\nconfirm = 2\nauto = true\nauto_min_uid = 0\nforeground_cmd = echo {chrome_pid}\n"
                 + ("cgroup_scope = leaf\n" if arm == "leaf" else ""))
        logs = os.path.join(A.out, "logs")
        daemon = subprocess.Popen([A.bin_main if arm == "main" else A.bin, "run", "--config", conf, "--state-dir", state],
                                  stdout=open(os.path.join(logs, tag + ".log"), "w"),
                                  stderr=open(os.path.join(logs, tag + ".trace"), "w"), env={**os.environ, "RAMFLOW_TRACE": "1"},
                                  start_new_session=True)
    stop = threading.Event()

    def watch():
        while not stop.wait(0.2):
            if daemon and not first and jobs.state(all_groups) != before:
                first["s"] = time.time() - t0
    w = threading.Thread(target=watch, daemon=True)
    w.start()
    r = subprocess.Popen(["node", os.path.join(CHROME_STUDY, "driver.mjs"), "--port", str(PORT), "--stabilize", str(A.stabilize),
                          "--warmup", "5", "--n", str(A.n), "--seed", str(A.seed + block)],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    marks = []

    def sample():
        while not stop.wait(0.25):
            marks.append((time.time(), sum(c for _, c in jobs.count())))
    s = threading.Thread(target=sample, daemon=True)
    s.start()
    out, err = r.communicate(timeout=600)
    time.sleep(0.6)
    stop.set(); w.join(); s.join()
    if r.returncode:
        raise RuntimeError(err[-500:])
    res = json.loads(out)
    during = jobs.state(all_groups)
    row = {"block": block, "layout": lay, "arm": arm, "search": [x["ms"] for x in res["search"]], "sort": [x["ms"] for x in res["sort"]],
           "errors": res["errors"], "during": during, "first_change_s": first.get("s")}
    a, b = res["window"]["startMs"] / 1000, res["window"]["endMs"] / 1000
    inside = [m for m in marks if a <= m[0] <= b]
    row["bg_rate"] = (inside[-1][1] - inside[0][1]) / (inside[-1][0] - inside[0][0])
    row["window_s"] = b - a
    if daemon:
        row["daemon_cpu_pct"] = cpu_ticks(daemon.pid) / os.sysconf("SC_CLK_TCK") / (time.time() - t0) * 100
        row["daemon_alive"] = daemon.poll() is None
        daemon.send_signal(signal.SIGTERM)
        daemon.wait(timeout=30)
        log = open(os.path.join(A.out, "logs", tag + ".log")).read()
        row["withdrawals"] = log.count("효과 없음")
        row["engagements"] = log.count("양보 시작")
        after = jobs.state(all_groups)
        row["restored"] = after == before
        row["journal_gone"] = not os.path.exists(os.path.join(state, "journal"))
    if arm == "alone":
        for p in jobs.procs:
            p.send_signal(signal.SIGCONT)
    # Undo static arms (and anything a failed restore left behind) before the next trial.
    for p in jobs.procs:
        for t in threads(p.pid):
            os.setpriority(os.PRIO_PROCESS, t, 0)
        if group_nice(p.pid):
            set_group_nice(p.pid, 0)
    for g in all_groups:
        wr(cg(g, WEIGHT), DEFAULT)
    time.sleep(2)
    return row


def p95(xs):
    xs = sorted(xs)
    return xs[-(-95 * len(xs) // 100) - 1]


def main():
    os.makedirs(os.path.join(A.out, "logs"), exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="rf-topo-")
    raw = open(os.path.join(A.out, "raw.jsonl"), "a")
    meta = None
    try:
        for block in range(A.first_block, A.first_block + A.blocks):
            rng = random.Random(A.seed * 1000 + block)
            lays = A.layouts.split(",")
            rng.shuffle(lays)
            for lay in lays:
                arms = list(PLAN[lay])
                rng.shuffle(arms)
                fg, groups, points = layout(lay)
                make_groups([fg, *groups])
                watched = sorted({g for g in [*groups, *points] if g != "/"})
                chrome, pid, version = start_chrome(tmp, f"{block}{lay}", fg)
                jobs = Jobs(tmp, f"{block}{lay[:2]}", groups)
                try:
                    if meta is None:
                        meta = {"args": vars(A), "kernel": platform.release(), "cpus": os.cpu_count(), "chrome": version,
                                "hierarchy": "v2" if V2 else "v1", "autogroup": rd("/proc/sys/kernel/sched_autogroup_enabled"),
                                "node": subprocess.run(["node", "--version"], capture_output=True, text=True).stdout.strip(),
                                "loadavg_start": rd("/proc/loadavg"), "started": time.strftime("%FT%TZ", time.gmtime())}
                        json.dump(meta, open(os.path.join(A.out, "meta.json"), "w"), indent=1)
                    time.sleep(4)
                    for k, arm in enumerate(arms):
                        r = trial(tmp, block, lay, arm, pid, jobs, points, watched)
                        r["order"] = k
                        raw.write(json.dumps(r) + "\n"); raw.flush()
                        print(f"{time.strftime('%T')} b{block} {lay:8s}{arm:7s} search p95 {p95(r['search']):6.0f} sort p95 {p95(r['sort']):6.0f} ms"
                              f" bg {r['bg_rate']:6.0f}/s first {r['first_change_s'] and round(r['first_change_s'], 1)}"
                              f" wd {r.get('withdrawals')} rest {r.get('restored')} err {len(r['errors'])}", flush=True)
                finally:
                    jobs.close()
                    chrome.terminate()
                    try:
                        chrome.wait(20)
                    except subprocess.TimeoutExpired:
                        os.killpg(chrome.pid, signal.SIGKILL)
                    remove_groups() if lay != "root" else None
                time.sleep(1)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
