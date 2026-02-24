# HazNet — Advanced Linux Network Performance Tuning Tool
# Copyright (c) 2025-2026 Hazza. All rights reserved.
# Licensed under the MIT License. See LICENSE.md for details.

"""
irq_manager.py — IRQ affinity, RPS, XPS, and NAPI configuration.

Manages:
  - IRQ affinity per NIC queue (/proc/irq/*/smp_affinity)
  - RPS (Receive Packet Steering) configuration
  - XPS (Transmit Packet Steering) configuration
  - NAPI weight (via sysfs if exposed)
  - CPU isolation detection from /proc/cmdline
"""

import glob
import os
import re
import subprocess
from typing import Dict, List, Optional, Tuple


# ─── CPU topology helpers ───────────────────────────────────────────────────

def get_cpu_count() -> int:
    """Get the number of online CPUs."""
    try:
        return os.cpu_count() or 1
    except Exception:
        return 1


def get_online_cpus() -> List[int]:
    """Get list of online CPU IDs."""
    try:
        with open("/sys/devices/system/cpu/online", "r") as f:
            return _parse_cpu_list(f.read().strip())
    except OSError:
        return list(range(get_cpu_count()))


def get_isolated_cpus() -> List[int]:
    """
    Detect isolated CPUs from /proc/cmdline (isolcpus=).
    Returns list of CPU IDs that are isolated.
    """
    isolated = []
    try:
        with open("/proc/cmdline", "r") as f:
            cmdline = f.read().strip()
        match = re.search(r'isolcpus=([^\s]+)', cmdline)
        if match:
            isolated = _parse_cpu_list(match.group(1))
    except OSError:
        pass

    # Also check /sys/devices/system/cpu/isolated
    try:
        with open("/sys/devices/system/cpu/isolated", "r") as f:
            content = f.read().strip()
            if content:
                iso2 = _parse_cpu_list(content)
                # Merge
                isolated = sorted(set(isolated) | set(iso2))
    except OSError:
        pass

    return isolated


def get_non_isolated_cpus() -> List[int]:
    """Get CPUs that are not isolated."""
    online = set(get_online_cpus())
    isolated = set(get_isolated_cpus())
    return sorted(online - isolated)


def get_smt_topology() -> Dict[int, List[int]]:
    """
    Get SMT thread sibling groups.
    Returns dict mapping physical core index -> list of sibling CPU IDs.
    E.g. {0: [0, 8], 1: [1, 9], ...} for an 8-core/16-thread CPU.
    """
    groups: Dict[int, List[int]] = {}
    seen: set = set()
    group_idx = 0
    for cpu in get_online_cpus():
        if cpu in seen:
            continue
        path = f"/sys/devices/system/cpu/cpu{cpu}/topology/thread_siblings_list"
        try:
            with open(path, "r") as f:
                siblings = _parse_cpu_list(f.read().strip())
        except OSError:
            siblings = [cpu]
        groups[group_idx] = sorted(siblings)
        seen.update(siblings)
        group_idx += 1
    return groups


def get_physical_cores() -> List[int]:
    """Get the first (physical) CPU ID from each SMT sibling group."""
    topo = get_smt_topology()
    return [siblings[0] for siblings in topo.values()]


def get_core_pair(cpu: int) -> List[int]:
    """Get the SMT sibling pair for a given CPU."""
    for siblings in get_smt_topology().values():
        if cpu in siblings:
            return siblings
    return [cpu]


def _parse_cpu_list(spec: str) -> List[int]:
    """Parse CPU list spec like '0-3,5,7-9' into list of ints."""
    cpus = []
    # Remove managed_irq or other sub-params (isolcpus=managed_irq,0-3)
    parts = spec.split(",")
    for part in parts:
        part = part.strip()
        if not part:
            continue
        # Skip non-numeric flags
        if not part[0].isdigit():
            continue
        if "-" in part:
            try:
                start, end = part.split("-", 1)
                cpus.extend(range(int(start), int(end) + 1))
            except ValueError:
                pass
        else:
            try:
                cpus.append(int(part))
            except ValueError:
                pass
    return sorted(cpus)


