<p align="center">
  <a href="./README.md">English</a> |
  <a href="./README.ko.md">한국어</a> |
  <strong>日本語</strong> |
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

RamFlowは、フォアグラウンドプロセスがCPUを待つ時間を測定する、依存関係のないRustデーモンです。その待ちが実際にあるあいだだけ、選択したバックグラウンド作業のnice優先度を下げ、すべての変更をジャーナルに記録して元の値を復元できるようにします。

[8環境のChrome調査](docs/evidence/2026-11-26-cgroup-scaling/README.md) · [生データアーカイブ](docs/evidence/2026-11-26-cgroup-scaling/ramflow-full-study.tar.gz) · [インタラクティブ比較](https://homesweetlove.github.io/work.html#ramflow-linux) · [設計メモ（韓国語）](docs/DESIGN.ko.md) · [Windows版](https://github.com/homesweetlove/RamFlow_Windows)

## 問題と設計

競合のあるLinuxデスクトップでは、使用中のプログラムがランキュー待ちに時間の大部分を費やすことがあります。単一のPIDへの`nice`は役に立たないことがよくあります。スケジューラのautogroupがあるとCPUはまずセッション単位で分割されるため、別セッション内の1プロセスを下げても、そのセッションの取り分はほとんど変わりません。すべてを無差別に下げると、シェル、SSH、そしてフォアグラウンド自体も遅くなります。

RamFlowはこれを可逆な制御ループとして扱います。

1. **監視。** `/proc/<pid>/schedstat`から実行時間とランキュー遅延を読みます。フォアグラウンドが分かっている場合、CPU使用率が高いだけでは介入しません。フォアグラウンドを特定できない場合、デーモンはPSIによるマシン全体のCPU停滞率にフォールバックします。
2. **分類。** 対象は`yield`リストから、また`auto = true`のときは高いCPUを持続するプロセスから来ます。範囲はcgroupの文脈に依存します。アクティブなCPU cgroupがautogroupより優先する場合、制御はタスク単位のままです。そうでない場合、保護対象を含まない別セッションは`/proc/<pid>/autogroup`経由でセッション全体を下げられます。
3. **調整。** nice値は`5 → 10 → 15 → 19`の段階で動き、`nice_target`（デフォルト19）で上限が決まります。介入はnice 10から始まります。Linuxはniceを**スレッドごと**に保存するため、ジョブのすべてのスレッドを更新します。
4. **復元。** 元の値は、いかなる変更よりも**先に**ディスクへ書き込まれます。待ちが解消したとき、ユーザーが下げたジョブへ切り替えたとき、`SIGTERM`が来たとき、または最も強い段階でも待ちが減らないときに、優先度が戻ります。クラッシュ後は、次回起動または`ramflow restore`がジャーナルを再生します。その間にユーザーが変更した値はそのままにします。

メモリ圧迫だけでは優先度を下げません。任意の`trim_idle`（デフォルトでオフ）は、メモリが危険な圧迫状態のとき、大きく長時間アイドルなユーザーアプリのアイドルな匿名メモリをカーネルに回収するよう求められます（`process_madvise(MADV_PAGEOUT)`、Linux 5.10+）。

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

## ベンチマーク結果

主要な数値は、2026-11-26のcgroup対応Chrome調査によるものです。このリポジトリの生データアーカイブから再計算しました。試行ごとのnearest-rank p95、ブロックp95値20個の中央値、削減率 = `100 × (1 − median(auto) / median(off))`。

プロトコル: Hyper-V Ubuntu VM 1台、Linux `6.8.0-151-generic`、Chrome `158.0.8127.88`、Node `v22.23.5`、研究リビジョン [`b36c432`](https://github.com/homesweetlove/RamFlow_Linux/tree/b36c4321fe85ad47d2bf3038e86216ea62a8ff04) のRamFlow 0.2.0。8環境 = `{2,4,6,8}` vCPU × `{non-rootユーザーセッションCPU cgroup, root cgroup}`。vCPUあたりバックグラウンドプロセス4、各2スレッドの合成SHA-256負荷。アーム: `off`、`auto_group`、`auto_task`、`auto`。環境ごとにランダム化対応ブロック20、ブロックごとにアームあたり検索30 + ソート30の測定。合計: ブロック160、アーム実行640、操作測定 **38,400**。

| vCPU | cgroup | 検索 p95 off → auto | 検索削減率 (95% CI) | ソート p95 off → auto | ソート削減率 (95% CI) | バックグラウンドスループット |
|---:|---|---:|---:|---:|---:|---:|
| 2 | non-root | 321.4 → 51.3 ms | 84.0% [83.1, 86.1] | 326.9 → 48.1 ms | 85.3% [82.8, 86.4] | −7.3% |
| 2 | root | 386.6 → 51.4 ms | 86.7% [85.3, 88.5] | 372.9 → 49.7 ms | 86.7% [85.2, 87.3] | −9.6% |
| 4 | non-root | 334.9 → 54.5 ms | 83.7% [82.9, 85.5] | 340.6 → 55.9 ms | 83.6% [82.6, 84.3] | −4.0% |
| 4 | root | 472.3 → 62.9 ms | 86.7% [83.0, 88.7] | 446.0 → 60.7 ms | 86.4% [84.3, 88.7] | −5.2% |
| 6 | non-root | 391.4 → 61.5 ms | 84.3% [83.6, 84.8] | 386.0 → 63.5 ms | 83.5% [82.5, 84.2] | −1.3% |
| 6 | root | 435.3 → 63.8 ms | 85.3% [84.0, 86.1] | 418.0 → 64.8 ms | 84.5% [83.2, 85.5] | −3.9% |
| 8 | non-root | 423.7 → 64.6 ms | 84.8% [84.2, 85.6] | 411.2 → 67.4 ms | 83.6% [83.0, 84.4] | −1.3% |
| 8 | root | 494.3 → 66.9 ms | 86.5% [84.4, 88.0] | 473.8 → 65.1 ms | 86.3% [84.6, 88.7] | −0.8% |

8環境全体で、`auto`は検索p95を **83.7–86.7%**、ソートp95を **83.5–86.7%** 削減し、バックグラウンドスループットのコストは **0.8–9.6%** でした。生の試行記録640件はすべてエラーリストが空です。アクティブ試行480件はすべて優先度を復元し、ジャーナルを削除しました。

範囲選択はcgroupの文脈と一致しました。`auto`は両方の文脈で **0/80** 回撤回し、強制`auto_group`はnon-root CPU cgroupで **80/80** 回撤回し、強制`auto_task`はroot cgroupで **80/80** 回撤回しました。これはcgroupの文脈から範囲を選ぶことを裏付けます。RamFlowがあらゆる外部スケジューラに勝つ証拠ではありません。

対応パーセンタイルブートストラップCI: 20個のブロックインデックスの再標本50,000回、`NumPy default_rng(20261126)`、環境と指標ごとに独立してリセット。

生データとプロトコル: [調査README](docs/evidence/2026-11-26-cgroup-scaling/README.md)、[ramflow-full-study.tar.gz](docs/evidence/2026-11-26-cgroup-scaling/ramflow-full-study.tar.gz)（SHA-256 `558d9274cb3d3628688eb8ff37ea86f80b28a5a9428340c9701b93ddbe41092d`）。試験したリビジョンの`bench/chrome-study/study.py`で、使い捨てVM上で再現します。

この表の限界: 単一ホスト、合成負荷、ヘッドレスChromeダッシュボード、独立したハードウェア再現なし、固定負荷スイープなし、外部スケジューラのベースラインなし。ブロック単位のCIは環境内のばらつきを記述します。以前の2コアChromeおよび合成遅延の実行は、[docs/REAL_CHROME_STUDY.ko.md](docs/REAL_CHROME_STUDY.ko.md) と [docs/evidence/2026-11-18-v0.2-effect/](docs/evidence/2026-11-18-v0.2-effect/) に記録されています。

## クイックスタート

Rust 1.80+が必要です（[Cargo.toml](Cargo.toml) の `rust-version`）。このクレートにサードパーティ依存はありません。

```bash
git clone https://github.com/homesweetlove/RamFlow_Linux && cd RamFlow_Linux
cargo build --release
sudo ./install.sh            # add --enable to start the service immediately
ramflow doctor               # reports which features this machine supports
```

`install.sh`は必要ならリリースバイナリをビルドし、`/usr/local/bin/ramflow`をインストールし、設定がなければ [packaging/ramflow.conf.example](packaging/ramflow.conf.example) から `/etc/ramflow/ramflow.conf` を書き、[packaging/ramflow.service](packaging/ramflow.service) をインストールします。インストールされた設定はdry-runのままです。アンインストールは `sudo ./uninstall.sh [--purge]` です。サービスを停止すると、まず優先度を復元します。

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

`run`と`restore`は`--config <file>`と`--state-dir <dir>`も受け付けます。`run`は`--once`を受け付けます。デフォルトの設定パス: `/etc/ramflow/ramflow.conf`。デフォルトのジャーナルディレクトリ: rootなら `/var/lib/ramflow`、それ以外は `$XDG_STATE_HOME/ramflow` または `~/.local/state/ramflow`。

最小設定（コメント付きの完全なファイル: [packaging/ramflow.conf.example](packaging/ramflow.conf.example)）:

```ini
dry_run = true                  # default: observe only
auto = false                    # default: off; needs a known foreground
yield = /usr/bin/ffmpeg         # and/or name jobs that may yield
protect = comm:obs              # never touch these
foreground_cmd = hyprctl activewindow -j | jq .pid   # Wayland: print focused pid
```

X11のフォアグラウンド検出は`xprop`を使います。Waylandでは、フォーカス中のウィンドウのpidを出力するコマンドを`foreground_cmd`に設定します。既知のフォアグラウンドがなくても、`yield`はマシン全体のCPU PSIで動作します。`auto`と`trim_idle`はオフのままです。

現在のパーサに合うその他のキーには、`interval_ms`（デフォルト2000）、`nice_target`（デフォルト19）、`use_autogroup`（デフォルトtrue）、`autogroup_cgroup_guard`（デフォルトtrue）、`auto_hog_cpu`（35）、`auto_hog_cpu_busy`（15）、`trim_idle`（false）があります。

## 安全性 / 可逆性

| 状況 | 動作 |
|---|---|
| 初回起動 | Dry-run。何かを変えるには `--apply` または `dry_run = false` が必要 |
| フォアグラウンドが待っていない | マシンがどれほど忙しくても何も触らない |
| 変更前 | 元の値をジャーナルへ原子的に**先に**書く。失敗したら何も変えない |
| フォアグラウンドアプリ | そのプロセス、子、同名の対、およびそれらが占めるセッションは決して下げない |
| 保護対象プログラムと共有するセッション | セッション全体は下げず、単一プロセスだけを下げる |
| ユーザーが下げたジョブへ切り替える | 直ちに復元 |
| 最も強い段階でも効果がなかった | すべて復元し、イベントを記録し、デーモンが一時停止する（`retry_after_secs`、デフォルト120） |
| 圧迫の終了 / `SIGTERM` | すべて復元 |
| クラッシュ（`kill -9`、電源喪失） | 次回起動、または `ramflow restore` がジャーナルを再生する。ジャーナル書き込みと適用のあいだのクラッシュも含む |
| その間にユーザーが値を変えた | ユーザーの値が残る |
| PIDの再利用 | 同一性はpid **と** 開始時刻 |
| 再起動 | 前回起動のジャーナルは破棄する |
| 元に戻す権限がない | rootまたは `CAP_SYS_NICE` がなければ `--apply` を拒否する |
| 組み込みの保護集合 | `systemd`、`sshd`、`Xorg`、`gnome-shell`、`pipewire`、コンポジタ、`ramflow`、… |
| `auto` | デフォルトでオフ。uid &lt; 1000 はスキップ。既知のフォアグラウンドが必要 |

systemdユニットは `CAP_SYS_NICE`、`CAP_SYS_PTRACE`、`CAP_DAC_OVERRIDE`（他ユーザーの `/proc/<pid>/autogroup` への書き込みに必要）を付与します。最後のcapabilityがない場合、セッションの引き下げはプロセス単位のniceにフォールバックします。

[docs/evidence/2026-11-19-overhead/results.json](docs/evidence/2026-11-19-overhead/results.json) のデーモンオーバーヘッド: リリースバイナリ 645,264 バイト。負荷下の60秒autoモードサンプルは、追加のアイドルプロセス0のときコア1つの0.07%とRSS 2,664 KiB、アイドルプロセス2,000のとき1.13%と3,244 KiB、スレッド1。

## 制限

- CLIとsystemdサービスのみ。GUIはありません。
- 既知のフォアグラウンドがないと、RamFlowはどのプログラムを使っているか判断できません。`auto`と`trim_idle`はオフのままです。
- セッション全体を下げると、そのセッションの他のメンバーも遅くなります。保護対象プログラムを含むセッションは、セッション全体としては決して下げません。
- RamFlowはタスク範囲とセッション範囲を選ぶためにCPU cgroup所属を読みます。niceとautogroupの値を変更します。`cpu.weight`の書き込み、コアの固定、スワップの変更はしません。
- 8環境のChrome調査はHyper-Vホスト1台で実行しました。現在の`main`におけるARM64の範囲はCIのビルド/テストであり、そのChrome調査ではありません。
- `process_madvise`の成功は確認しました。実際のRAM削減はスワップ/zramに依存し、元のスワップなし試験マシンでは観測されませんでした。

## ライセンス

MIT — [LICENSE](LICENSE) を参照してください。
