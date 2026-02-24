# HazNet

Network tuning tool for Linux. GUI and TUI, does everything from interrupt coalescing to sysctl tweaks without needing to memorise ethtool flags.

Built this because I got sick of writing the same bash scripts every time I wanted to tune a NIC. Every setting has a plain-English explanation so you don't need to read kernel docs to know what something does.

![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-blue)
![License: MIT](https://img.shields.io/badge/License-MIT-green)
![Platform: Linux](https://img.shields.io/badge/Platform-Linux-orange)

## What it does

- **Desktop GUI** (PyQt6) with 10 tabs — each setting has a description, latency/throughput impact indicator, and recommendations
- **Terminal TUI** (curses) — same features, works over SSH
- Auto-detects your NICs, shows driver, firmware, link speed
- **NIC hardware tuning** via ethtool:
  - Interrupt coalescing (adaptive DIM, rx-usecs, tx-usecs)
  - Ring buffers, channel/queue counts
  - Offloads (GRO, TSO, GSO, LRO, checksums)
  - Flow control
- **Kernel sysctl tuning**:
  - Busy polling, socket buffer sizes, TCP scaling
  - Congestion control (bbr, cubic, etc.)
  - Queue discipline (fq, fq_codel, cake)
- **IRQ / RPS / XPS steering**:
  - Per-IRQ CPU affinity
  - RPS/XPS mask configuration
  - NAPI weight, CPU isolation awareness
- **Profiles** — save/load configs, built-in presets (low latency, throughput, balanced), JSON export/import
- **Boot persistence** — generates a systemd service so settings survive reboots
- **Benchmarking** — ping jitter tests, iperf3 throughput tests

## Install

### Arch / CachyOS

```bash
git clone https://github.com/8hodgsonkh/haznet.git
cd haznet
makepkg -si
```

Installs the package, desktop entry, icon, and polkit policy for auto-elevation.

### Other distros (Debian, Fedora, etc.)

```bash
git clone https://github.com/8hodgsonkh/haznet.git
cd haznet
sudo ./install.sh
```

Auto-detects your package manager. Uninstall with `sudo ./install.sh --remove`.

### Manual

```bash
sudo pip install .
sudo cp haznet.desktop /usr/share/applications/
sudo cp haznet.svg /usr/share/icons/hicolor/scalable/apps/
sudo cp org.haznet.policy /usr/share/polkit-1/actions/
```

## Dependencies

- Python 3.10+
- PyQt6
- ethtool
- iproute2
- Optional: iperf3 (benchmarking), polkit (GUI elevation)

## Usage

**GUI** — find "HazNet" in your app menu, or run `haznet-gui`

**TUI** — `sudo haznet`

**Non-interactive** (scripts/systemd):
```bash
sudo haznet --apply-profile gaming --interface eth0 --non-interactive
sudo haznet --restore-baseline --interface eth0 --non-interactive
```

**Boot persistence** — configure your settings, save a profile, go to Boot Service → Install. Creates a systemd oneshot at `/etc/systemd/system/haznet.service`.

## Config location

```
~/.haznet/
├── profiles/        # saved profiles
├── benchmarks/      # benchmark results
├── baseline.json    # original NIC state
└── history.log      # what was changed and when
```

## Project layout

```
haznet/
├── __init__.py
├── __main__.py
├── main.py              # TUI (curses)
├── gui.py               # GUI (PyQt6)
├── interface.py         # NIC detection
├── ethtool_wrapper.py   # ethtool interface
├── sysctl_manager.py    # kernel sysctl tuning
├── irq_manager.py       # IRQ/RPS/XPS/NAPI
├── profile_manager.py   # profile save/load
├── service_manager.py   # systemd service
└── benchmark.py         # ping/iperf3
```

## License

MIT — Hazza
