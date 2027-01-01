<p align="center">
  <a href="./README.md">English</a> |
  <strong>한국어</strong> |
  <a href="./README.ja.md">日本語</a> |
  <a href="./README.zh-CN.md">简体中文</a> |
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

RamFlow는 포그라운드 프로세스가 CPU를 기다리는 시간을 측정하는 의존성 없는 Rust 데몬입니다. 그 대기가 실제로 있을 때만 선택한 백그라운드 작업의 nice 우선순위를 낮추고, 모든 변경을 저널에 기록해 원래 값을 복원할 수 있게 합니다.

[8개 환경 Chrome 연구](docs/evidence/2026-11-26-cgroup-scaling/README.md) · [원자료 아카이브](docs/evidence/2026-11-26-cgroup-scaling/ramflow-full-study.tar.gz) · [대화형 비교](https://homesweetlove.github.io/work.html#ramflow-linux) · [설계 노트 (한국어)](docs/DESIGN.ko.md) · [Windows 버전](https://github.com/homesweetlove/RamFlow_Windows)

## 문제와 설계

경합이 있는 Linux 데스크톱에서는 사용 중인 프로그램이 실행 큐에서 기다리는 데 시간의 상당 부분을 쓸 수 있습니다. 단일 PID에 `nice`를 적용해도 쓸모가 없는 경우가 많습니다. 스케줄러 autogroup이 있으면 CPU가 먼저 세션 단위로 나뉘므로, 다른 세션 안의 프로세스 하나를 낮춰도 그 세션의 몫은 거의 바뀌지 않습니다. 모든 것을 무작정 낮추면 셸, SSH, 그리고 포그라운드 자체도 느려집니다.

RamFlow는 이를 되돌릴 수 있는 제어 루프로 다룹니다.

1. **모니터.** `/proc/<pid>/schedstat`에서 실행 시간과 실행 큐 대기 시간을 읽습니다. 포그라운드를 알고 있으면 CPU 사용률이 높다는 것만으로는 개입하지 않습니다. 포그라운드를 식별할 수 없으면 데몬은 PSI의 시스템 전체 CPU 정체율로 대체합니다.
2. **분류.** 대상은 `yield` 목록에서 오며, `auto = true`일 때는 높은 CPU를 지속적으로 쓰는 프로세스에서도 옵니다. 범위는 cgroup 맥락에 따라 달라집니다. 활성 CPU cgroup이 autogroup보다 우선하면 제어는 작업 수준에 머뭅니다. 그렇지 않으면 보호 대상이 없는 별도 세션을 `/proc/<pid>/autogroup`으로 통째로 낮출 수 있습니다.
3. **조정.** nice 값은 `5 → 10 → 15 → 19` 사다리를 따라 움직이며, `nice_target`(기본값 19)으로 상한이 정해집니다. 개입은 nice 10에서 시작합니다. Linux는 nice를 **스레드마다** 저장하므로 작업의 모든 스레드를 갱신합니다.
4. **복원.** 원래 값은 어떤 변경보다 **먼저** 디스크에 기록됩니다. 대기가 해소되거나, 사용자가 낮춰 둔 작업으로 전환하거나, `SIGTERM`이 오거나, 가장 강한 단계로도 대기가 줄지 않으면 우선순위가 돌아옵니다. 충돌 후에는 다음 시작 또는 `ramflow restore`가 저널을 재생합니다. 그 사이 사용자가 바꾼 값은 그대로 둡니다.

메모리 압박만으로는 우선순위를 절대 낮추지 않습니다. 선택 기능인 `trim_idle`(기본 꺼짐)은 메모리가 위험한 압박 상태일 때, 크고 오래 유휴 상태인 사용자 앱의 유휴 익명 메모리를 커널이 회수하도록 요청할 수 있습니다(`process_madvise(MADV_PAGEOUT)`, Linux 5.10+).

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

## 벤치마크 결과

대표 수치는 2026-11-26 cgroup 인식형 Chrome 연구에서 나온 것입니다. 이 저장소의 원자료 아카이브에서 다시 계산했습니다. 시행마다 nearest-rank p95, 블록 p95 값 20개의 중앙값, 감소율 = `100 × (1 − median(auto) / median(off))`.

프로토콜: Hyper-V Ubuntu VM 1대, Linux `6.8.0-151-generic`, Chrome `158.0.8127.88`, Node `v22.23.5`, 연구 리비전 [`b36c432`](https://github.com/homesweetlove/RamFlow_Linux/tree/b36c4321fe85ad47d2bf3038e86216ea62a8ff04)의 RamFlow 0.2.0. 여덟 환경 = `{2,4,6,8}` vCPU × `{non-root 사용자 세션 CPU cgroup, root cgroup}`. vCPU당 백그라운드 프로세스 4개, 프로세스당 스레드 2개의 합성 SHA-256 부하. 실험군: `off`, `auto_group`, `auto_task`, `auto`. 환경마다 무작위 대응 블록 20개, 블록마다 실험군당 검색 30회 + 정렬 30회 측정. 합계: 블록 160개, 실험군 실행 640회, 연산 측정 **38,400**회.

| vCPU | cgroup | 검색 p95 off → auto | 검색 감소율 (95% CI) | 정렬 p95 off → auto | 정렬 감소율 (95% CI) | 백그라운드 처리량 |
|---:|---|---:|---:|---:|---:|---:|
| 2 | non-root | 321.4 → 51.3 ms | 84.0% [83.1, 86.1] | 326.9 → 48.1 ms | 85.3% [82.8, 86.4] | −7.3% |
| 2 | root | 386.6 → 51.4 ms | 86.7% [85.3, 88.5] | 372.9 → 49.7 ms | 86.7% [85.2, 87.3] | −9.6% |
| 4 | non-root | 334.9 → 54.5 ms | 83.7% [82.9, 85.5] | 340.6 → 55.9 ms | 83.6% [82.6, 84.3] | −4.0% |
| 4 | root | 472.3 → 62.9 ms | 86.7% [83.0, 88.7] | 446.0 → 60.7 ms | 86.4% [84.3, 88.7] | −5.2% |
| 6 | non-root | 391.4 → 61.5 ms | 84.3% [83.6, 84.8] | 386.0 → 63.5 ms | 83.5% [82.5, 84.2] | −1.3% |
| 6 | root | 435.3 → 63.8 ms | 85.3% [84.0, 86.1] | 418.0 → 64.8 ms | 84.5% [83.2, 85.5] | −3.9% |
| 8 | non-root | 423.7 → 64.6 ms | 84.8% [84.2, 85.6] | 411.2 → 67.4 ms | 83.6% [83.0, 84.4] | −1.3% |
| 8 | root | 494.3 → 66.9 ms | 86.5% [84.4, 88.0] | 473.8 → 65.1 ms | 86.3% [84.6, 88.7] | −0.8% |

여덟 환경 전체에서 `auto`는 검색 p95를 **83.7–86.7%**, 정렬 p95를 **83.5–86.7%** 줄였고, 백그라운드 처리량 비용은 **0.8–9.6%**였습니다. 원자료 시행 기록 640건은 모두 오류 목록이 비어 있습니다. 활성 시행 480건은 모두 우선순위를 복원하고 저널을 제거했습니다.

범위 선택은 cgroup 맥락과 일치했습니다. `auto`는 두 맥락 모두에서 **0/80**회 철회했고, 강제 `auto_group`은 non-root CPU cgroup에서 **80/80**회 철회했으며, 강제 `auto_task`는 root cgroup에서 **80/80**회 철회했습니다. 이는 cgroup 맥락으로 범위를 고르는 선택을 뒷받침합니다. RamFlow가 모든 외부 스케줄러보다 낫다는 증거는 아닙니다.

대응 백분위 부트스트랩 CI: 블록 인덱스 20개의 재표본 50,000회, `NumPy default_rng(20261126)`, 환경과 지표마다 독립적으로 재설정.

원자료와 프로토콜: [연구 README](docs/evidence/2026-11-26-cgroup-scaling/README.md), [ramflow-full-study.tar.gz](docs/evidence/2026-11-26-cgroup-scaling/ramflow-full-study.tar.gz) (SHA-256 `558d9274cb3d3628688eb8ff37ea86f80b28a5a9428340c9701b93ddbe41092d`). 시험한 리비전의 `bench/chrome-study/study.py`로, 일회용 VM에서 재현합니다.

이 표의 한계: 단일 호스트, 합성 부하, 헤드리스 Chrome 대시보드, 독립 하드웨어 재현 없음, 고정 부하 스윕 없음, 외부 스케줄러 기준선 없음. 블록 수준 CI는 환경 내부의 변동을 기술합니다. 이전 2코어 Chrome 및 합성 지연 실행은 [docs/REAL_CHROME_STUDY.ko.md](docs/REAL_CHROME_STUDY.ko.md)와 [docs/evidence/2026-11-18-v0.2-effect/](docs/evidence/2026-11-18-v0.2-effect/)에 문서화되어 있습니다.

## 빠른 시작

Rust 1.80+가 필요합니다([Cargo.toml](Cargo.toml)의 `rust-version`). 이 크레이트에는 서드파티 의존성이 없습니다.

```bash
git clone https://github.com/homesweetlove/RamFlow_Linux && cd RamFlow_Linux
cargo build --release
sudo ./install.sh            # add --enable to start the service immediately
ramflow doctor               # reports which features this machine supports
```

`install.sh`는 필요하면 릴리스 바이너리를 빌드하고, `/usr/local/bin/ramflow`를 설치하며, 설정이 없으면 [packaging/ramflow.conf.example](packaging/ramflow.conf.example)에서 `/etc/ramflow/ramflow.conf`를 쓰고, [packaging/ramflow.service](packaging/ramflow.service)를 설치합니다. 설치된 설정은 dry-run으로 유지됩니다. 제거는 `sudo ./uninstall.sh [--purge]`로 합니다. 서비스를 멈추면 먼저 우선순위를 복원합니다.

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

`run`과 `restore`는 `--config <file>`과 `--state-dir <dir>`도 받습니다. `run`은 `--once`를 받습니다. 기본 설정 경로: `/etc/ramflow/ramflow.conf`. 기본 저널 디렉터리: root이면 `/var/lib/ramflow`, 아니면 `$XDG_STATE_HOME/ramflow` 또는 `~/.local/state/ramflow`.

최소 설정(주석이 달린 전체 파일: [packaging/ramflow.conf.example](packaging/ramflow.conf.example)):

```ini
dry_run = true                  # default: observe only
auto = false                    # default: off; needs a known foreground
yield = /usr/bin/ffmpeg         # and/or name jobs that may yield
protect = comm:obs              # never touch these
foreground_cmd = hyprctl activewindow -j | jq .pid   # Wayland: print focused pid
```

X11 포그라운드 감지는 `xprop`를 사용합니다. Wayland에서는 포커스된 창의 pid를 출력하는 명령을 `foreground_cmd`에 설정합니다. 알려진 포그라운드가 없어도 `yield`는 시스템 전체 CPU PSI로 동작합니다. `auto`와 `trim_idle`은 꺼진 채로 있습니다.

현재 파서와 맞는 다른 키로는 `interval_ms`(기본값 2000), `nice_target`(기본값 19), `use_autogroup`(기본값 true), `autogroup_cgroup_guard`(기본값 true), `auto_hog_cpu`(35), `auto_hog_cpu_busy`(15), `trim_idle`(false)가 있습니다.

## 안전 / 가역성

| 상황 | 동작 |
|---|---|
| 처음 시작 | Dry-run. 무언가를 바꾸려면 `--apply` 또는 `dry_run = false`가 필요함 |
| 포그라운드가 기다리지 않음 | 컴퓨터가 아무리 바빠도 아무것도 건드리지 않음 |
| 변경 전 | 원래 값을 저널에 원자적으로 **먼저** 기록함. 실패하면 아무것도 바꾸지 않음 |
| 포그라운드 앱 | 그 프로세스, 자식, 같은 이름의 짝, 그리고 그것들이 속한 세션은 절대 낮추지 않음 |
| 보호 대상 프로그램과 공유하는 세션 | 세션 전체를 낮추지 않고, 해당 프로세스 하나만 낮춤 |
| 사용자가 낮춰 둔 작업으로 전환 | 즉시 복원 |
| 가장 강한 단계가 도움이 되지 않음 | 전부 복원하고, 이벤트를 기록하며, 데몬이 일시 중지함(`retry_after_secs`, 기본값 120) |
| 압박 종료 / `SIGTERM` | 전부 복원 |
| 충돌(`kill -9`, 전원 손실) | 다음 시작 또는 `ramflow restore`가 저널을 재생함. 저널 기록과 적용 사이의 충돌도 포함 |
| 그 사이 사용자가 값을 바꿈 | 사용자 값이 유지됨 |
| PID 재사용 | 신원은 pid **와** 시작 시각 |
| 재부팅 | 이전 부팅의 저널은 버림 |
| 되돌릴 권한 없음 | root 또는 `CAP_SYS_NICE` 없이는 `--apply`를 거부함 |
| 내장 보호 집합 | `systemd`, `sshd`, `Xorg`, `gnome-shell`, `pipewire`, 컴포지터, `ramflow`, … |
| `auto` | 기본 꺼짐. uid &lt; 1000은 건너뜀. 알려진 포그라운드가 필요함 |

systemd 유닛은 `CAP_SYS_NICE`, `CAP_SYS_PTRACE`, `CAP_DAC_OVERRIDE`(다른 사용자의 `/proc/<pid>/autogroup`에 쓰는 데 필요)를 부여합니다. 마지막 capability가 없으면 세션 낮추기는 프로세스별 nice로 대체됩니다.

[docs/evidence/2026-11-19-overhead/results.json](docs/evidence/2026-11-19-overhead/results.json)의 데몬 오버헤드: 릴리스 바이너리 645,264바이트. 부하 아래 60초 auto 모드 샘플은 추가 유휴 프로세스 0개일 때 코어 하나의 0.07%와 RSS 2,664 KiB, 유휴 프로세스 2,000개일 때 1.13%와 3,244 KiB, 스레드 1개.

## 한계

- CLI와 systemd 서비스만 있으며 GUI는 없습니다.
- 알려진 포그라운드가 없으면 RamFlow는 어떤 프로그램을 쓰는지 알 수 없습니다. `auto`와 `trim_idle`은 꺼진 채로 있습니다.
- 세션 전체를 낮추면 그 세션의 다른 구성원도 느려집니다. 보호 대상 프로그램이 들어 있는 세션은 통째로 낮추지 않습니다.
- RamFlow는 작업 범위와 세션 범위를 고르기 위해 CPU cgroup 소속을 읽습니다. nice와 autogroup 값을 바꿉니다. `cpu.weight`를 쓰거나, 코어를 고정하거나, 스왑을 바꾸지 않습니다.
- 8개 환경 Chrome 연구는 Hyper-V 호스트 1대에서 실행했습니다. 현재 `main`의 ARM64 범위는 CI 빌드/테스트이며, 그 Chrome 연구가 아닙니다.
- `process_madvise` 성공은 확인했습니다. 실제 RAM 감소는 스왑/zram에 달려 있으며, 원래의 스왑 없는 시험 머신에서는 관측되지 않았습니다.

## 라이선스

MIT — [LICENSE](LICENSE)를 참고하세요.