def cpu_list_to_mask(cpus: List[int]) -> str:
    """Convert list of CPU IDs to a hex bitmask string."""
    if not cpus:
        return "0"
    mask = 0
    for cpu in cpus:
        mask |= (1 << cpu)
    # Format as hex with appropriate width (groups of 8 hex digits / 32 bits)
    num_cpus = max(cpus) + 1
    hex_width = (num_cpus + 3) // 4  # Number of hex digits needed
    # Group by 32-bit words separated by commas for >32 CPUs
    if num_cpus <= 32:
        return format(mask, f'0{hex_width}x')
    # For large masks, use comma-separated 32-bit groups
    groups = []
    while mask > 0 or not groups:
        groups.append(format(mask & 0xFFFFFFFF, '08x'))
        mask >>= 32
    groups.reverse()
    return ",".join(groups)


def mask_to_cpu_list(mask_str: str) -> List[int]:
    """Convert hex bitmask string to list of CPU IDs."""
    # Remove commas for multi-word masks
    mask_str = mask_str.replace(",", "").strip()
    try:
        mask = int(mask_str, 16)
    except ValueError:
        return []
    cpus = []
    bit = 0
    while mask > 0:
        if mask & 1:
            cpus.append(bit)
        mask >>= 1
        bit += 1
    return cpus


# ─── IRQ affinity ───────────────────────────────────────────────────────────

def get_interface_irqs(iface: str) -> Dict[int, str]:
    """
    Get IRQ numbers associated with an interface.
    Returns dict of {irq_number: irq_name}.
    """
    irqs = {}
    try:
        with open("/proc/interrupts", "r") as f:
            lines = f.readlines()
        for line in lines[1:]:  # Skip header
            parts = line.split()
            if len(parts) < 2:
                continue
            irq_str = parts[0].rstrip(":")
            # Last field is the IRQ name/description
            irq_name = parts[-1]
            if iface in irq_name or iface in line:
                try:
                    irqs[int(irq_str)] = irq_name
                except ValueError:
                    pass
    except OSError:
        pass
    return irqs


def get_irq_affinity(irq: int) -> Optional[str]:
    """Get current SMP affinity mask for an IRQ."""
    path = f"/proc/irq/{irq}/smp_affinity"
    try:
        with open(path, "r") as f:
            return f.read().strip()
    except OSError:
        return None


def set_irq_affinity(irq: int, mask: str) -> Tuple[bool, str]:
    """Set SMP affinity mask for an IRQ. Requires root."""
    path = f"/proc/irq/{irq}/smp_affinity"
    try:
        with open(path, "w") as f:
            f.write(mask)
        return True, f"IRQ {irq} affinity set to {mask}"
    except PermissionError:
        return False, f"Permission denied writing to {path}"
    except OSError as e:
        return False, f"Failed to set IRQ {irq} affinity: {e}"


def set_irq_affinity_list(irq: int, cpu_list: str) -> Tuple[bool, str]:
    """Set SMP affinity using CPU list format (e.g., '0,2-3')."""
    path = f"/proc/irq/{irq}/smp_affinity_list"
    try:
        with open(path, "w") as f:
            f.write(cpu_list)
        return True, f"IRQ {irq} affinity_list set to {cpu_list}"
    except PermissionError:
        return False, f"Permission denied writing to {path}"
    except OSError as e:
        return False, f"Failed to set IRQ {irq} affinity_list: {e}"


def get_all_irq_affinities(iface: str) -> Dict[int, Dict[str, str]]:
    """Get affinity info for all IRQs of an interface."""
    result = {}
    irqs = get_interface_irqs(iface)
    for irq, name in irqs.items():
        mask = get_irq_affinity(irq)
        result[irq] = {
            "name": name,
            "mask": mask or "unknown",
            "cpus": ",".join(str(c) for c in mask_to_cpu_list(mask)) if mask else "unknown",
        }
    return result


