<p align="center">
  <a href="./README.md">English</a> |
  <a href="./README.ko.md">한국어</a> |
  <a href="./README.ja.md">日本語</a> |
  <a href="./README.zh-CN.md">简体中文</a> |
  <strong>Español</strong> |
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

RamFlow es un demonio Rust sin dependencias que mide cuánto espera el proceso en primer plano por una CPU, reduce la prioridad nice del trabajo en segundo plano seleccionado solo mientras esa espera es real, y registra cada cambio en un diario para poder restaurar los valores originales.

[Estudio de Chrome en 8 entornos](docs/evidence/2026-11-26-cgroup-scaling/README.md) · [archivo de datos brutos](docs/evidence/2026-11-26-cgroup-scaling/ramflow-full-study.tar.gz) · [comparación interactiva](https://homesweetlove.github.io/work.html#ramflow-linux) · [notas de diseño (coreano)](docs/DESIGN.ko.md) · [versión para Windows](https://github.com/homesweetlove/RamFlow_Windows)

## Problema y diseño

En un escritorio Linux con contención, el programa que estás usando puede pasar una gran parte del tiempo esperando en la cola de ejecución. `nice` sobre un solo PID a menudo no hace nada útil: con los autogroups del planificador, la CPU se reparte primero entre sesiones, así que bajar un proceso dentro de otra sesión apenas cambia la parte de esa sesión. Bajarlo todo a ciegas también ralentiza los shells, SSH y el propio primer plano.

RamFlow trata esto como un bucle de control reversible:

1. **Monitorizar.** Leer el tiempo de ejecución y el retraso en la cola de ejecución desde `/proc/<pid>/schedstat`. Un uso alto de CPU por sí solo no dispara la intervención cuando se conoce el primer plano. Si no se puede identificar el primer plano, el demonio recurre a la tasa de estancamiento de CPU de toda la máquina según PSI.
2. **Clasificar.** Los objetivos vienen de la lista `yield` y, cuando `auto = true`, de procesos que sostienen un uso alto de CPU. El alcance depende del contexto de cgroup: si un cgroup de CPU activo anula el autogroup, el control permanece a nivel de tarea; de lo contrario, una sesión aparte sin miembros protegidos puede bajarse en conjunto mediante `/proc/<pid>/autogroup`.
3. **Ajustar.** Los valores nice se mueven en la escalera `5 → 10 → 15 → 19`, limitados por `nice_target` (predeterminado 19). La intervención empieza en nice 10. Linux guarda nice **por hilo**, así que se actualiza cada hilo de un trabajo.
4. **Restaurar.** Los valores originales se escriben en disco **antes** de cualquier cambio. Las prioridades vuelven cuando la espera se despeja, el usuario cambia a un trabajo bajado, llega `SIGTERM`, o el paso más fuerte no reduce la espera. Tras un fallo, el siguiente arranque o `ramflow restore` reproduce el diario. Un valor que el usuario cambió entretanto se deja como está.

La presión de memoria nunca baja la prioridad. El `trim_idle` opcional (desactivado por defecto) puede pedir al kernel que reclame la memoria anónima inactiva de aplicaciones de usuario grandes y largo tiempo inactivas bajo presión crítica de memoria (`process_madvise(MADV_PAGEOUT)`, Linux 5.10+).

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

## Resultados del benchmark

Las cifras principales proceden del estudio de Chrome con conocimiento de cgroup del 2026-11-26. Se recalcularon a partir del archivo de datos brutos de este repositorio: p95 nearest-rank por ensayo, mediana de 20 valores p95 de bloque, reducción = `100 × (1 − median(auto) / median(off))`.

Protocolo: una VM Ubuntu en Hyper-V, Linux `6.8.0-151-generic`, Chrome `158.0.8127.88`, Node `v22.23.5`, RamFlow 0.2.0 en la revisión de investigación [`b36c432`](https://github.com/homesweetlove/RamFlow_Linux/tree/b36c4321fe85ad47d2bf3038e86216ea62a8ff04). Ocho entornos = `{2,4,6,8}` vCPU × `{cgroup de CPU de sesión de usuario non-root, cgroup root}`. Carga sintética SHA-256 con 4 procesos en segundo plano por vCPU y 2 hilos cada uno. Brazos: `off`, `auto_group`, `auto_task`, `auto`. 20 bloques emparejados aleatorizados por entorno, 30 mediciones de búsqueda + 30 de ordenación por brazo y bloque. Totales: 160 bloques, 640 ejecuciones de brazo, **38,400** mediciones de operación.

| vCPU | cgroup | Búsqueda p95 off → auto | Reducción de búsqueda (IC 95%) | Ordenación p95 off → auto | Reducción de ordenación (IC 95%) | Rendimiento en segundo plano |
|---:|---|---:|---:|---:|---:|---:|
| 2 | non-root | 321.4 → 51.3 ms | 84.0% [83.1, 86.1] | 326.9 → 48.1 ms | 85.3% [82.8, 86.4] | −7.3% |
| 2 | root | 386.6 → 51.4 ms | 86.7% [85.3, 88.5] | 372.9 → 49.7 ms | 86.7% [85.2, 87.3] | −9.6% |
| 4 | non-root | 334.9 → 54.5 ms | 83.7% [82.9, 85.5] | 340.6 → 55.9 ms | 83.6% [82.6, 84.3] | −4.0% |
| 4 | root | 472.3 → 62.9 ms | 86.7% [83.0, 88.7] | 446.0 → 60.7 ms | 86.4% [84.3, 88.7] | −5.2% |
| 6 | non-root | 391.4 → 61.5 ms | 84.3% [83.6, 84.8] | 386.0 → 63.5 ms | 83.5% [82.5, 84.2] | −1.3% |
| 6 | root | 435.3 → 63.8 ms | 85.3% [84.0, 86.1] | 418.0 → 64.8 ms | 84.5% [83.2, 85.5] | −3.9% |
| 8 | non-root | 423.7 → 64.6 ms | 84.8% [84.2, 85.6] | 411.2 → 67.4 ms | 83.6% [83.0, 84.4] | −1.3% |
| 8 | root | 494.3 → 66.9 ms | 86.5% [84.4, 88.0] | 473.8 → 65.1 ms | 86.3% [84.6, 88.7] | −0.8% |

En los ocho entornos, `auto` redujo el p95 de búsqueda en **83.7–86.7%** y el p95 de ordenación en **83.5–86.7%**, con un coste de rendimiento en segundo plano de **0.8–9.6%**. Los 640 registros brutos de ensayo tienen listas de error vacías. Los 480 ensayos activos restauraron las prioridades y eliminaron el diario.

La selección de alcance coincidió con el contexto de cgroup: `auto` se retiró **0/80** veces en ambos contextos; `auto_group` forzado se retiró **80/80** en el cgroup de CPU non-root; `auto_task` forzado se retiró **80/80** en el cgroup root. Eso respalda elegir el alcance a partir del contexto de cgroup. No es evidencia de que RamFlow supere a todo planificador externo.

IC bootstrap de percentiles emparejados: 50,000 remuestreos de los 20 índices de bloque, `NumPy default_rng(20261126)`, reiniciado de forma independiente para cada entorno y métrica.

Datos brutos y protocolo: [README del estudio](docs/evidence/2026-11-26-cgroup-scaling/README.md), [ramflow-full-study.tar.gz](docs/evidence/2026-11-26-cgroup-scaling/ramflow-full-study.tar.gz) (SHA-256 `558d9274cb3d3628688eb8ff37ea86f80b28a5a9428340c9701b93ddbe41092d`). Reproducir con `bench/chrome-study/study.py` en la revisión ensayada, en una VM desechable.

Límites de esta tabla: un solo host, carga sintética, panel de Chrome sin interfaz, sin replicación independiente de hardware, sin barrido de carga fija, sin línea base de planificador externo. Los IC a nivel de bloque describen la variabilidad dentro del entorno. Las ejecuciones anteriores de Chrome de 2 núcleos y de latencia sintética están documentadas en [docs/REAL_CHROME_STUDY.ko.md](docs/REAL_CHROME_STUDY.ko.md) y [docs/evidence/2026-11-18-v0.2-effect/](docs/evidence/2026-11-18-v0.2-effect/).

## Inicio rápido

Necesita Rust 1.80+ (`rust-version` en [Cargo.toml](Cargo.toml)). El crate no tiene dependencias de terceros.

```bash
git clone https://github.com/homesweetlove/RamFlow_Linux && cd RamFlow_Linux
cargo build --release
sudo ./install.sh            # add --enable to start the service immediately
ramflow doctor               # reports which features this machine supports
```

`install.sh` construye el binario de release si hace falta, instala `/usr/local/bin/ramflow`, escribe `/etc/ramflow/ramflow.conf` a partir de [packaging/ramflow.conf.example](packaging/ramflow.conf.example) cuando no existe configuración, e instala [packaging/ramflow.service](packaging/ramflow.service). La configuración instalada permanece en dry-run. Desinstalar con `sudo ./uninstall.sh [--purge]`; al detener el servicio se restauran primero las prioridades.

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

`run` y `restore` también aceptan `--config <file>` y `--state-dir <dir>`. `run` acepta `--once`. Ruta de configuración predeterminada: `/etc/ramflow/ramflow.conf`. Directorio de diario predeterminado: `/var/lib/ramflow` como root; si no, `$XDG_STATE_HOME/ramflow` o `~/.local/state/ramflow`.

Configuración mínima (archivo completo comentado: [packaging/ramflow.conf.example](packaging/ramflow.conf.example)):

```ini
dry_run = true                  # default: observe only
auto = false                    # default: off; needs a known foreground
yield = /usr/bin/ffmpeg         # and/or name jobs that may yield
protect = comm:obs              # never touch these
foreground_cmd = hyprctl activewindow -j | jq .pid   # Wayland: print focused pid
```

La detección del primer plano en X11 usa `xprop`. En Wayland, asigne a `foreground_cmd` un comando que imprima el pid de la ventana enfocada. Sin un primer plano conocido, `yield` sigue funcionando con el PSI de CPU de toda la máquina; `auto` y `trim_idle` permanecen desactivados.

Otras claves que coinciden con el analizador actual incluyen `interval_ms` (predeterminado 2000), `nice_target` (predeterminado 19), `use_autogroup` (predeterminado true), `autogroup_cgroup_guard` (predeterminado true), `auto_hog_cpu` (35), `auto_hog_cpu_busy` (15) y `trim_idle` (false).

## Seguridad / reversibilidad

| Situación | Comportamiento |
|---|---|
| Primer arranque | Dry-run. Se requiere `--apply` o `dry_run = false` para cambiar cualquier cosa |
| El primer plano no está esperando | No se toca nada, por muy ocupada que esté la máquina |
| Antes de un cambio | El valor original se escribe en el diario de forma atómica **primero**; si eso falla, no se cambia nada |
| Aplicación en primer plano | Su proceso, hijos, pares con el mismo nombre y cualquier sesión que ocupen nunca se bajan |
| Sesión compartida con un programa protegido | La sesión no se baja en conjunto; solo se baja el proceso individual |
| El usuario cambia a un trabajo bajado | Se restaura de inmediato |
| El paso más fuerte no ayudó | Se restaura todo, se registra un evento y el demonio se pausa (`retry_after_secs`, predeterminado 120) |
| Termina la presión / `SIGTERM` | Se restaura todo |
| Fallo (`kill -9`, pérdida de alimentación) | El siguiente arranque, o `ramflow restore`, reproduce el diario, incluido un fallo entre la escritura del diario y la aplicación |
| El usuario cambió el valor entretanto | Prevalece su valor |
| Reutilización de PID | La identidad es el pid **y** la hora de inicio |
| Reinicio | Se descarta el diario del arranque anterior |
| Sin privilegio para deshacer | `--apply` se rechaza sin root o `CAP_SYS_NICE` |
| Conjunto protegido integrado | `systemd`, `sshd`, `Xorg`, `gnome-shell`, `pipewire`, compositores, `ramflow`, … |
| `auto` | Desactivado por defecto; omite uid &lt; 1000; necesita un primer plano conocido |

La unidad systemd concede `CAP_SYS_NICE`, `CAP_SYS_PTRACE` y `CAP_DAC_OVERRIDE` (necesario para escribir el `/proc/<pid>/autogroup` de otro usuario). Sin la última capability, la bajada de sesión recurre al nice por proceso.

Sobrecarga del demonio según [docs/evidence/2026-11-19-overhead/results.json](docs/evidence/2026-11-19-overhead/results.json): binario de release 645,264 bytes; una muestra de 60 s en modo auto bajo carga usó el 0.07% de un núcleo y 2,664 KiB de RSS con 0 procesos inactivos extra, 1.13% y 3,244 KiB con 2,000 procesos inactivos, 1 hilo.

## Limitaciones

- Solo CLI y servicio systemd; sin GUI.
- Sin un primer plano conocido, RamFlow no puede saber qué programa estás usando; `auto` y `trim_idle` permanecen desactivados.
- Bajar una sesión entera también ralentiza a los demás miembros de esa sesión. Las sesiones que contienen programas protegidos nunca se bajan en conjunto.
- RamFlow lee la pertenencia al cgroup de CPU para elegir el alcance de tarea o de sesión. Cambia los valores nice y de autogroup. No escribe `cpu.weight`, no fija núcleos ni cambia el swap.
- El estudio de Chrome en 8 entornos se ejecutó en un solo host Hyper-V. La cobertura ARM64 en el `main` actual es la compilación/prueba de CI, no ese estudio de Chrome.
- Se comprobó el éxito de `process_madvise`; la reducción real de RAM depende de swap/zram y no se observó en la máquina de prueba original sin swap.

## Licencia

MIT — véase [LICENSE](LICENSE).
