# RamFlow for Linux

[![Rust](https://img.shields.io/badge/Rust-1.80%2B-dea584?logo=rust&logoColor=white)](https://www.rust-lang.org)
[![Linux](https://img.shields.io/badge/Linux-x86__64%20%7C%20ARM64-FCC624?logo=linux&logoColor=black)](https://github.com/homesweetlove/RamFlow_Linux/actions/workflows/ci.yml)
[![cgroups](https://img.shields.io/badge/cgroups-v2%20aware-0db7ed)](docs/evidence/2026-11-26-cgroup-scaling/README.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![CI](https://github.com/homesweetlove/RamFlow_Linux/actions/workflows/ci.yml/badge.svg)](https://github.com/homesweetlove/RamFlow_Linux/actions/workflows/ci.yml)
[![English](https://img.shields.io/badge/Language-English-2F81F7)](README.md)
[![한국어](https://img.shields.io/badge/%EC%96%B8%EC%96%B4-%ED%95%9C%EA%B5%AD%EC%96%B4-2F81F7)](README.ko.md)

![RamFlow_Linux demo](docs/demo.gif)

RamFlow is a zero-dependency Rust daemon that measures how long the foreground process waits for a CPU, lowers the nice priority of selected background work only while that wait is real, and journals every change so it can restore the original values.

[8-environment Chrome study](docs/evidence/2026-11-26-cgroup-scaling/README.md) · [raw archive](docs/evidence/2026-11-26-cgroup-scaling/ramflow-full-study.tar.gz) · [interactive comparison](https://homesweetlove.github.io/work.html#ramflow-linux) · [design notes (Korean)](docs/DESIGN.ko.md) · [Windows sibling](https://github.com/homesweetlove/RamFlow_Windows)

## Problem & Design

On a contended Linux desktop the program you are using can spend a large fraction of its time waiting on the run queue. `nice` on a single PID often does nothing useful: with scheduler autogroups, CPU is first split across sessions, so lowering one process inside another session barely changes that session's share. Blindly lowering everything also slows shells, SSH, and the foreground itself.

RamFlow treats this as a reversible control loop:

1. **Monitor.** Read run time and run-queue delay from `/proc/<pid>/schedstat`. High CPU use alone does not trigger intervention when the foreground is known. If the foreground cannot be identified, the daemon falls back to the machine-wide CPU stall rate from PSI.
2. **Classify.** Targets come from the `yield` list and, when `auto = true`, from processes that sustain high CPU. Scope depends on cgroup context: if an active CPU cgroup overrides autogroup, control stays at task level; otherwise a separate session with no protected members can be lowered as a whole via `/proc/<pid>/autogroup`.
3. **Adjust.** Nice values move on the ladder `5 → 10 → 15 → 19`, capped by `nice_target` (default 19). Engagement starts at nice 10. Linux stores nice **per thread**, so every thread of a job is updated.
4. **Restore.** Original values are written to disk **before** any change. Priorities come back when the wait clears, the user switches to a lowered job, `SIGTERM` arrives, or the strongest step fails to reduce waiting. After a crash, the next start or `ramflow restore` replays the journal. A value the user changed in the meantime is left alone.

Memory pressure never lowers priority. Optional `trim_idle` (off by default) can ask the kernel to reclaim idle anonymous memory of large, long-idle user apps under critical memory pressure (`process_madvise(MADV_PAGEOUT)`, Linux 5.10+).

```mermaid
flowchart LR
    mon["1. Monitor<br/>schedstat wait, PSI, foreground"]
    idle["No wait: change nothing"]
    cls["2. Classify<br/>yield / auto, CPU cgroup vs autogroup"]
    adj["3. Adjust<br/>task or session nice 5/10/15/19"]
    rest["4. Restore<br/>journal replay on clear, fail, stop, crash"]

    mon -->|wait below threshold| idle
    idle --> mon
    mon -->|foreground waiting| cls
    cls --> adj
    adj -->|wait drops| rest
    adj -->|no effect at max nice| rest
    rest --> mon
```

## Benchmark Results

Headline numbers are from the 2026-11-26 cgroup-aware Chrome study. They were recomputed from the raw archive in this repository: nearest-rank p95 per trial, median of 20 block p95 values, reduction = `100 × (1 − median(auto) / median(off))`.

Protocol: one Hyper-V Ubuntu VM, Linux `6.8.0-151-generic`, Chrome `158.0.8127.88`, Node `v22.23.5`, RamFlow 0.2.0 at research revision [`b36c432`](https://github.com/homesweetlove/RamFlow_Linux/tree/b36c4321fe85ad47d2bf3038e86216ea62a8ff04). Eight environments = `{2,4,6,8}` vCPUs × `{non-root user-session CPU cgroup, root cgroup}`. Synthetic SHA-256 load at 4 background processes per vCPU, 2 threads each. Arms: `off`, `auto_group`, `auto_task`, `auto`. 20 randomized paired blocks per environment, 30 search + 30 sort measurements per arm per block. Totals: 160 blocks, 640 arm executions, **38,400** operation measurements.

| vCPU | cgroup | Search p95 off → auto | Search reduction (95% CI) | Sort p95 off → auto | Sort reduction (95% CI) | Background throughput |
|---:|---|---:|---:|---:|---:|---:|
| 2 | non-root | 321.4 → 51.3 ms | 84.0% [83.1, 86.1] | 326.9 → 48.1 ms | 85.3% [82.8, 86.4] | −7.3% |
| 2 | root | 386.6 → 51.4 ms | 86.7% [85.3, 88.5] | 372.9 → 49.7 ms | 86.7% [85.2, 87.3] | −9.6% |
| 4 | non-root | 334.9 → 54.5 ms | 83.7% [82.9, 85.5] | 340.6 → 55.9 ms | 83.6% [82.6, 84.3] | −4.0% |
| 4 | root | 472.3 → 62.9 ms | 86.7% [83.0, 88.7] | 446.0 → 60.7 ms | 86.4% [84.3, 88.7] | −5.2% |
| 6 | non-root | 391.4 → 61.5 ms | 84.3% [83.6, 84.8] | 386.0 → 63.5 ms | 83.5% [82.5, 84.2] | −1.3% |
| 6 | root | 435.3 → 63.8 ms | 85.3% [84.0, 86.1] | 418.0 → 64.8 ms | 84.5% [83.2, 85.5] | −3.9% |
| 8 | non-root | 423.7 → 64.6 ms | 84.8% [84.2, 85.6] | 411.2 → 67.4 ms | 83.6% [83.0, 84.4] | −1.3% |
| 8 | root | 494.3 → 66.9 ms | 86.5% [84.4, 88.0] | 473.8 → 65.1 ms | 86.3% [84.6, 88.7] | −0.8% |

Across the eight environments, `auto` cut search p95 by **83.7–86.7%** and sort p95 by **83.5–86.7%**, at a background-throughput cost of **0.8–9.6%**. All 640 raw trial records have empty error lists. All 480 active trials restored priorities and removed the journal.

Scope selection matched the cgroup context: `auto` withdrew **0/80** times in both contexts; forced `auto_group` withdrew **80/80** on the non-root CPU cgroup; forced `auto_task` withdrew **80/80** on the root cgroup. That supports choosing scope from cgroup context. It is not evidence that RamFlow beats every external scheduler.

Paired percentile bootstrap CIs: 50,000 resamples of the 20 block indices, `NumPy default_rng(20261126)`, reset independently for each environment and metric.

Raw data and protocol: [study README](docs/evidence/2026-11-26-cgroup-scaling/README.md), [ramflow-full-study.tar.gz](docs/evidence/2026-11-26-cgroup-scaling/ramflow-full-study.tar.gz) (SHA-256 `558d9274cb3d3628688eb8ff37ea86f80b28a5a9428340c9701b93ddbe41092d`). Reproduce with `bench/chrome-study/study.py` at the tested revision, in a disposable VM.

Limits of this table: single host, synthetic load, headless Chrome dashboard, no independent hardware replication, no fixed-load sweep, no external scheduler baseline. Block-level CIs describe within-environment variability. Earlier 2-core Chrome and synthetic latency runs are documented in [docs/REAL_CHROME_STUDY.ko.md](docs/REAL_CHROME_STUDY.ko.md) and [docs/evidence/2026-11-18-v0.2-effect/](docs/evidence/2026-11-18-v0.2-effect/).

## Quickstart

Needs Rust 1.80+ (`rust-version` in [Cargo.toml](Cargo.toml)). The crate has no third-party dependencies.

```bash
git clone https://github.com/homesweetlove/RamFlow_Linux && cd RamFlow_Linux
cargo build --release
sudo ./install.sh            # add --enable to start the service immediately
ramflow doctor               # reports which features this machine supports
```

`install.sh` builds the release binary if needed, installs `/usr/local/bin/ramflow`, writes `/etc/ramflow/ramflow.conf` from [packaging/ramflow.conf.example](packaging/ramflow.conf.example) when no config exists, and installs [packaging/ramflow.service](packaging/ramflow.service). The installed config stays in dry-run. Uninstall with `sudo ./uninstall.sh [--purge]`; stopping the service restores priorities first.

```bash
ramflow blame                # sample 3 s: who is waiting, who is hogging
ramflow blame --secs 5       # same, 1–30 s
ramflow status               # one-shot memory / CPU pressure
ramflow doctor               # feature check
ramflow run                  # dry-run watch: reports, changes nothing
sudo ramflow run --apply     # apply priority changes
sudo ramflow restore         # replay the journal after a crash
ramflow version
```

`run` and `restore` also accept `--config <file>` and `--state-dir <dir>`. `run` accepts `--once`. Default config path: `/etc/ramflow/ramflow.conf`. Default journal directory: `/var/lib/ramflow` as root, otherwise `$XDG_STATE_HOME/ramflow` or `~/.local/state/ramflow`.

Minimal config (full commented file: [packaging/ramflow.conf.example](packaging/ramflow.conf.example)):

```ini
dry_run = true                  # default: observe only
auto = false                    # default: off; needs a known foreground
yield = /usr/bin/ffmpeg         # and/or name jobs that may yield
protect = comm:obs              # never touch these
foreground_cmd = hyprctl activewindow -j | jq .pid   # Wayland: print focused pid
```

X11 foreground detection uses `xprop`. On Wayland, set `foreground_cmd` to a command that prints the focused window's pid. Without a known foreground, `yield` still works using machine-wide CPU PSI; `auto` and `trim_idle` stay off.

Other keys that match the current parser include `interval_ms` (default 2000), `nice_target` (default 19), `use_autogroup` (default true), `autogroup_cgroup_guard` (default true), `cgroup_scope` (`contention`/`leaf`/`off`, default `contention`), `auto_hog_cpu` (35), `auto_hog_cpu_busy` (15), and `trim_idle` (false).

## Safety / Reversibility

| Situation | Behavior |
|---|---|
| First start | Dry-run. `--apply` or `dry_run = false` is required to change anything |
| Foreground is not waiting | Nothing is touched, however busy the machine is |
| Before a change | Original value is written to the journal atomically **first**; if that fails, nothing is changed |
| Foreground app | Its process, children, same-named peers, and any session they occupy are never lowered |
| Session shared with a protected program | The session is not lowered as a whole; only the single process is |
| User switches to a lowered job | Restored immediately |
| Strongest step did not help | Everything is restored, an event is logged, and the daemon pauses (`retry_after_secs`, default 120) |
| Pressure ends / `SIGTERM` | Everything is restored |
| Crash (`kill -9`, power loss) | Next start, or `ramflow restore`, replays the journal, including a crash between journal write and apply |
| User changed the value meanwhile | Their value stands |
| PID reuse | Identity is pid **and** start time |
| Reboot | Journal of the previous boot is discarded |
| No privilege to undo | `--apply` is refused without root or `CAP_SYS_NICE` |
| Built-in protected set | `systemd`, `sshd`, `Xorg`, `gnome-shell`, `pipewire`, compositors, `ramflow`, … |
| `auto` | Off by default; skips uid &lt; 1000; needs a known foreground |

The systemd unit grants `CAP_SYS_NICE`, `CAP_SYS_PTRACE`, and `CAP_DAC_OVERRIDE` (needed to write another user's `/proc/<pid>/autogroup`). Without the last capability, session lowering falls back to per-process nice.

Daemon overhead from [docs/evidence/2026-11-19-overhead/results.json](docs/evidence/2026-11-19-overhead/results.json): release binary 645,264 bytes; 60 s auto-mode sample under load used 0.07% of one core and 2,664 KiB RSS with 0 extra idle processes, 1.13% and 3,244 KiB with 2,000 idle processes, 1 thread.

## Limitations

- CLI and systemd service only; no GUI.
- Without a known foreground, RamFlow cannot tell which program you are using; `auto` and `trim_idle` stay off.
- Lowering a whole session also slows other members of that session. Sessions that contain protected programs are never lowered as a whole.
- RamFlow reads CPU cgroup membership to choose task vs session scope. It changes nice and autogroup values and, when the foreground and a culprit live in different CPU cgroups, the `cpu.weight` (v1: `cpu.shares`) of the culprit's group at the point where their paths part ([study](docs/evidence/2026-12-30-contention-point/README.md)). Other programs in that group slow down with it; `cgroup_scope = off` disables this. It writes the files directly rather than through systemd, so a `daemon-reload` may reset a weight while it is lowered. It does not pin cores or change swap.
- The 8-environment Chrome study ran on one Hyper-V host. ARM64 coverage on current `main` is CI build/test, not that Chrome study.
- `process_madvise` success was checked; actual RAM reduction depends on swap/zram and was not observed on the original no-swap test machine.

## License

MIT — see [LICENSE](LICENSE).
