<p align="center">
  <a href="./README.md">English</a> |
  <a href="./README.ko.md">한국어</a> |
  <a href="./README.ja.md">日本語</a> |
  <a href="./README.zh-CN.md">简体中文</a> |
  <a href="./README.es.md">Español</a> |
  <a href="./README.de.md">Deutsch</a> |
  <strong>Français</strong>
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

RamFlow est un démon Rust sans dépendance qui mesure combien de temps le processus au premier plan attend un CPU, abaisse la priorité nice du travail d’arrière-plan sélectionné uniquement tant que cette attente est réelle, et journalise chaque changement afin de pouvoir restaurer les valeurs d’origine.

[Étude Chrome sur 8 environnements](docs/evidence/2026-11-26-cgroup-scaling/README.md) · [archive des données brutes](docs/evidence/2026-11-26-cgroup-scaling/ramflow-full-study.tar.gz) · [comparaison interactive](https://homesweetlove.github.io/work.html#ramflow-linux) · [notes de conception (coréen)](docs/DESIGN.ko.md) · [version Windows](https://github.com/homesweetlove/RamFlow_Windows)

## Problème et conception

Sur un bureau Linux en contention, le programme que vous utilisez peut passer une grande partie de son temps à attendre dans la file d’exécution. `nice` sur un seul PID ne fait souvent rien d’utile : avec les autogroups du planificateur, le CPU est d’abord réparti entre les sessions, donc abaisser un processus dans une autre session change à peine la part de cette session. Tout abaisser à l’aveugle ralentit aussi les shells, SSH et le premier plan lui-même.

RamFlow traite cela comme une boucle de contrôle réversible :

1. **Surveiller.** Lire le temps d’exécution et le délai de file d’exécution depuis `/proc/<pid>/schedstat`. Une utilisation CPU élevée seule ne déclenche pas d’intervention lorsque le premier plan est connu. Si le premier plan ne peut pas être identifié, le démon se rabat sur le taux de blocage CPU à l’échelle de la machine fourni par PSI.
2. **Classer.** Les cibles viennent de la liste `yield` et, lorsque `auto = true`, des processus qui maintiennent un CPU élevé. La portée dépend du contexte cgroup : si un cgroup CPU actif l’emporte sur l’autogroup, le contrôle reste au niveau de la tâche ; sinon, une session distincte sans membres protégés peut être abaissée dans son ensemble via `/proc/<pid>/autogroup`.
3. **Ajuster.** Les valeurs nice se déplacent sur l’échelle `5 → 10 → 15 → 19`, plafonnées par `nice_target` (19 par défaut). L’intervention commence à nice 10. Linux stocke nice **par thread**, donc chaque thread d’un travail est mis à jour.
4. **Restaurer.** Les valeurs d’origine sont écrites sur disque **avant** tout changement. Les priorités reviennent lorsque l’attente se dissipe, que l’utilisateur passe à un travail abaissé, que `SIGTERM` arrive, ou que l’étape la plus forte ne réduit pas l’attente. Après un plantage, le prochain démarrage ou `ramflow restore` rejoue le journal. Une valeur que l’utilisateur a modifiée entre-temps est laissée telle quelle.

La pression mémoire n’abaisse jamais la priorité. L’option `trim_idle` (désactivée par défaut) peut demander au noyau de récupérer la mémoire anonyme inactive d’applications utilisateur volumineuses et longtemps inactives sous une pression mémoire critique (`process_madvise(MADV_PAGEOUT)`, Linux 5.10+).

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

## Résultats du benchmark

Les chiffres principaux proviennent de l’étude Chrome consciente des cgroups du 2026-11-26. Ils ont été recalculés à partir de l’archive brute de ce dépôt : p95 nearest-rank par essai, médiane de 20 valeurs p95 de bloc, réduction = `100 × (1 − median(auto) / median(off))`.

Protocole : une VM Ubuntu Hyper-V, Linux `6.8.0-151-generic`, Chrome `158.0.8127.88`, Node `v22.23.5`, RamFlow 0.2.0 à la révision de recherche [`b36c432`](https://github.com/homesweetlove/RamFlow_Linux/tree/b36c4321fe85ad47d2bf3038e86216ea62a8ff04). Huit environnements = `{2,4,6,8}` vCPU × `{cgroup CPU de session utilisateur non-root, cgroup root}`. Charge SHA-256 synthétique à 4 processus d’arrière-plan par vCPU, 2 threads chacun. Bras : `off`, `auto_group`, `auto_task`, `auto`. 20 blocs appariés randomisés par environnement, 30 mesures de recherche + 30 de tri par bras et par bloc. Totaux : 160 blocs, 640 exécutions de bras, **38,400** mesures d’opération.

| vCPU | cgroup | Recherche p95 off → auto | Réduction de recherche (IC 95 %) | Tri p95 off → auto | Réduction de tri (IC 95 %) | Débit d’arrière-plan |
|---:|---|---:|---:|---:|---:|---:|
| 2 | non-root | 321.4 → 51.3 ms | 84.0% [83.1, 86.1] | 326.9 → 48.1 ms | 85.3% [82.8, 86.4] | −7.3% |
| 2 | root | 386.6 → 51.4 ms | 86.7% [85.3, 88.5] | 372.9 → 49.7 ms | 86.7% [85.2, 87.3] | −9.6% |
| 4 | non-root | 334.9 → 54.5 ms | 83.7% [82.9, 85.5] | 340.6 → 55.9 ms | 83.6% [82.6, 84.3] | −4.0% |
| 4 | root | 472.3 → 62.9 ms | 86.7% [83.0, 88.7] | 446.0 → 60.7 ms | 86.4% [84.3, 88.7] | −5.2% |
| 6 | non-root | 391.4 → 61.5 ms | 84.3% [83.6, 84.8] | 386.0 → 63.5 ms | 83.5% [82.5, 84.2] | −1.3% |
| 6 | root | 435.3 → 63.8 ms | 85.3% [84.0, 86.1] | 418.0 → 64.8 ms | 84.5% [83.2, 85.5] | −3.9% |
| 8 | non-root | 423.7 → 64.6 ms | 84.8% [84.2, 85.6] | 411.2 → 67.4 ms | 83.6% [83.0, 84.4] | −1.3% |
| 8 | root | 494.3 → 66.9 ms | 86.5% [84.4, 88.0] | 473.8 → 65.1 ms | 86.3% [84.6, 88.7] | −0.8% |

Sur les huit environnements, `auto` a réduit le p95 de recherche de **83.7–86.7%** et le p95 de tri de **83.5–86.7%**, pour un coût de débit d’arrière-plan de **0.8–9.6%**. Les 640 enregistrements bruts d’essai ont des listes d’erreur vides. Les 480 essais actifs ont restauré les priorités et supprimé le journal.

La sélection de portée a correspondu au contexte cgroup : `auto` s’est retiré **0/80** fois dans les deux contextes ; `auto_group` forcé s’est retiré **80/80** sur le cgroup CPU non-root ; `auto_task` forcé s’est retiré **80/80** sur le cgroup root. Cela soutient le choix de la portée à partir du contexte cgroup. Ce n’est pas une preuve que RamFlow bat tout planificateur externe.

IC bootstrap de percentiles appariés : 50,000 rééchantillonnages des 20 indices de bloc, `NumPy default_rng(20261126)`, réinitialisé indépendamment pour chaque environnement et chaque métrique.

Données brutes et protocole : [README de l’étude](docs/evidence/2026-11-26-cgroup-scaling/README.md), [ramflow-full-study.tar.gz](docs/evidence/2026-11-26-cgroup-scaling/ramflow-full-study.tar.gz) (SHA-256 `558d9274cb3d3628688eb8ff37ea86f80b28a5a9428340c9701b93ddbe41092d`). Reproduire avec `bench/chrome-study/study.py` à la révision testée, dans une VM jetable.

Limites de ce tableau : un seul hôte, charge synthétique, tableau de bord Chrome sans interface, pas de réplication matérielle indépendante, pas de balayage à charge fixe, pas de référence de planificateur externe. Les IC au niveau des blocs décrivent la variabilité intra-environnement. Les exécutions antérieures Chrome 2 cœurs et de latence synthétique sont documentées dans [docs/REAL_CHROME_STUDY.ko.md](docs/REAL_CHROME_STUDY.ko.md) et [docs/evidence/2026-11-18-v0.2-effect/](docs/evidence/2026-11-18-v0.2-effect/).

## Démarrage rapide

Nécessite Rust 1.80+ (`rust-version` dans [Cargo.toml](Cargo.toml)). La crate n’a aucune dépendance tierce.

```bash
git clone https://github.com/homesweetlove/RamFlow_Linux && cd RamFlow_Linux
cargo build --release
sudo ./install.sh            # add --enable to start the service immediately
ramflow doctor               # reports which features this machine supports
```

`install.sh` construit le binaire release si besoin, installe `/usr/local/bin/ramflow`, écrit `/etc/ramflow/ramflow.conf` à partir de [packaging/ramflow.conf.example](packaging/ramflow.conf.example) lorsqu’aucune configuration n’existe, et installe [packaging/ramflow.service](packaging/ramflow.service). La configuration installée reste en dry-run. Désinstaller avec `sudo ./uninstall.sh [--purge]` ; l’arrêt du service restaure d’abord les priorités.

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

`run` et `restore` acceptent aussi `--config <file>` et `--state-dir <dir>`. `run` accepte `--once`. Chemin de configuration par défaut : `/etc/ramflow/ramflow.conf`. Répertoire de journal par défaut : `/var/lib/ramflow` en root, sinon `$XDG_STATE_HOME/ramflow` ou `~/.local/state/ramflow`.

Configuration minimale (fichier complet commenté : [packaging/ramflow.conf.example](packaging/ramflow.conf.example)) :

```ini
dry_run = true                  # default: observe only
auto = false                    # default: off; needs a known foreground
yield = /usr/bin/ffmpeg         # and/or name jobs that may yield
protect = comm:obs              # never touch these
foreground_cmd = hyprctl activewindow -j | jq .pid   # Wayland: print focused pid
```

La détection du premier plan sous X11 utilise `xprop`. Sous Wayland, définissez `foreground_cmd` sur une commande qui affiche le pid de la fenêtre au focus. Sans premier plan connu, `yield` fonctionne encore grâce au PSI CPU à l’échelle de la machine ; `auto` et `trim_idle` restent désactivés.

D’autres clés correspondant à l’analyseur actuel incluent `interval_ms` (2000 par défaut), `nice_target` (19 par défaut), `use_autogroup` (true par défaut), `autogroup_cgroup_guard` (true par défaut), `auto_hog_cpu` (35), `auto_hog_cpu_busy` (15) et `trim_idle` (false).

## Sécurité / réversibilité

| Situation | Comportement |
|---|---|
| Premier démarrage | Dry-run. `--apply` ou `dry_run = false` est requis pour changer quoi que ce soit |
| Le premier plan n’attend pas | Rien n’est touché, quelle que soit la charge de la machine |
| Avant un changement | La valeur d’origine est écrite dans le journal de façon atomique **d’abord** ; si cela échoue, rien n’est changé |
| Application au premier plan | Son processus, ses enfants, ses pairs de même nom et toute session qu’ils occupent ne sont jamais abaissés |
| Session partagée avec un programme protégé | La session n’est pas abaissée dans son ensemble ; seul le processus unique l’est |
| L’utilisateur passe à un travail abaissé | Restauré immédiatement |
| L’étape la plus forte n’a pas aidé | Tout est restauré, un événement est journalisé, et le démon se met en pause (`retry_after_secs`, 120 par défaut) |
| Fin de la pression / `SIGTERM` | Tout est restauré |
| Plantage (`kill -9`, coupure d’alimentation) | Le prochain démarrage, ou `ramflow restore`, rejoue le journal, y compris un plantage entre l’écriture du journal et l’application |
| L’utilisateur a changé la valeur entre-temps | Sa valeur est conservée |
| Réutilisation de PID | L’identité est le pid **et** l’heure de démarrage |
| Redémarrage | Le journal du démarrage précédent est abandonné |
| Aucun privilège pour annuler | `--apply` est refusé sans root ni `CAP_SYS_NICE` |
| Ensemble protégé intégré | `systemd`, `sshd`, `Xorg`, `gnome-shell`, `pipewire`, compositeurs, `ramflow`, … |
| `auto` | Désactivé par défaut ; ignore uid &lt; 1000 ; nécessite un premier plan connu |

L’unité systemd accorde `CAP_SYS_NICE`, `CAP_SYS_PTRACE` et `CAP_DAC_OVERRIDE` (nécessaire pour écrire le `/proc/<pid>/autogroup` d’un autre utilisateur). Sans la dernière capability, l’abaissement de session se rabat sur le nice par processus.

Surcharge du démon d’après [docs/evidence/2026-11-19-overhead/results.json](docs/evidence/2026-11-19-overhead/results.json) : binaire release 645,264 octets ; un échantillon de 60 s en mode auto sous charge a utilisé 0.07% d’un cœur et 2,664 KiB de RSS avec 0 processus inactifs supplémentaires, 1.13% et 3,244 KiB avec 2,000 processus inactifs, 1 thread.

## Limitations

- CLI et service systemd uniquement ; pas d’interface graphique.
- Sans premier plan connu, RamFlow ne peut pas savoir quel programme vous utilisez ; `auto` et `trim_idle` restent désactivés.
- Abaisser toute une session ralentit aussi les autres membres de cette session. Les sessions qui contiennent des programmes protégés ne sont jamais abaissées dans leur ensemble.
- RamFlow lit l’appartenance au cgroup CPU pour choisir la portée tâche ou session. Il change les valeurs nice et autogroup. Il n’écrit pas `cpu.weight`, n’épingle pas de cœurs et ne change pas le swap.
- L’étude Chrome sur 8 environnements a tourné sur un seul hôte Hyper-V. La couverture ARM64 sur le `main` actuel est la compilation/les tests CI, pas cette étude Chrome.
- Le succès de `process_madvise` a été vérifié ; la réduction réelle de RAM dépend de swap/zram et n’a pas été observée sur la machine de test d’origine sans swap.

## Licence

MIT — voir [LICENSE](LICENSE).