def distribute_irqs_across_cpus(iface: str, cpus: Optional[List[int]] = None) -> List[str]:
    """
    Distribute interface IRQs across specified CPUs (round-robin).
    If cpus is None, uses all non-isolated CPUs.
    Returns list of error messages.
    """
    if cpus is None:
        cpus = get_non_isolated_cpus()
    if not cpus:
        return ["No CPUs available for IRQ distribution"]

    irqs = get_interface_irqs(iface)
    if not irqs:
        return [f"No IRQs found for interface {iface}"]

    errors = []
    for i, (irq, name) in enumerate(sorted(irqs.items())):
        cpu = cpus[i % len(cpus)]
        mask = cpu_list_to_mask([cpu])
        ok, msg = set_irq_affinity(irq, mask)
        if not ok:
            errors.append(msg)
    return errors


# ─── RPS (Receive Packet Steering) ──────────────────────────────────────────

def get_rps_cpus(iface: str) -> Dict[str, str]:
    """
    Get RPS CPU mask for all RX queues of an interface.
    Returns {queue_name: mask_hex}.
    """
    results = {}
    pattern = f"/sys/class/net/{iface}/queues/rx-*/rps_cpus"
    for path in sorted(glob.glob(pattern)):
        queue = path.split("/")[-2]  # e.g., 'rx-0'
        try:
            with open(path, "r") as f:
                results[queue] = f.read().strip()
        except OSError:
            results[queue] = "error"
    return results


def set_rps_cpus(iface: str, queue: str, mask: str) -> Tuple[bool, str]:
    """Set RPS CPU mask for a specific queue."""
    path = f"/sys/class/net/{iface}/queues/{queue}/rps_cpus"
    try:
        with open(path, "w") as f:
            f.write(mask)
        return True, f"RPS {queue} set to {mask}"
    except PermissionError:
        return False, f"Permission denied writing to {path}"
    except OSError as e:
        return False, f"Failed to set RPS for {queue}: {e}"


def set_rps_all_queues(iface: str, mask: str) -> List[str]:
    """Set RPS CPU mask for all RX queues. Returns error messages."""
    errors = []
    pattern = f"/sys/class/net/{iface}/queues/rx-*/rps_cpus"
    paths = sorted(glob.glob(pattern))
    if not paths:
        return [f"No RX queues found for {iface}"]
    for path in paths:
        queue = path.split("/")[-2]
        ok, msg = set_rps_cpus(iface, queue, mask)
        if not ok:
            errors.append(msg)
    return errors


def get_rps_flow_cnt(iface: str) -> Dict[str, str]:
    """Get RPS flow table count for RX queues."""
    results = {}
    pattern = f"/sys/class/net/{iface}/queues/rx-*/rps_flow_cnt"
    for path in sorted(glob.glob(pattern)):
        queue = path.split("/")[-2]
        try:
            with open(path, "r") as f:
                results[queue] = f.read().strip()
        except OSError:
            results[queue] = "error"
    return results


def set_rps_flow_cnt(iface: str, queue: str, count: int) -> Tuple[bool, str]:
    """Set RPS flow table count for a specific queue."""
    path = f"/sys/class/net/{iface}/queues/{queue}/rps_flow_cnt"
    try:
        with open(path, "w") as f:
            f.write(str(count))
        return True, f"RPS flow_cnt {queue} set to {count}"
    except (PermissionError, OSError) as e:
        return False, str(e)


# ─── XPS (Transmit Packet Steering) ─────────────────────────────────────────

def get_xps_cpus(iface: str) -> Dict[str, str]:
    """
    Get XPS CPU mask for all TX queues of an interface.
    Returns {queue_name: mask_hex}.
    """
    results = {}
    pattern = f"/sys/class/net/{iface}/queues/tx-*/xps_cpus"
    for path in sorted(glob.glob(pattern)):
        queue = path.split("/")[-2]
        try:
            with open(path, "r") as f:
                results[queue] = f.read().strip()
        except OSError:
            results[queue] = "error"
    return results


