# HazNet — Advanced Linux Network Performance Tuning Tool
# Copyright (c) 2025-2026 Hazza. All rights reserved.
# Licensed under the MIT License. See LICENSE.md for details.

"""
sysctl_manager.py — Kernel network sysctl parameter management.

Reads and modifies sysctl parameters related to network performance:
  - net.core.busy_poll / busy_read
  - net.core.rmem_max / wmem_max
  - net.ipv4.tcp_low_latency
  - net.core.netdev_max_backlog
  - TCP buffer scaling
  - Queueing discipline (fq / fq_codel)
  - BBR congestion control
"""

import os
import subprocess
from typing import Any, Dict, List, Optional, Tuple


# ─── Sysctl keys we manage ──────────────────────────────────────────────────

MANAGED_SYSCTLS = {
    # Core network
    "net.core.busy_poll": {
        "desc": "Busy-poll timeout (µs) for socket poll/select",
        "type": "int",
        "min": 0,
        "max": 200000,
    },
    "net.core.busy_read": {
        "desc": "Busy-read timeout (µs) for socket reads",
        "type": "int",
        "min": 0,
        "max": 200000,
    },
    "net.core.rmem_max": {
        "desc": "Max receive socket buffer size (bytes)",
        "type": "int",
        "min": 4096,
        "max": 536870912,
    },
    "net.core.wmem_max": {
        "desc": "Max send socket buffer size (bytes)",
        "type": "int",
        "min": 4096,
        "max": 536870912,
    },
    "net.core.rmem_default": {
        "desc": "Default receive socket buffer size (bytes)",
        "type": "int",
        "min": 4096,
        "max": 536870912,
    },
    "net.core.wmem_default": {
        "desc": "Default send socket buffer size (bytes)",
        "type": "int",
        "min": 4096,
        "max": 536870912,
    },
    "net.core.netdev_max_backlog": {
        "desc": "Max packets queued on INPUT side",
        "type": "int",
        "min": 100,
        "max": 1000000,
    },
    "net.core.netdev_budget": {
        "desc": "NAPI budget (max packets per poll cycle)",
        "type": "int",
        "min": 100,
        "max": 100000,
    },
    "net.core.netdev_budget_usecs": {
        "desc": "NAPI budget time limit (µs)",
        "type": "int",
        "min": 1000,
        "max": 100000,
    },
    "net.core.somaxconn": {
        "desc": "Max listen() backlog",
        "type": "int",
        "min": 128,
        "max": 65535,
    },
    "net.core.optmem_max": {
        "desc": "Max ancillary buffer size per socket",
        "type": "int",
        "min": 4096,
        "max": 536870912,
    },
    # IPv4 TCP
    "net.ipv4.tcp_low_latency": {
        "desc": "Prefer low latency over throughput (deprecated 4.14+)",
        "type": "bool",
        "min": 0,
        "max": 1,
    },
    "net.ipv4.tcp_fastopen": {
        "desc": "TCP Fast Open bitmask (0=off, 1=client, 2=server, 3=both)",
        "type": "int",
        "min": 0,
        "max": 3,
    },
    "net.ipv4.tcp_rmem": {
        "desc": "TCP receive buffer (min default max)",
        "type": "triple",
    },
    "net.ipv4.tcp_wmem": {
        "desc": "TCP send buffer (min default max)",
        "type": "triple",
    },
    "net.ipv4.tcp_mtu_probing": {
        "desc": "TCP MTU probing (0=off, 1=default, 2=force)",
        "type": "int",
        "min": 0,
        "max": 2,
    },
    "net.ipv4.tcp_timestamps": {
        "desc": "TCP timestamps (RFC 1323)",
        "type": "bool",
        "min": 0,
        "max": 1,
    },
    "net.ipv4.tcp_sack": {
        "desc": "TCP selective acknowledgements",
        "type": "bool",
        "min": 0,
        "max": 1,
    },
    "net.ipv4.tcp_window_scaling": {
        "desc": "TCP window scaling (RFC 1323)",
        "type": "bool",
        "min": 0,
        "max": 1,
    },
    "net.ipv4.tcp_no_metrics_save": {
        "desc": "Don't cache TCP metrics on close",
        "type": "bool",
        "min": 0,
        "max": 1,
    },
    "net.ipv4.tcp_max_syn_backlog": {
        "desc": "Max half-open connections",
        "type": "int",
        "min": 128,
        "max": 65536,
    },
}


