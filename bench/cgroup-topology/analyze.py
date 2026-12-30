#!/usr/bin/env python3
"""Analysis fixed in PROTOCOL.md. usage: analyze.py MAIN_DIR [BYSTANDER_DIR] [BOOST_DIR] > summary.json"""
import itertools, json, os, sys
import numpy as np
B = 50_000


def rows(d):
    return [json.loads(l) for l in open(os.path.join(d, "raw.jsonl"))]


def p95(xs):
    xs = sorted(xs)
    return xs[-(-95 * len(xs) // 100) - 1]


def wilcoxon_exact(d):
    """Two-sided exact signed-rank test by full enumeration of signs (mid-ranks, zeros dropped)."""
    d = np.array([x for x in d if x != 0.0])
    a = np.abs(d)
    r = np.array([(np.sum(a < x) + (np.sum(a == x) + 1) / 2) for x in a])
    mid = r.sum() / 2
    obs = abs(r[d > 0].sum() - mid)
    signs = np.array(list(itertools.product((0, 1), repeat=len(d))))
    return float(np.mean(np.abs(signs @ r - mid) >= obs - 1e-9))


def ratio(new, old, seed):
    l = np.log(np.array(new) / np.array(old))
    rng = np.random.default_rng(seed)
    bs = l[rng.integers(0, len(l), (B, len(l)))].mean(axis=1)
    lo, hi = np.percentile(bs, [2.5, 97.5])
    return {"ratio": float(np.exp(l.mean())), "ci95": [float(np.exp(lo)), float(np.exp(hi))],
            "better_blocks": int((l < 0).sum()), "n": len(l)}


def holm(ps):
    order = np.argsort(ps); m = len(ps); out = [0.0] * m; run = 0.0
    for k, i in enumerate(order):
        run = max(run, min(1.0, (m - k) * ps[i])); out[i] = run
    return out


def table(rs, metrics=("search", "sort")):
    t = {}
    for r in rs:
        for m in metrics:
            t.setdefault((r["layout"], r["arm"], m), {})[r["block"]] = p95(r[m])
    return t


rs = rows(sys.argv[1]); t = table(rs)
blocks = sorted({r["block"] for r in rs})
v = lambda l, a, m: [t[l, a, m][b] for b in blocks]
out = {"blocks": len(blocks), "trials": len(rs), "operations": sum(len(r["search"]) + len(r["sort"]) for r in rs), "cells": {}, "confirmatory": [], "noninferiority": []}
for (l, a, m) in sorted(t):
    x = v(l, a, m)
    out["cells"].setdefault(l, {}).setdefault(a, {})[m] = {"median_p95": float(np.median(x)), "min": min(x), "max": max(x),
                                                            **({} if a == "off" else {"vs_off": ratio(x, v(l, "off", m), 1)})}
for l, a, b in [("sibling", "cp", "main"), ("nested", "cp", "main"), ("nested", "cp", "leaf")]:
    for m in ("search", "sort"):
        x, y = v(l, a, m), v(l, b, m)
        out["confirmatory"].append({"layout": l, "new": a, "old": b, "metric": m, **ratio(x, y, 2), "p": wilcoxon_exact(np.log(np.array(x) / np.array(y)))})
for c, h in zip(out["confirmatory"], holm([c["p"] for c in out["confirmatory"]])):
    c["p_holm"] = h
for l in ("root", "shared"):
    for m in ("search", "sort"):
        r = ratio(v(l, "cp", m), v(l, "main", m), 3)
        out["noninferiority"].append({"layout": l, "metric": m, **r, "margin": 1.25, "met": r["ci95"][1] < 1.25})
for l in out["cells"]:
    for a in out["cells"][l]:
        q = [r for r in rs if r["layout"] == l and r["arm"] == a]
        base = {r["block"]: r["bg_rate"] for r in rs if r["layout"] == l and r["arm"] == "off"}
        c = out["cells"][l][a]
        c["bg_vs_off_median_pct"] = float(np.median([(r["bg_rate"] / base[r["block"]] - 1) * 100 for r in q]))
        c["result_errors"] = sum(len(r["errors"]) for r in q)
        if "restored" in q[0]:
            f = [r["first_change_s"] for r in q if r["first_change_s"] is not None]
            c.update(withdrawn_trials=sum(r["withdrawals"] > 0 for r in q), restored=sum(r["restored"] and r["journal_gone"] for r in q),
                     first_change_median_s=float(np.median(f)) if f else None, no_change_trials=len(q) - len(f),
                     daemon_cpu_pct_median=float(np.median([r["daemon_cpu_pct"] for r in q])))
if len(sys.argv) > 2:
    by = rows(sys.argv[2]); bb = sorted({r["block"] for r in by}); o = {}
    g = lambda a, k: [p95(next(r for r in by if r["block"] == b and r["arm"] == a)[k]) for b in bb]
    for a in ("off", "leaf", "cp"):
        o[a] = {k: {"median_p95": float(np.median(g(a, k))), **({} if a == "off" else {"vs_off": ratio(g(a, k), g("off", k), 4)})} for k in ("fg", "by")}
    o["cp_vs_leaf_bystander"] = ratio(g("cp", "by"), g("leaf", "by"), 5)
    out["bystander"] = o
if len(sys.argv) > 3:
    bo = rows(sys.argv[3]); tb = table(bo); bb = sorted({r["block"] for r in bo}); o = {}
    for l in ("sibling", "nested"):
        for a in ("off", "boost", "cp"):
            q = {r["block"]: r["bg_rate"] for r in bo if r["layout"] == l and r["arm"] == a}
            q0 = {r["block"]: r["bg_rate"] for r in bo if r["layout"] == l and r["arm"] == "off"}
            o.setdefault(l, {})[a] = {m: float(np.median([tb[l, a, m][b] for b in bb])) for m in ("search", "sort")}
            o[l][a]["bg_vs_off_median_pct"] = float(np.median([(q[b] / q0[b] - 1) * 100 for b in bb]))
        o[l]["cp_vs_boost"] = {m: ratio([tb[l, "cp", m][b] for b in bb], [tb[l, "boost", m][b] for b in bb], 6) for m in ("search", "sort")}
    out["exploratory_boost"] = o
json.dump(out, sys.stdout, indent=1)