def set_xps_cpus(iface: str, queue: str, mask: str) -> Tuple[bool, str]:
    """Set XPS CPU mask for a specific TX queue."""
    path = f"/sys/class/net/{iface}/queues/{queue}/xps_cpus"
    try:
        with open(path, "w") as f:
            f.write(mask)
        return True, f"XPS {queue} set to {mask}"
    except PermissionError:
        return False, f"Permission denied writing to {path}"
    except OSError as e:
        return False, f"Failed to set XPS for {queue}: {e}"


def set_xps_all_queues(iface: str, cpus: Optional[List[int]] = None) -> List[str]:
    """
    Configure XPS: distribute TX queues across CPUs.
    Returns error messages.
    """
    if cpus is None:
        cpus = get_non_isolated_cpus()
    if not cpus:
        return ["No CPUs available for XPS"]

    errors = []
    pattern = f"/sys/class/net/{iface}/queues/tx-*/xps_cpus"
    paths = sorted(glob.glob(pattern))
    if not paths:
        return [f"No TX queues found for {iface}"]

    for i, path in enumerate(paths):
        queue = path.split("/")[-2]
        cpu = cpus[i % len(cpus)]
        mask = cpu_list_to_mask([cpu])
        ok, msg = set_xps_cpus(iface, queue, mask)
        if not ok:
            errors.append(msg)
    return errors


# ─── Perfect Locality ────────────────────────────────────────────────────────

def get_irq_queue_cpu_map(iface: str) -> Dict[int, int]:
    """
    Discover which CPU each NIC queue's IRQ is pinned to.
    Returns {queue_index: cpu_id} by parsing IRQ names and their smp_affinity.
    
    This is the foundation for "perfect locality" — matching TX queue XPS
    masks to the same CPU that handles each RX queue's IRQ, so that both
    incoming and outgoing traffic for a connection stay on the same CPU.
    This maximises CPU cache warmth and eliminates cross-CPU contention.
    """
    irqs = get_interface_irqs(iface)
    if not irqs:
        return {}

    queue_cpu = {}
    # NIC IRQ names typically end with -TxRx-N, -rx-N, -tx-N, or just -N
    import re
    for irq_num, irq_name in sorted(irqs.items()):
        # Try to extract queue index from name
        m = re.search(r'[-:](?:TxRx-|rx-|tx-|q)?(\d+)$', irq_name)
        if m:
            queue_idx = int(m.group(1))
        else:
            # Fallback: use enumeration order
            continue

        # Get the CPU this IRQ is pinned to
        aff = get_irq_affinity(irq_num)
        if aff:
            cpus = mask_to_cpu_list(aff)
            if len(cpus) == 1:
                queue_cpu[queue_idx] = cpus[0]
            elif cpus:
                # If pinned to multiple, take the first (physical core)
                phys = get_physical_cores()
                phys_in_aff = [c for c in cpus if c in phys]
                queue_cpu[queue_idx] = phys_in_aff[0] if phys_in_aff else cpus[0]

    # If name parsing found nothing, fall back to sorted order
    if not queue_cpu:
        for i, (irq_num, _) in enumerate(sorted(irqs.items())):
            aff = get_irq_affinity(irq_num)
            if aff:
                cpus = mask_to_cpu_list(aff)
                if cpus:
                    queue_cpu[i] = cpus[0]

    return queue_cpu


def set_xps_perfect_locality(iface: str) -> List[str]:
    """
    Set XPS so each TX queue is pinned to the SAME CPU that handles
    the corresponding RX queue's IRQ.  This achieves "perfect locality" —
    all packet processing (RX IRQ → softirq → app → TX) stays on one CPU,
    keeping caches hot and eliminating lock contention.
    
    Requires IRQ affinity to already be set 1:1 (queue N → CPU N).
    Returns list of error messages.
    """
    queue_cpu = get_irq_queue_cpu_map(iface)
    if not queue_cpu:
        return ["Could not determine IRQ→CPU mapping. Set IRQ affinity first."]

    errors = []
    pattern = f"/sys/class/net/{iface}/queues/tx-*/xps_cpus"
    paths = sorted(glob.glob(pattern))
    if not paths:
        return [f"No TX queues found for {iface}"]

    for path in paths:
        queue_name = path.split("/")[-2]  # e.g. "tx-3"
        try:
            idx = int(queue_name.split("-")[1])
        except (IndexError, ValueError):
            continue

        if idx in queue_cpu:
            cpu = queue_cpu[idx]
            mask = cpu_list_to_mask([cpu])
            ok, msg = set_xps_cpus(iface, queue_name, mask)
            if not ok:
                errors.append(msg)
        else:
            # Fallback: use queue index as CPU if within range
            num_cpus = get_cpu_count()
            if idx < num_cpus:
                mask = cpu_list_to_mask([idx])
                ok, msg = set_xps_cpus(iface, queue_name, mask)
                if not ok:
                    errors.append(msg)

    return errors


