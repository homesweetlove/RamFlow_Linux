<p align="center">
  <a href="./README.md">English</a> |
  <a href="./README.ko.md">한국어</a> |
  <a href="./README.ja.md">日本語</a> |
  <a href="./README.zh-CN.md">简体中文</a> |
  <a href="./README.es.md">Español</a> |
  <strong>Deutsch</strong> |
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

RamFlow ist ein abhängigkeitsfreier Rust-Daemon, der misst, wie lange der Vordergrundprozess auf eine CPU wartet, die Nice-Priorität ausgewählter Hintergrundarbeit nur senkt, solange dieses Warten tatsächlich besteht, und jede Änderung journalisiert, damit die ursprünglichen Werte wiederhergestellt werden können.

[Chrome-Studie in 8 Umgebungen](docs/evidence/2026-11-26-cgroup-scaling/README.md) · [Rohdatenarchiv](docs/evidence/2026-11-26-cgroup-scaling/ramflow-full-study.tar.gz) · [interaktiver Vergleich](https://homesweetlove.github.io/work.html#ramflow-linux) · [Designnotizen (Koreanisch)](docs/DESIGN.ko.md) · [Windows-Version](https://github.com/homesweetlove/RamFlow_Windows)

## Problem und Design

Auf einem belasteten Linux-Desktop kann das Programm, das Sie verwenden, einen großen Teil seiner Zeit in der Run-Queue warten. `nice` auf eine einzelne PID bewirkt oft nichts Nützliches: Mit Scheduler-Autogroups wird die CPU zuerst auf Sitzungen aufgeteilt, sodass das Absenken eines Prozesses in einer anderen Sitzung den Anteil dieser Sitzung kaum ändert. Alles blind abzusenken verlangsamt auch Shells, SSH und den Vordergrund selbst.

RamFlow behandelt dies als umkehrbare Regelschleife:

1. **Überwachen.** Laufzeit und Run-Queue-Verzögerung aus `/proc/<pid>/schedstat` lesen. Hohe CPU-Nutzung allein löst keine Intervention aus, wenn der Vordergrund bekannt ist. Kann der Vordergrund nicht identifiziert werden, fällt der Daemon auf die maschinenweite CPU-Stillstandsrate aus PSI zurück.
2. **Klassifizieren.** Ziele kommen aus der `yield`-Liste und, wenn `auto = true`, von Prozessen, die dauerhaft hohe CPU halten. Der Geltungsbereich hängt vom cgroup-Kontext ab: Wenn eine aktive CPU-cgroup Autogroup übersteuert, bleibt die Steuerung auf Task-Ebene; andernfalls kann eine getrennte Sitzung ohne geschützte Mitglieder als Ganzes über `/proc/<pid>/autogroup` abgesenkt werden.
3. **Anpassen.** Nice-Werte bewegen sich auf der Leiter `5 → 10 → 15 → 19`, begrenzt durch `nice_target` (Standard 19). Der Eingriff beginnt bei Nice 10. Linux speichert Nice **pro Thread**, daher wird jeder Thread eines Jobs aktualisiert.
4. **Wiederherstellen.** Ursprüngliche Werte werden **vor** jeder Änderung auf die Festplatte geschrieben. Prioritäten kehren zurück, wenn das Warten endet, der Benutzer zu einem abgesenkten Job wechselt, `SIGTERM` eintrifft oder der stärkste Schritt das Warten nicht verringert. Nach einem Absturz spielt der nächste Start oder `ramflow restore` das Journal erneut ab. Ein Wert, den der Benutzer inzwischen geändert hat, bleibt unangetastet.

Speicherdruck senkt niemals die Priorität. Optionales `trim_idle` (standardmäßig aus) kann den Kernel bitten, untätigen anonymen Speicher großer, lange untätiger Benutzeranwendungen unter kritischem Speicherdruck zurückzufordern (`process_madvise(MADV_PAGEOUT)`, Linux 5.10+).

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

## Benchmark-Ergebnisse

Die zentralen Zahlen stammen aus der cgroup-bewussten Chrome-Studie vom 2026-11-26. Sie wurden aus dem Rohdatenarchiv in diesem Repository neu berechnet: nearest-rank-p95 pro Versuch, Median von 20 Block-p95-Werten, Reduktion = `100 × (1 − median(auto) / median(off))`.

Protokoll: eine Hyper-V-Ubuntu-VM, Linux `6.8.0-151-generic`, Chrome `158.0.8127.88`, Node `v22.23.5`, RamFlow 0.2.0 bei der Forschungsrevision [`b36c432`](https://github.com/homesweetlove/RamFlow_Linux/tree/b36c4321fe85ad47d2bf3038e86216ea62a8ff04). Acht Umgebungen = `{2,4,6,8}` vCPUs × `{nicht-root Benutzer-Sitzungs-CPU-cgroup, Root-cgroup}`. Synthetische SHA-256-Last mit 4 Hintergrundprozessen pro vCPU, jeweils 2 Threads. Arme: `off`, `auto_group`, `auto_task`, `auto`. 20 randomisierte gepaarte Blöcke pro Umgebung, 30 Such- + 30 Sortiermessungen pro Arm und Block. Summen: 160 Blöcke, 640 Armausführungen, **38,400** Operationsmessungen.

| vCPU | cgroup | Suche p95 off → auto | Suchreduktion (95%-KI) | Sortierung p95 off → auto | Sortierreduktion (95%-KI) | Hintergrunddurchsatz |
|---:|---|---:|---:|---:|---:|---:|
| 2 | non-root | 321.4 → 51.3 ms | 84.0% [83.1, 86.1] | 326.9 → 48.1 ms | 85.3% [82.8, 86.4] | −7.3% |
| 2 | root | 386.6 → 51.4 ms | 86.7% [85.3, 88.5] | 372.9 → 49.7 ms | 86.7% [85.2, 87.3] | −9.6% |
| 4 | non-root | 334.9 → 54.5 ms | 83.7% [82.9, 85.5] | 340.6 → 55.9 ms | 83.6% [82.6, 84.3] | −4.0% |
| 4 | root | 472.3 → 62.9 ms | 86.7% [83.0, 88.7] | 446.0 → 60.7 ms | 86.4% [84.3, 88.7] | −5.2% |
| 6 | non-root | 391.4 → 61.5 ms | 84.3% [83.6, 84.8] | 386.0 → 63.5 ms | 83.5% [82.5, 84.2] | −1.3% |
| 6 | root | 435.3 → 63.8 ms | 85.3% [84.0, 86.1] | 418.0 → 64.8 ms | 84.5% [83.2, 85.5] | −3.9% |
| 8 | non-root | 423.7 → 64.6 ms | 84.8% [84.2, 85.6] | 411.2 → 67.4 ms | 83.6% [83.0, 84.4] | −1.3% |
| 8 | root | 494.3 → 66.9 ms | 86.5% [84.4, 88.0] | 473.8 → 65.1 ms | 86.3% [84.6, 88.7] | −0.8% |

Über die acht Umgebungen senkte `auto` das Such-p95 um **83.7–86.7%** und das Sortier-p95 um **83.5–86.7%**, bei Kosten am Hintergrunddurchsatz von **0.8–9.6%**. Alle 640 Rohversuchsdatensätze haben leere Fehlerlisten. Alle 480 aktiven Versuche stellten Prioritäten wieder her und entfernten das Journal.

Die Bereichswahl stimmte mit dem cgroup-Kontext überein: `auto` zog sich in beiden Kontexten **0/80**-mal zurück; erzwungenes `auto_group` zog sich **80/80** auf der nicht-root CPU-cgroup zurück; erzwungenes `auto_task` zog sich **80/80** auf der Root-cgroup zurück. Das stützt die Wahl des Bereichs anhand des cgroup-Kontexts. Es ist kein Beleg dafür, dass RamFlow jeden externen Scheduler schlägt.

Gepaarte Perzentil-Bootstrap-KIs: 50,000 Resamples der 20 Blockindizes, `NumPy default_rng(20261126)`, unabhängig für jede Umgebung und Metrik zurückgesetzt.

Rohdaten und Protokoll: [Studien-README](docs/evidence/2026-11-26-cgroup-scaling/README.md), [ramflow-full-study.tar.gz](docs/evidence/2026-11-26-cgroup-scaling/ramflow-full-study.tar.gz) (SHA-256 `558d9274cb3d3628688eb8ff37ea86f80b28a5a9428340c9701b93ddbe41092d`). Reproduzieren mit `bench/chrome-study/study.py` bei der getesteten Revision, in einer Wegwerf-VM.

Grenzen dieser Tabelle: einzelner Host, synthetische Last, headless Chrome-Dashboard, keine unabhängige Hardware-Replikation, kein Sweep mit fester Last, keine Baseline eines externen Schedulers. Blockweise KIs beschreiben die Variabilität innerhalb der Umgebung. Frühere 2-Kern-Chrome- und synthetische Latenzläufe sind in [docs/REAL_CHROME_STUDY.ko.md](docs/REAL_CHROME_STUDY.ko.md) und [docs/evidence/2026-11-18-v0.2-effect/](docs/evidence/2026-11-18-v0.2-effect/) dokumentiert.

## Schnellstart

Benötigt Rust 1.80+ (`rust-version` in [Cargo.toml](Cargo.toml)). Die Crate hat keine Drittanbieter-Abhängigkeiten.

```bash
git clone https://github.com/homesweetlove/RamFlow_Linux && cd RamFlow_Linux
cargo build --release
sudo ./install.sh            # add --enable to start the service immediately
ramflow doctor               # reports which features this machine supports
```

`install.sh` baut bei Bedarf das Release-Binary, installiert `/usr/local/bin/ramflow`, schreibt `/etc/ramflow/ramflow.conf` aus [packaging/ramflow.conf.example](packaging/ramflow.conf.example), wenn keine Konfiguration existiert, und installiert [packaging/ramflow.service](packaging/ramflow.service). Die installierte Konfiguration bleibt im Dry-Run. Deinstallation mit `sudo ./uninstall.sh [--purge]`; das Stoppen des Dienstes stellt zuerst die Prioritäten wieder her.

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

`run` und `restore` akzeptieren außerdem `--config <file>` und `--state-dir <dir>`. `run` akzeptiert `--once`. Standard-Konfigurationspfad: `/etc/ramflow/ramflow.conf`. Standard-Journalverzeichnis: `/var/lib/ramflow` als root, sonst `$XDG_STATE_HOME/ramflow` oder `~/.local/state/ramflow`.

Minimale Konfiguration (vollständige kommentierte Datei: [packaging/ramflow.conf.example](packaging/ramflow.conf.example)):

```ini
dry_run = true                  # default: observe only
auto = false                    # default: off; needs a known foreground
yield = /usr/bin/ffmpeg         # and/or name jobs that may yield
protect = comm:obs              # never touch these
foreground_cmd = hyprctl activewindow -j | jq .pid   # Wayland: print focused pid
```

Die X11-Vordergrunderkennung verwendet `xprop`. Unter Wayland setzen Sie `foreground_cmd` auf einen Befehl, der die PID des fokussierten Fensters ausgibt. Ohne bekannten Vordergrund funktioniert `yield` weiterhin mit dem maschinenweiten CPU-PSI; `auto` und `trim_idle` bleiben aus.

Weitere Schlüssel, die zum aktuellen Parser passen, sind `interval_ms` (Standard 2000), `nice_target` (Standard 19), `use_autogroup` (Standard true), `autogroup_cgroup_guard` (Standard true), `auto_hog_cpu` (35), `auto_hog_cpu_busy` (15) und `trim_idle` (false).

## Sicherheit / Umkehrbarkeit

| Situation | Verhalten |
|---|---|
| Erster Start | Dry-Run. `--apply` oder `dry_run = false` ist erforderlich, um etwas zu ändern |
| Vordergrund wartet nicht | Nichts wird angefasst, egal wie beschäftigt die Maschine ist |
| Vor einer Änderung | Der ursprüngliche Wert wird atomar **zuerst** ins Journal geschrieben; schlägt das fehl, wird nichts geändert |
| Vordergrund-App | Ihr Prozess, Kinder, gleichnamige Peers und jede Sitzung, die sie belegen, werden niemals abgesenkt |
| Sitzung, die mit einem geschützten Programm geteilt wird | Die Sitzung wird nicht als Ganzes abgesenkt; nur der einzelne Prozess |
| Benutzer wechselt zu einem abgesenkten Job | Sofort wiederhergestellt |
| Stärkster Schritt hat nicht geholfen | Alles wird wiederhergestellt, ein Ereignis wird protokolliert, und der Daemon pausiert (`retry_after_secs`, Standard 120) |
| Druck endet / `SIGTERM` | Alles wird wiederhergestellt |
| Absturz (`kill -9`, Stromausfall) | Der nächste Start oder `ramflow restore` spielt das Journal erneut ab, einschließlich eines Absturzes zwischen Journal-Schreiben und Anwenden |
| Benutzer hat den Wert inzwischen geändert | Sein Wert bleibt bestehen |
| PID-Wiederverwendung | Identität ist PID **und** Startzeit |
| Neustart | Das Journal des vorherigen Starts wird verworfen |
| Kein Recht zum Rückgängigmachen | `--apply` wird ohne root oder `CAP_SYS_NICE` abgelehnt |
| Eingebaute geschützte Menge | `systemd`, `sshd`, `Xorg`, `gnome-shell`, `pipewire`, Compositoren, `ramflow`, … |
| `auto` | Standardmäßig aus; überspringt uid &lt; 1000; benötigt einen bekannten Vordergrund |

Die systemd-Unit gewährt `CAP_SYS_NICE`, `CAP_SYS_PTRACE` und `CAP_DAC_OVERRIDE` (nötig, um `/proc/<pid>/autogroup` eines anderen Benutzers zu schreiben). Ohne die letzte Capability fällt das Absenken der Sitzung auf Nice pro Prozess zurück.

Daemon-Overhead aus [docs/evidence/2026-11-19-overhead/results.json](docs/evidence/2026-11-19-overhead/results.json): Release-Binary 645,264 Bytes; eine 60-s-Probe im Auto-Modus unter Last nutzte 0.07% eines Kerns und 2,664 KiB RSS bei 0 zusätzlichen untätigen Prozessen, 1.13% und 3,244 KiB bei 2,000 untätigen Prozessen, 1 Thread.

## Einschränkungen

- Nur CLI und systemd-Dienst; keine GUI.
- Ohne bekannten Vordergrund kann RamFlow nicht erkennen, welches Programm Sie verwenden; `auto` und `trim_idle` bleiben aus.
- Das Absenken einer ganzen Sitzung verlangsamt auch andere Mitglieder dieser Sitzung. Sitzungen, die geschützte Programme enthalten, werden niemals als Ganzes abgesenkt.
- RamFlow liest die CPU-cgroup-Mitgliedschaft, um Task- gegenüber Sitzungsbereich zu wählen. Es ändert Nice- und Autogroup-Werte. Es schreibt kein `cpu.weight`, pinnt keine Kerne und ändert keinen Swap.
- Die Chrome-Studie in 8 Umgebungen lief auf einem Hyper-V-Host. Die ARM64-Abdeckung auf dem aktuellen `main` ist CI-Build/Test, nicht jene Chrome-Studie.
- Der Erfolg von `process_madvise` wurde geprüft; die tatsächliche RAM-Reduktion hängt von Swap/zram ab und wurde auf der ursprünglichen Testmaschine ohne Swap nicht beobachtet.

## Lizenz

MIT — siehe [LICENSE](LICENSE).
