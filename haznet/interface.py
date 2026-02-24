# HazNet — Advanced Linux Network Performance Tuning Tool
# Copyright (c) 2025-2026 Hazza. All rights reserved.
# Licensed under the MIT License. See LICENSE.md for details.

"""
interface.py — Network interface detection and information gathering.

Detects all active non-loopback interfaces and retrieves driver/firmware
information via ethtool.
"""

import os
import re
import subprocess
from typing import Dict, List, Optional


def get_all_interfaces() -> List[str]:
    """Return list of all network interface names from /sys/class/net."""
    net_dir = "/sys/class/net"
    if not os.path.isdir(net_dir):
        return []
    return sorted(os.listdir(net_dir))


def is_loopback(iface: str) -> bool:
    """Check if an interface is a loopback device."""
    flags_path = f"/sys/class/net/{iface}/flags"
    try:
        with open(flags_path, "r") as f:
            flags = int(f.read().strip(), 16)
        # IFF_LOOPBACK = 0x8
        return bool(flags & 0x8)
    except (OSError, ValueError):
        return False


def is_up(iface: str) -> bool:
    """Check if an interface is UP (operstate or flags)."""
    operstate_path = f"/sys/class/net/{iface}/operstate"
    try:
        with open(operstate_path, "r") as f:
            state = f.read().strip().lower()
        return state in ("up", "unknown")
    except OSError:
        return False


def get_active_interfaces() -> List[str]:
    """Return list of active non-loopback interfaces."""
    result = []
    for iface in get_all_interfaces():
        if not is_loopback(iface) and is_up(iface):
            result.append(iface)
    return result


def get_all_non_loopback_interfaces() -> List[str]:
    """Return all non-loopback interfaces regardless of state."""
    return [iface for iface in get_all_interfaces() if not is_loopback(iface)]


def get_interface_info(iface: str) -> Dict[str, str]:
    """
    Get driver name and firmware version via ethtool -i.
    Returns dict with keys: driver, version, firmware-version, bus-info, etc.
    """
    info = {}
    try:
        result = subprocess.run(
            ["ethtool", "-i", iface],
            capture_output=True, text=True, timeout=10
        )
        if result.returncode == 0:
            for line in result.stdout.strip().splitlines():
                if ":" in line:
                    key, _, val = line.partition(":")
                    info[key.strip()] = val.strip()
    except FileNotFoundError:
        info["error"] = "ethtool not installed"
    except subprocess.TimeoutExpired:
        info["error"] = "ethtool timed out"
    except Exception as e:
        info["error"] = str(e)
    return info


def get_interface_stats(iface: str) -> Dict[str, str]:
    """Read basic stats from /sys/class/net/<iface>/statistics/."""
    stats = {}
    stats_dir = f"/sys/class/net/{iface}/statistics"
    if os.path.isdir(stats_dir):
        for stat_file in sorted(os.listdir(stats_dir)):
            fpath = os.path.join(stats_dir, stat_file)
            try:
                with open(fpath, "r") as f:
                    stats[stat_file] = f.read().strip()
            except OSError:
                pass
    return stats


def get_ip_addresses(iface: str) -> List[str]:
    """Get IP addresses assigned to an interface."""
    addrs = []
    try:
        result = subprocess.run(
            ["ip", "-o", "addr", "show", iface],
            capture_output=True, text=True, timeout=10
        )
        if result.returncode == 0:
            for line in result.stdout.strip().splitlines():
                match = re.search(r'inet6?\s+(\S+)', line)
                if match:
                    addrs.append(match.group(1))
    except Exception:
        pass
    return addrs


def get_mac_address(iface: str) -> Optional[str]:
    """Read MAC address from sysfs."""
    addr_path = f"/sys/class/net/{iface}/address"
    try:
        with open(addr_path, "r") as f:
            return f.read().strip()
    except OSError:
        return None


def get_link_speed(iface: str) -> Optional[str]:
    """Read link speed from sysfs or ethtool."""
    speed_path = f"/sys/class/net/{iface}/speed"
    try:
        with open(speed_path, "r") as f:
            speed = f.read().strip()
        if speed and int(speed) > 0:
            return f"{speed} Mb/s"
    except (OSError, ValueError):
        pass
    # Fallback to ethtool
    try:
        result = subprocess.run(
            ["ethtool", iface],
            capture_output=True, text=True, timeout=10
        )
        if result.returncode == 0:
            match = re.search(r'Speed:\s*(\S+)', result.stdout)
            if match:
                return match.group(1)
    except Exception:
        pass
    return None


def get_mtu(iface: str) -> Optional[int]:
    """Read MTU from sysfs."""
    mtu_path = f"/sys/class/net/{iface}/mtu"
    try:
        with open(mtu_path, "r") as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return None


def get_interface_summary(iface: str) -> Dict[str, str]:
    """Get a comprehensive summary of interface information."""
    summary = {"name": iface}
    mac = get_mac_address(iface)
    if mac:
        summary["mac"] = mac
    speed = get_link_speed(iface)
    if speed:
        summary["speed"] = speed
    mtu = get_mtu(iface)
    if mtu is not None:
        summary["mtu"] = str(mtu)
    ips = get_ip_addresses(iface)
    if ips:
        summary["addresses"] = ", ".join(ips)
    info = get_interface_info(iface)
    if "driver" in info:
        summary["driver"] = info["driver"]
    if "firmware-version" in info:
        summary["firmware"] = info["firmware-version"]
    if "bus-info" in info:
        summary["bus-info"] = info["bus-info"]
    return summary