# ─── NAPI weight ─────────────────────────────────────────────────────────────

def get_napi_weight(iface: str) -> Optional[int]:
    """Get NAPI weight if exposed via sysfs (may not be available)."""
    path = f"/sys/class/net/{iface}/weight"
    try:
        with open(path, "r") as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return None


def set_napi_weight(iface: str, weight: int) -> Tuple[bool, str]:
    """Set NAPI weight via sysfs."""
    path = f"/sys/class/net/{iface}/weight"
    if not os.path.exists(path):
        return False, "NAPI weight not exposed via sysfs for this interface"
    try:
        with open(path, "w") as f:
            f.write(str(weight))
        return True, f"NAPI weight set to {weight}"
    except (PermissionError, OSError) as e:
        return False, str(e)


# ─── Snapshot for profiles ───────────────────────────────────────────────────

def snapshot_irq_config(iface: str) -> Dict[str, Any]:
    """Capture IRQ, RPS, XPS configuration for profile saving."""
    snap = {
        "interface": iface,
        "irq_affinities": {},
        "rps": get_rps_cpus(iface),
        "xps": get_xps_cpus(iface),
    }
    irqs = get_interface_irqs(iface)
    for irq, name in irqs.items():
        mask = get_irq_affinity(irq)
        if mask:
            snap["irq_affinities"][str(irq)] = {
                "name": name,
                "mask": mask,
            }
    napi = get_napi_weight(iface)
    if napi is not None:
        snap["napi_weight"] = napi
    rps_fc = get_rps_flow_cnt(iface)
    if rps_fc:
        snap["rps_flow_cnt"] = rps_fc
    return snap


def apply_irq_config(iface: str, config: Dict[str, Any]) -> List[str]:
    """Apply IRQ/RPS/XPS configuration from snapshot. Returns error messages."""
    errors = []

    # Apply IRQ affinities
    irq_aff = config.get("irq_affinities", {})
    current_irqs = get_interface_irqs(iface)
    for irq_str, info in irq_aff.items():
        try:
            irq = int(irq_str)
        except ValueError:
            continue
        # Only apply if IRQ still exists
        if irq in current_irqs or os.path.exists(f"/proc/irq/{irq}"):
            mask = info.get("mask", "")
            if mask:
                ok, msg = set_irq_affinity(irq, mask)
                if not ok:
                    errors.append(msg)

    # Apply RPS
    rps = config.get("rps", {})
    for queue, mask in rps.items():
        if mask != "error":
            ok, msg = set_rps_cpus(iface, queue, mask)
            if not ok:
                errors.append(msg)

    # Apply XPS
    xps = config.get("xps", {})
    for queue, mask in xps.items():
        if mask != "error":
            ok, msg = set_xps_cpus(iface, queue, mask)
            if not ok:
                errors.append(msg)

    # Apply NAPI weight
    napi = config.get("napi_weight")
    if napi is not None:
        ok, msg = set_napi_weight(iface, napi)
        if not ok:
            errors.append(msg)

    # Apply RPS flow count
    rps_fc = config.get("rps_flow_cnt", {})
    for queue, cnt in rps_fc.items():
        try:
            ok, msg = set_rps_flow_cnt(iface, queue, int(cnt))
            if not ok:
                errors.append(msg)
        except (ValueError, TypeError):
            pass

    return errors
