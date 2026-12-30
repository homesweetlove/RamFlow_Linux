#!/usr/bin/env python3
"""usage: chart.py MAIN_DIR OUT.png  (matplotlib; every dot is one block's p95)"""
import json, os, sys
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
plt.rcParams["font.family"] = ["Noto Sans CJK KR", "Noto Sans CJK JP", "sans-serif"]
rs = [json.loads(l) for l in open(os.path.join(sys.argv[1], "raw.jsonl"))]
p95 = lambda xs: sorted(xs)[-(-95 * len(xs) // 100) - 1]
LAY = [("root", "그룹 없음 (세션별 경쟁)"), ("shared", "같은 그룹"), ("sibling", "앱마다 그룹"), ("nested", "다른 상위 그룹 아래")]
ARM = [("off", "조치 없음"), ("nice19", "항상 nice 19"), ("main", "기존 RamFlow"), ("leaf", "작업 자신의 그룹"), ("cp", "새 방식 (경쟁 지점)"), ("oracle", "수동 최적"), ("alone", "배경 작업 없음")]
INK, MUTED, GRID, HI, LO = "#0b0b0b", "#52514e", "#e4e3df", "#257de0", "#8f8d87"
fig, ax = plt.subplots(2, 4, figsize=(11, 6.6), sharex=True, sharey=True, facecolor="#fcfcfb")
rng = np.random.default_rng(0)
for i, (m, mn) in enumerate((("search", "검색"), ("sort", "정렬"))):
    for j, (l, ln) in enumerate(LAY):
        a = ax[i][j]; a.set_facecolor("#fcfcfb")
        for y, (arm, _) in enumerate(ARM):
            v = [p95(r[m]) for r in rs if r["layout"] == l and r["arm"] == arm]
            if not v:
                a.text(20, y, "nice 19와 같음" if (l, arm) == ("shared", "oracle") else "새 방식과 같음" if (l, arm) == ("sibling", "leaf") else "해당 없음" if arm == "leaf" else "측정 안 함", va="center", fontsize=7.5, color=MUTED); continue
            c = HI if arm == "cp" else LO
            a.scatter(v, y + rng.uniform(-.16, .16, len(v)), s=20, color=c, alpha=.55, linewidths=0, zorder=2)
            md = float(np.median(v)); a.plot([md, md], [y - .34, y + .34], color=INK if arm != "cp" else HI, lw=2.4, zorder=3)
            right = max(v) + 18
            a.text(right, y, f"{md:.0f}", va="center", fontsize=8.5, color=INK, fontweight="bold" if arm == "cp" else "normal")
        a.set_yticks(range(len(ARM)), [n for _, n in ARM]); a.set_ylim(len(ARM) - .4, -.6); a.set_xlim(0, 1050); a.set_xticks([0, 300, 600, 900])
        a.grid(axis="x", color=GRID, lw=.7); a.set_axisbelow(True); a.tick_params(length=0, labelsize=8.5, colors=MUTED)
        for s in a.spines.values(): s.set_visible(False)
        if i == 0: a.set_title(ln, fontsize=10, color=INK)
        if i == 1: a.set_xlabel("p95 지연 (ms)", fontsize=8.5, color=MUTED)
    ax[i][0].set_ylabel(mn, fontsize=11, color=INK)
fig.suptitle("앱마다 그룹이 나뉜 환경에서는 '경쟁 지점'을 낮춰야 지연이 줄었다", x=.012, ha="left", fontsize=13, color=INK, fontweight="bold")
fig.text(.012, .922, "실제 Chrome, 점 하나 = 블록 하나의 p95 (10블록), 세로선과 숫자 = 중앙값. 왼쪽일수록 빠름", fontsize=9, color=MUTED)
fig.tight_layout(rect=(0, 0, 1, .93)); fig.savefig(sys.argv[2], dpi=160)