def sysctl_read(key: str) -> Optional[str]:
    """Read a sysctl value. Returns None if not available."""
    # Try /proc/sys first (faster than subprocess)
    proc_path = "/proc/sys/" + key.replace(".", "/")
    try:
        with open(proc_path, "r") as f:
            return f.read().strip()
    except OSError:
        pass
    # Fallback to sysctl command
    try:
        result = subprocess.run(
            ["sysctl", "-n", key],
            capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0:
            return result.stdout.strip()
    except Exception:
        pass
    return None


def sysctl_write(key: str, value: str) -> Tuple[bool, str]:
    """Write a sysctl value. Requires root. Returns (success, message)."""
    # Validate key exists
    proc_path = "/proc/sys/" + key.replace(".", "/")
    if not os.path.exists(proc_path):
        return False, f"sysctl key {key} does not exist on this system"
    try:
        result = subprocess.run(
            ["sysctl", "-w", f"{key}={value}"],
            capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0:
            return True, f"{key} = {value}"
        return False, result.stderr.strip() or "Failed"
    except FileNotFoundError:
        return False, "sysctl command not found"
    except subprocess.TimeoutExpired:
        return False, "sysctl command timed out"
    except PermissionError:
        return False, "Permission denied (need root)"


def get_all_managed_values() -> Dict[str, Optional[str]]:
    """Read all managed sysctl values."""
    values = {}
    for key in MANAGED_SYSCTLS:
        values[key] = sysctl_read(key)
    return values


def validate_value(key: str, value: str) -> Tuple[bool, str]:
    """Validate a sysctl value against known constraints."""
    meta = MANAGED_SYSCTLS.get(key)
    if not meta:
        return True, "Unknown key, no validation"

    vtype = meta.get("type", "int")

    if vtype == "triple":
        parts = value.split()
        if len(parts) != 3:
            return False, "Expected 3 space-separated integers (min default max)"
        for p in parts:
            try:
                int(p)
            except ValueError:
                return False, f"'{p}' is not an integer"
        return True, "Valid"

    if vtype in ("int", "bool"):
        try:
            v = int(value)
        except ValueError:
            return False, f"Expected integer, got '{value}'"
        vmin = meta.get("min")
        vmax = meta.get("max")
        if vmin is not None and v < vmin:
            return False, f"Value {v} below minimum {vmin}"
        if vmax is not None and v > vmax:
            return False, f"Value {v} above maximum {vmax}"
        return True, "Valid"

    return True, "No validation rules"


def apply_sysctl_dict(settings: Dict[str, str]) -> List[Tuple[str, bool, str]]:
    """Apply a dictionary of sysctl settings. Returns list of (key, success, message)."""
    results = []
    for key, value in settings.items():
        valid, vmsg = validate_value(key, value)
        if not valid:
            results.append((key, False, f"Validation failed: {vmsg}"))
            continue
        ok, msg = sysctl_write(key, value)
        results.append((key, ok, msg))
    return results


# ─── Congestion control ─────────────────────────────────────────────────────

def get_available_congestion_controls() -> List[str]:
    """Get list of available TCP congestion control algorithms."""
    val = sysctl_read("net.ipv4.tcp_available_congestion_control")
    if val:
        return val.split()
    return []


def get_current_congestion_control() -> Optional[str]:
    """Get current TCP congestion control algorithm."""
    return sysctl_read("net.ipv4.tcp_congestion_control")


def set_congestion_control(algo: str) -> Tuple[bool, str]:
    """Set TCP congestion control algorithm."""
    available = get_available_congestion_controls()
    if algo not in available:
        # Try to load the module
        try:
            subprocess.run(
                ["modprobe", f"tcp_{algo}"],
                capture_output=True, timeout=5
            )
        except Exception:
            pass
        available = get_available_congestion_controls()
        if algo not in available:
            return False, f"'{algo}' not available. Available: {', '.join(available)}"
    return sysctl_write("net.ipv4.tcp_congestion_control", algo)


# ─── Queueing discipline ────────────────────────────────────────────────────

def get_default_qdisc() -> Optional[str]:
    """Get default queueing discipline."""
    return sysctl_read("net.core.default_qdisc")


def set_default_qdisc(qdisc: str) -> Tuple[bool, str]:
    """Set default queueing discipline (fq, fq_codel, pfifo_fast, etc.)."""
    valid_qdiscs = ["fq", "fq_codel", "pfifo_fast", "sfq", "cake", "noqueue"]
    if qdisc not in valid_qdiscs:
        return False, f"Unknown qdisc '{qdisc}'. Valid: {', '.join(valid_qdiscs)}"
    return sysctl_write("net.core.default_qdisc", qdisc)


def set_interface_qdisc(iface: str, qdisc: str) -> Tuple[bool, str]:
    """Set queueing discipline on a specific interface via tc."""
    try:
        # Replace root qdisc
        result = subprocess.run(
            ["tc", "qdisc", "replace", "dev", iface, "root", qdisc],
            capture_output=True, text=True, timeout=10
        )
        if result.returncode != 0:
            return False, result.stderr.strip() or "Failed to set qdisc"
        return True, f"qdisc set to {qdisc} on {iface}"
    except FileNotFoundError:
        return False, "tc command not found"
    except Exception as e:
        return False, str(e)


def get_interface_qdisc(iface: str) -> Optional[str]:
    """Get current queueing discipline on an interface."""
    try:
        result = subprocess.run(
            ["tc", "qdisc", "show", "dev", iface],
            capture_output=True, text=True, timeout=10
        )
        if result.returncode == 0 and result.stdout.strip():
            # Parse first line: "qdisc fq_codel 0: root ..."
            parts = result.stdout.strip().splitlines()[0].split()
            if len(parts) >= 2:
                return parts[1]
    except Exception:
        pass
    return None


# ─── Snapshot for profiles ───────────────────────────────────────────────────

def snapshot_sysctl_config() -> Dict[str, str]:
    """Capture current values of all managed sysctls for profile saving."""
    snap = {}
    for key in MANAGED_SYSCTLS:
        val = sysctl_read(key)
        if val is not None:
            snap[key] = val
    # Also capture congestion control and qdisc
    cc = get_current_congestion_control()
    if cc:
        snap["net.ipv4.tcp_congestion_control"] = cc
    qdisc = get_default_qdisc()
    if qdisc:
        snap["net.core.default_qdisc"] = qdisc
    return snap


def apply_sysctl_config(config: Dict[str, str]) -> List[str]:
    """Apply a sysctl configuration snapshot. Returns list of error messages."""
    errors = []
    for key, value in config.items():
        if key == "net.ipv4.tcp_congestion_control":
            ok, msg = set_congestion_control(value)
            if not ok:
                errors.append(f"{key}: {msg}")
            continue
        if key == "net.core.default_qdisc":
            ok, msg = set_default_qdisc(value)
            if not ok:
                errors.append(f"{key}: {msg}")
            continue
        ok, msg = sysctl_write(key, value)
        if not ok:
            errors.append(f"{key}: {msg}")
    return errors


# ─── Presets ─────────────────────────────────────────────────────────────────

PRESET_LOW_LATENCY = {
    "net.core.busy_poll": "50",
    "net.core.busy_read": "50",
    "net.core.rmem_max": "16777216",
    "net.core.wmem_max": "16777216",
    "net.core.rmem_default": "1048576",
    "net.core.wmem_default": "1048576",
    "net.core.netdev_max_backlog": "50000",
    "net.core.netdev_budget": "600",
    "net.core.netdev_budget_usecs": "8000",
    "net.core.somaxconn": "4096",
    "net.core.optmem_max": "65536",
    "net.ipv4.tcp_fastopen": "3",
    "net.ipv4.tcp_rmem": "4096 1048576 16777216",
    "net.ipv4.tcp_wmem": "4096 1048576 16777216",
    "net.ipv4.tcp_timestamps": "1",
    "net.ipv4.tcp_sack": "1",
    "net.ipv4.tcp_window_scaling": "1",
    "net.ipv4.tcp_no_metrics_save": "1",
    "net.ipv4.tcp_max_syn_backlog": "8192",
    "net.ipv4.tcp_mtu_probing": "1",
    "net.ipv4.tcp_congestion_control": "bbr",
    "net.core.default_qdisc": "fq",
}

PRESET_THROUGHPUT = {
    "net.core.busy_poll": "0",
    "net.core.busy_read": "0",
    "net.core.rmem_max": "67108864",
    "net.core.wmem_max": "67108864",
    "net.core.rmem_default": "4194304",
    "net.core.wmem_default": "4194304",
    "net.core.netdev_max_backlog": "250000",
    "net.core.netdev_budget": "1200",
    "net.core.netdev_budget_usecs": "16000",
    "net.core.somaxconn": "8192",
    "net.core.optmem_max": "131072",
    "net.ipv4.tcp_fastopen": "3",
    "net.ipv4.tcp_rmem": "4096 4194304 67108864",
    "net.ipv4.tcp_wmem": "4096 4194304 67108864",
    "net.ipv4.tcp_timestamps": "1",
    "net.ipv4.tcp_sack": "1",
    "net.ipv4.tcp_window_scaling": "1",
    "net.ipv4.tcp_no_metrics_save": "1",
    "net.ipv4.tcp_max_syn_backlog": "16384",
    "net.ipv4.tcp_mtu_probing": "1",
    "net.ipv4.tcp_congestion_control": "bbr",
    "net.core.default_qdisc": "fq",
}

PRESET_BALANCED = {
    "net.core.busy_poll": "0",
    "net.core.busy_read": "0",
    "net.core.rmem_max": "26214400",
    "net.core.wmem_max": "26214400",
    "net.core.rmem_default": "1048576",
    "net.core.wmem_default": "1048576",
    "net.core.netdev_max_backlog": "5000",
    "net.core.netdev_budget": "300",
    "net.core.netdev_budget_usecs": "8000",
    "net.core.somaxconn": "4096",
    "net.core.optmem_max": "65536",
    "net.ipv4.tcp_fastopen": "3",
    "net.ipv4.tcp_rmem": "4096 524288 26214400",
    "net.ipv4.tcp_wmem": "4096 524288 26214400",
    "net.ipv4.tcp_timestamps": "1",
    "net.ipv4.tcp_sack": "1",
    "net.ipv4.tcp_window_scaling": "1",
    "net.ipv4.tcp_no_metrics_save": "0",
    "net.ipv4.tcp_max_syn_backlog": "4096",
    "net.ipv4.tcp_mtu_probing": "0",
    "net.ipv4.tcp_congestion_control": "cubic",
    "net.core.default_qdisc": "fq_codel",
}

PRESETS = {
    "low_latency": PRESET_LOW_LATENCY,
    "throughput": PRESET_THROUGHPUT,
    "balanced": PRESET_BALANCED,
}
