<p align="center">
  <a href="./README.md">English</a> |
  <a href="./README.ko.md">한국어</a> |
  <a href="./README.ja.md">日本語</a> |
  <strong>简体中文</strong> |
  <a href="./README.es.md">Español</a> |
  <a href="./README.de.md">Deutsch</a> |
  <a href="./README.fr.md">Français</a>
</p>

# RamFlow for Linux

[![Rust](https://img.shields.io/badge/Rust-1.80%2B-dea584?logo=rust&logoColor=white)](https://www.rust-lang.org)
[![Linux](https://img.shields.io/badge/Linux-x86__64%20%7C%20ARM64-FCC624?logo=linux&logoColor=black)](https://github.com/homesweetlove/RamFlow_Linux/actions/workflows/ci.yml)
[![cgroups](https://img.shields.io/badge/cgroups-v2%20aware-0db7ed)](docs/evidence/2026-11-26-cgroup-scaling/README.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![CI](https://github.com/homesweetlove/RamFlow_Linux/actions/workflows/ci.yml/badge.svg)](https://github.com/homesweetlove/RamFlow_Linux/actions/workflows/ci.yml)
[![English](https://img.shields.io/badge/Language-English-2F81F7)](README.md)
[![한국어](https://img.shields.io/badge/%EC%96%B8%EC%96%B4-%ED%95%9C%EA%B5%AD%EC%96%B4-2F81F7)](README.ko.md)

![RamFlow_Linux demo](docs/demo.gif)

RamFlow 是一个零依赖的 Rust 守护进程：它测量前台进程等待 CPU 的时间，仅在该等待真实存在时降低所选后台工作的 nice 优先级，并将每次更改写入日志，以便恢复原始值。

[8 种环境的 Chrome 研究](docs/evidence/2026-11-26-cgroup-scaling/README.md) · [原始数据归档](docs/evidence/2026-11-26-cgroup-scaling/ramflow-full-study.tar.gz) · [交互式对比](https://homesweetlove.github.io/work.html#ramflow-linux) · [设计笔记（韩文）](docs/DESIGN.ko.md) · [Windows 版本](https://github.com/homesweetlove/RamFlow_Windows)

## 问题与设计

在存在争用的 Linux 桌面上，你正在使用的程序可能把大量时间花在运行队列等待上。对单个 PID 使用 `nice` 往往没有实际作用：在调度器 autogroup 下，CPU 首先按会话划分，因此降低另一个会话中的一个进程，几乎不会改变该会话的份额。盲目降低所有进程也会拖慢 shell、SSH，以及前台本身。

RamFlow 将其视为可逆的控制回路：

1. **监视。** 从 `/proc/<pid>/schedstat` 读取运行时间和运行队列延迟。当前台已知时，仅 CPU 使用率高并不会触发干预。如果无法识别前台，守护进程会回退到 PSI 给出的整机 CPU 停滞率。
2. **分类。** 目标来自 `yield` 列表；当 `auto = true` 时，也来自持续占用高 CPU 的进程。范围取决于 cgroup 上下文：如果活动的 CPU cgroup 覆盖 autogroup，控制保持在任务级；否则，没有受保护成员的独立会话可通过 `/proc/<pid>/autogroup` 整体降低。
3. **调整。** nice 值沿阶梯 `5 → 10 → 15 → 19` 移动，上限由 `nice_target`（默认 19）决定。介入从 nice 10 开始。Linux 按**线程**存储 nice，因此会更新作业的每一个线程。
4. **恢复。** 原始值会在任何更改**之前**写入磁盘。当等待解除、用户切换到被降低的作业、收到 `SIGTERM`，或最强一档仍未能减少等待时，优先级会恢复。崩溃后，下次启动或 `ramflow restore` 会重放日志。其间用户改过的值保持不动。

内存压力绝不会降低优先级。可选的 `trim_idle`（默认关闭）可在内存处于危急压力时，请求内核回收体积大、长时间空闲的用户应用的空闲匿名内存（`process_madvise(MADV_PAGEOUT)`，Linux 5.10+）。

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

## 基准测试结果

主要数字来自 2026-11-26 的 cgroup 感知 Chrome 研究。它们根据本仓库中的原始归档重新计算：每次试验使用 nearest-rank p95，取 20 个块 p95 值的中位数，降低幅度 = `100 × (1 − median(auto) / median(off))`。

协议：一台 Hyper-V Ubuntu VM，Linux `6.8.0-151-generic`，Chrome `158.0.8127.88`，Node `v22.23.5`，研究修订 [`b36c432`](https://github.com/homesweetlove/RamFlow_Linux/tree/b36c4321fe85ad47d2bf3038e86216ea62a8ff04) 上的 RamFlow 0.2.0。八种环境 = `{2,4,6,8}` vCPU × `{non-root 用户会话 CPU cgroup, root cgroup}`。合成 SHA-256 负载为每个 vCPU 4 个后台进程、每个进程 2 个线程。实验组：`off`、`auto_group`、`auto_task`、`auto`。每种环境 20 个随机配对块，每块每组 30 次搜索 + 30 次排序测量。合计：160 个块、640 次组执行、**38,400** 次操作测量。

| vCPU | cgroup | 搜索 p95 off → auto | 搜索降低幅度 (95% CI) | 排序 p95 off → auto | 排序降低幅度 (95% CI) | 后台吞吐量 |
|---:|---|---:|---:|---:|---:|---:|
| 2 | non-root | 321.4 → 51.3 ms | 84.0% [83.1, 86.1] | 326.9 → 48.1 ms | 85.3% [82.8, 86.4] | −7.3% |
| 2 | root | 386.6 → 51.4 ms | 86.7% [85.3, 88.5] | 372.9 → 49.7 ms | 86.7% [85.2, 87.3] | −9.6% |
| 4 | non-root | 334.9 → 54.5 ms | 83.7% [82.9, 85.5] | 340.6 → 55.9 ms | 83.6% [82.6, 84.3] | −4.0% |
| 4 | root | 472.3 → 62.9 ms | 86.7% [83.0, 88.7] | 446.0 → 60.7 ms | 86.4% [84.3, 88.7] | −5.2% |
| 6 | non-root | 391.4 → 61.5 ms | 84.3% [83.6, 84.8] | 386.0 → 63.5 ms | 83.5% [82.5, 84.2] | −1.3% |
| 6 | root | 435.3 → 63.8 ms | 85.3% [84.0, 86.1] | 418.0 → 64.8 ms | 84.5% [83.2, 85.5] | −3.9% |
| 8 | non-root | 423.7 → 64.6 ms | 84.8% [84.2, 85.6] | 411.2 → 67.4 ms | 83.6% [83.0, 84.4] | −1.3% |
| 8 | root | 494.3 → 66.9 ms | 86.5% [84.4, 88.0] | 473.8 → 65.1 ms | 86.3% [84.6, 88.7] | −0.8% |

在八种环境中，`auto` 将搜索 p95 降低了 **83.7–86.7%**，将排序 p95 降低了 **83.5–86.7%**，后台吞吐量代价为 **0.8–9.6%**。全部 640 条原始试验记录的错误列表均为空。全部 480 次主动试验都恢复了优先级并删除了日志。

范围选择与 cgroup 上下文一致：`auto` 在两种上下文中均撤回 **0/80** 次；强制 `auto_group` 在 non-root CPU cgroup 上撤回 **80/80** 次；强制 `auto_task` 在 root cgroup 上撤回 **80/80** 次。这支持根据 cgroup 上下文选择范围。这并不是 RamFlow 优于每一个外部调度器的证据。

配对百分位 bootstrap CI：对 20 个块索引重采样 50,000 次，`NumPy default_rng(20261126)`，每种环境和每个指标独立重置。

原始数据与协议：[研究 README](docs/evidence/2026-11-26-cgroup-scaling/README.md)、[ramflow-full-study.tar.gz](docs/evidence/2026-11-26-cgroup-scaling/ramflow-full-study.tar.gz)（SHA-256 `558d9274cb3d3628688eb8ff37ea86f80b28a5a9428340c9701b93ddbe41092d`）。在一次性 VM 中，用所测修订上的 `bench/chrome-study/study.py` 复现。

本表的局限：单一主机、合成负载、无头 Chrome 仪表板、没有独立硬件复现、没有固定负载扫描、没有外部调度器基线。块级 CI 描述的是环境内部的变异。更早的 2 核 Chrome 与合成延迟运行记录在 [docs/REAL_CHROME_STUDY.ko.md](docs/REAL_CHROME_STUDY.ko.md) 和 [docs/evidence/2026-11-18-v0.2-effect/](docs/evidence/2026-11-18-v0.2-effect/)。

## 快速开始

需要 Rust 1.80+（见 [Cargo.toml](Cargo.toml) 中的 `rust-version`）。该 crate 没有第三方依赖。

```bash
git clone https://github.com/homesweetlove/RamFlow_Linux && cd RamFlow_Linux
cargo build --release
sudo ./install.sh            # add --enable to start the service immediately
ramflow doctor               # reports which features this machine supports
```

`install.sh` 会在需要时构建 release 二进制，安装 `/usr/local/bin/ramflow`，在尚无配置时根据 [packaging/ramflow.conf.example](packaging/ramflow.conf.example) 写入 `/etc/ramflow/ramflow.conf`，并安装 [packaging/ramflow.service](packaging/ramflow.service)。安装后的配置保持 dry-run。卸载使用 `sudo ./uninstall.sh [--purge]`；停止服务时会先恢复优先级。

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

`run` 和 `restore` 还接受 `--config <file>` 与 `--state-dir <dir>`。`run` 接受 `--once`。默认配置路径：`/etc/ramflow/ramflow.conf`。默认日志目录：以 root 运行时为 `/var/lib/ramflow`，否则为 `$XDG_STATE_HOME/ramflow` 或 `~/.local/state/ramflow`。

最小配置（带注释的完整文件：[packaging/ramflow.conf.example](packaging/ramflow.conf.example)）：

```ini
dry_run = true                  # default: observe only
auto = false                    # default: off; needs a known foreground
yield = /usr/bin/ffmpeg         # and/or name jobs that may yield
protect = comm:obs              # never touch these
foreground_cmd = hyprctl activewindow -j | jq .pid   # Wayland: print focused pid
```

X11 前台检测使用 `xprop`。在 Wayland 上，将 `foreground_cmd` 设为输出焦点窗口 pid 的命令。没有已知前台时，`yield` 仍可借助整机 CPU PSI 工作；`auto` 和 `trim_idle` 保持关闭。

与当前解析器匹配的其他键包括 `interval_ms`（默认 2000）、`nice_target`（默认 19）、`use_autogroup`（默认 true）、`autogroup_cgroup_guard`（默认 true）、`auto_hog_cpu`（35）、`auto_hog_cpu_busy`（15）和 `trim_idle`（false）。

## 安全 / 可逆性

| 情况 | 行为 |
|---|---|
| 首次启动 | Dry-run。要更改任何内容，需要 `--apply` 或 `dry_run = false` |
| 前台并未等待 | 无论机器多忙，都不触碰任何内容 |
| 更改之前 | 原始值会**先**原子地写入日志；若失败，则不做任何更改 |
| 前台应用 | 其进程、子进程、同名同伴，以及它们所在的任何会话，都绝不会被降低 |
| 与受保护程序共享的会话 | 不会整体降低该会话；只降低单个进程 |
| 用户切换到被降低的作业 | 立即恢复 |
| 最强一档没有帮助 | 全部恢复，记录一个事件，守护进程暂停（`retry_after_secs`，默认 120） |
| 压力结束 / `SIGTERM` | 全部恢复 |
| 崩溃（`kill -9`、断电） | 下次启动或 `ramflow restore` 会重放日志，包括日志写入与应用之间的崩溃 |
| 其间用户更改了该值 | 以用户的值为准 |
| PID 复用 | 身份是 pid **和** 启动时间 |
| 重启 | 丢弃上一次启动的日志 |
| 没有撤销权限 | 没有 root 或 `CAP_SYS_NICE` 时拒绝 `--apply` |
| 内置保护集合 | `systemd`、`sshd`、`Xorg`、`gnome-shell`、`pipewire`、合成器、`ramflow`、… |
| `auto` | 默认关闭；跳过 uid &lt; 1000；需要已知前台 |

systemd 单元授予 `CAP_SYS_NICE`、`CAP_SYS_PTRACE` 和 `CAP_DAC_OVERRIDE`（写入其他用户的 `/proc/<pid>/autogroup` 所需）。没有最后一项 capability 时，会话降低会回退到按进程的 nice。

来自 [docs/evidence/2026-11-19-overhead/results.json](docs/evidence/2026-11-19-overhead/results.json) 的守护进程开销：release 二进制 645,264 字节；负载下 60 秒 auto 模式采样在额外空闲进程为 0 时占用单核的 0.07% 和 2,664 KiB RSS，在 2,000 个空闲进程时为 1.13% 和 3,244 KiB，1 个线程。

## 局限

- 仅有 CLI 和 systemd 服务；没有 GUI。
- 没有已知前台时，RamFlow 无法判断你正在使用哪个程序；`auto` 和 `trim_idle` 保持关闭。
- 降低整个会话也会拖慢该会话的其他成员。包含受保护程序的会话绝不会被整体降低。
- RamFlow 读取 CPU cgroup 成员关系以选择任务范围还是会话范围。它更改 nice 和 autogroup 值。它不写入 `cpu.weight`、不绑定核心，也不更改 swap。
- 8 种环境的 Chrome 研究在一台 Hyper-V 主机上运行。当前 `main` 上的 ARM64 覆盖是 CI 构建/测试，不是那项 Chrome 研究。
- 已检查 `process_madvise` 成功；实际 RAM 减少取决于 swap/zram，在原先无 swap 的测试机器上未被观察到。

## 许可证

MIT — 见 [LICENSE](LICENSE)。
