# HazNet — Advanced Linux Network Performance Tuning Tool
# Copyright (c) 2025-2026 Hazza. All rights reserved.
# Licensed under the MIT License. See LICENSE.md for details.

"""
ethtool_wrapper.py — Wrapper around ethtool for NIC hardware tuning.

Provides functions to read and modify:
  - Interrupt coalescing (adaptive, rx-usecs, tx-usecs)
  - Ring buffer sizes
  - Channel/queue counts
  - Offload features (GRO, TSO, GSO, LRO, checksum)
  - Flow control (pause frames)
"""

import re
import subprocess
from typing import Any, Dict, List, Optional, Tuple


def _check_ethtool() -> bool:
    """Check if ethtool is available."""
    try:
        subprocess.run(["ethtool", "--version"], capture_output=True, timeout=5)
        return True
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def _run_ethtool(args: List[str], timeout: int = 10) -> Tuple[int, str, str]:
    """Run ethtool with given args. Returns (returncode, stdout, stderr)."""
    try:
        result = subprocess.run(
            ["ethtool"] + args,
            capture_output=True, text=True, timeout=timeout
        )
        return result.returncode, result.stdout, result.stderr
    except FileNotFoundError:
        return -1, "", "ethtool not found"
    except subprocess.TimeoutExpired:
        return -2, "", "ethtool timed out"


# ─── Coalescing (ethtool -c / -C) ────────────────────────────────────────────

def get_coalescing(iface: str) -> Dict[str, Any]:
    """
    Get interrupt coalescing parameters via 'ethtool -c'.
    Returns dict of parameter -> value.
    """
    params = {}
    rc, out, err = _run_ethtool(["-c", iface])
    if rc != 0:
        params["_error"] = err.strip() or "Not supported"
        params["_supported"] = False
        return params
    params["_supported"] = True
    for line in out.strip().splitlines():
        if ":" not in line:
            continue
        # ethtool prints "Adaptive RX: on  TX: on" on a single line.
        # Split that into two separate entries.
        adaptive_match = re.match(
            r"^\s*Adaptive RX:\s*(\S+)\s+TX:\s*(\S+)", line
        )
        if adaptive_match:
            params["Adaptive RX"] = adaptive_match.group(1)
            params["Adaptive TX"] = adaptive_match.group(2)
            continue

        key, _, val = line.partition(":")
        key = key.strip()
        val = val.strip()
        # Parse numeric values
        try:
            if val.isdigit():
                params[key] = int(val)
            elif val in ("on", "off", "n/a"):
                params[key] = val
            else:
                params[key] = val
        except ValueError:
            params[key] = val
    return params


def set_coalescing(iface: str, **kwargs) -> Tuple[bool, str]:
    """
    Set coalescing parameters via 'ethtool -C'.
    kwargs: adaptive-rx, adaptive-tx, rx-usecs, tx-usecs, etc.
    Boolean values should be 'on' or 'off' for adaptive-rx/adaptive-tx.
    """
    args = ["-C", iface]
    for key, val in kwargs.items():
        args.extend([key, str(val)])
    rc, out, err = _run_ethtool(args)
    if rc != 0:
        return False, err.strip() or "Failed to set coalescing"
    return True, "Coalescing updated"


# ─── Ring buffer (ethtool -g / -G) ───────────────────────────────────────────

def get_ring_buffer(iface: str) -> Dict[str, Any]:
    """
    Get ring buffer sizes via 'ethtool -g'.
    Returns dict with 'max' and 'current' sub-dicts.
    """
    result = {"_supported": False}
    rc, out, err = _run_ethtool(["-g", iface])
    if rc != 0:
        result["_error"] = err.strip() or "Not supported"
        return result
    result["_supported"] = True
    result["max"] = {}
    result["current"] = {}
    section = None
    for line in out.strip().splitlines():
        line_lower = line.lower().strip()
        if "pre-set maximums" in line_lower or "preset maximums" in line_lower:
            section = "max"
            continue
        elif "current hardware settings" in line_lower:
            section = "current"
            continue
        if section and ":" in line:
            key, _, val = line.partition(":")
            key = key.strip()
            val = val.strip()
            try:
                result[section][key] = int(val)
            except ValueError:
                result[section][key] = val
    return result


def set_ring_buffer(iface: str, **kwargs) -> Tuple[bool, str]:
    """
    Set ring buffer sizes via 'ethtool -G'.
    kwargs: rx, tx, rx-mini, rx-jumbo
    """
    args = ["-G", iface]
    for key, val in kwargs.items():
        args.extend([key, str(val)])
    rc, out, err = _run_ethtool(args)
    if rc != 0:
        return False, err.strip() or "Failed to set ring buffer"
    return True, "Ring buffer updated"


# ─── Channels / Queues (ethtool -l / -L) ─────────────────────────────────────

def get_channels(iface: str) -> Dict[str, Any]:
    """
    Get channel (queue) counts via 'ethtool -l'.
    Returns dict with 'max' and 'current' sub-dicts.
    """
    result = {"_supported": False}
    rc, out, err = _run_ethtool(["-l", iface])
    if rc != 0:
        result["_error"] = err.strip() or "Not supported"
        return result
    result["_supported"] = True
    result["max"] = {}
    result["current"] = {}
    section = None
    for line in out.strip().splitlines():
        line_lower = line.lower().strip()
        if "pre-set maximums" in line_lower or "preset maximums" in line_lower:
            section = "max"
            continue
        elif "current hardware settings" in line_lower:
            section = "current"
            continue
        if section and ":" in line:
            key, _, val = line.partition(":")
            key = key.strip()
            val = val.strip()
            try:
                result[section][key] = int(val)
            except ValueError:
                result[section][key] = val
    return result


def set_channels(iface: str, **kwargs) -> Tuple[bool, str]:
    """
    Set channel counts via 'ethtool -L'.
    kwargs: rx, tx, combined, other
    """
    args = ["-L", iface]
    for key, val in kwargs.items():
        args.extend([key, str(val)])
    rc, out, err = _run_ethtool(args)
    if rc != 0:
        return False, err.strip() or "Failed to set channels"
    return True, "Channels updated"


# ─── Offload features (ethtool -k / -K) ──────────────────────────────────────

def get_offloads(iface: str) -> Dict[str, str]:
    """
    Get offload feature states via 'ethtool -k'.
    Returns dict of feature -> 'on'/'off'/'on [fixed]'/'off [fixed]' etc.
    """
    features = {}
    rc, out, err = _run_ethtool(["-k", iface])
    if rc != 0:
        features["_error"] = err.strip() or "Not supported"
        features["_supported"] = False
        return features
    features["_supported"] = True
    for line in out.strip().splitlines():
        if ":" in line and "Features for" not in line:
            key, _, val = line.partition(":")
            features[key.strip()] = val.strip()
    return features


def set_offload(iface: str, feature: str, state: str) -> Tuple[bool, str]:
    """
    Set an offload feature via 'ethtool -K'.
    feature: e.g. 'gro', 'tso', 'gso', 'lro', 'rx-checksumming', 'tx-checksumming'
    state: 'on' or 'off'
    """
    rc, out, err = _run_ethtool(["-K", iface, feature, state])
    if rc != 0:
        return False, err.strip() or f"Failed to set {feature}"
    return True, f"{feature} set to {state}"


def set_multiple_offloads(iface: str, settings: Dict[str, str]) -> List[Tuple[str, bool, str]]:
    """Set multiple offload features. Returns list of (feature, success, message)."""
    results = []
    for feature, state in settings.items():
        ok, msg = set_offload(iface, feature, state)
        results.append((feature, ok, msg))
    return results


# Feature name mappings for user-friendly display
OFFLOAD_FEATURES = {
    "gro": "generic-receive-offload",
    "tso": "tcp-segmentation-offload",
    "gso": "generic-segmentation-offload",
    "lro": "large-receive-offload",
    "rx-checksum": "rx-checksumming",
    "tx-checksum": "tx-checksumming",
    "scatter-gather": "scatter-gather",
    "tx-scatter-gather": "tx-scatter-gather",
}


def get_feature_state(offloads: Dict[str, str], name: str) -> Optional[str]:
    """Get the state of a specific offload feature, trying multiple name variants."""
    # Direct lookup
    if name in offloads:
        return offloads[name]
    # Try mapped name
    mapped = OFFLOAD_FEATURES.get(name)
    if mapped and mapped in offloads:
        return offloads[mapped]
    # Try partial match
    for key, val in offloads.items():
        if name.lower() in key.lower():
            return val
    return None


def is_feature_fixed(state_str: str) -> bool:
    """Check if a feature is fixed (cannot be changed)."""
    return "[fixed]" in state_str if state_str else False


def is_feature_on(state_str: str) -> bool:
    """Check if a feature is currently on."""
    return state_str.startswith("on") if state_str else False


# ─── Flow control / Pause (ethtool -a / -A) ──────────────────────────────────

def get_pause(iface: str) -> Dict[str, Any]:
    """Get pause/flow control parameters via 'ethtool -a'."""
    params = {"_supported": False}
    rc, out, err = _run_ethtool(["-a", iface])
    if rc != 0:
        params["_error"] = err.strip() or "Not supported"
        return params
    params["_supported"] = True
    for line in out.strip().splitlines():
        if ":" in line and "Pause parameters" not in line:
            key, _, val = line.partition(":")
            params[key.strip()] = val.strip()
    return params


def set_pause(iface: str, **kwargs) -> Tuple[bool, str]:
    """
    Set pause/flow control via 'ethtool -A'.
    kwargs: autoneg, rx, tx — values 'on' or 'off'
    """
    args = ["-A", iface]
    for key, val in kwargs.items():
        args.extend([key, str(val)])
    rc, out, err = _run_ethtool(args)
    if rc != 0:
        return False, err.strip() or "Failed to set pause parameters"
    return True, "Pause parameters updated"


# ─── General info (ethtool) ──────────────────────────────────────────────────

def get_driver_info(iface: str) -> Dict[str, str]:
    """Get driver info via 'ethtool -i'."""
    info = {}
    rc, out, err = _run_ethtool(["-i", iface])
    if rc != 0:
        info["_error"] = err.strip() or "Not supported"
        return info
    for line in out.strip().splitlines():
        if ":" in line:
            key, _, val = line.partition(":")
            info[key.strip()] = val.strip()
    return info


def get_link_settings(iface: str) -> Dict[str, str]:
    """Get general link settings via 'ethtool'."""
    settings = {}
    rc, out, err = _run_ethtool([iface])
    if rc != 0:
        settings["_error"] = err.strip()
        return settings
    for line in out.strip().splitlines():
        if ":" in line:
            key, _, val = line.partition(":")
            settings[key.strip()] = val.strip()
    return settings


def ethtool_available() -> bool:
    """Check if ethtool is installed and accessible."""
    return _check_ethtool()


# ─── Snapshot for profiles ───────────────────────────────────────────────────

def snapshot_nic_config(iface: str) -> Dict[str, Any]:
    """
    Capture a full snapshot of NIC configuration for profile saving.
    Includes coalescing, ring buffers, channels, offloads, and pause.
    """
    snap = {
        "interface": iface,
        "coalescing": get_coalescing(iface),
        "ring_buffer": get_ring_buffer(iface),
        "channels": get_channels(iface),
        "offloads": {},
        "pause": get_pause(iface),
    }
    # Only store key offload features
    all_offloads = get_offloads(iface)
    key_features = [
        "generic-receive-offload",
        "tcp-segmentation-offload",
        "generic-segmentation-offload",
        "large-receive-offload",
        "rx-checksumming",
        "tx-checksumming",
        "scatter-gather",
        "tx-scatter-gather",
    ]
    for feat in key_features:
        if feat in all_offloads:
            snap["offloads"][feat] = all_offloads[feat]
    return snap


def apply_nic_config(iface: str, config: Dict[str, Any]) -> List[str]:
    """
    Apply a NIC configuration snapshot. Returns list of error messages.
    """
    errors = []

    # Apply coalescing
    coal = config.get("coalescing", {})
    if coal.get("_supported", True):
        coal_params = {}
        # Map display names from ethtool -c to ethtool -C parameter names
        DISPLAY_TO_PARAM = {
            "Adaptive RX": "adaptive-rx",
            "Adaptive TX": "adaptive-tx",
        }
        for key in ["adaptive-rx", "adaptive-tx", "Adaptive RX", "Adaptive TX",
                     "rx-usecs", "tx-usecs",
                     "rx-frames", "tx-frames", "rx-usecs-irq", "tx-usecs-irq",
                     "rx-frames-irq", "tx-frames-irq"]:
            if key in coal:
                val = coal[key]
                # Skip n/a or garbage combined values from old broken parser
                if not isinstance(val, int) and ("n/a" in str(val)):
                    continue
                # Only accept valid adaptive values
                if key in DISPLAY_TO_PARAM or key in ("adaptive-rx", "adaptive-tx"):
                    if str(val).lower() not in ("on", "off"):
                        continue
                # Normalise display names to ethtool -C parameter names
                param_name = DISPLAY_TO_PARAM.get(key, key)
                coal_params[param_name] = val
        if coal_params:
            ok, msg = set_coalescing(iface, **coal_params)
            if not ok:
                errors.append(f"Coalescing: {msg}")

    # Apply ring buffer
    ring = config.get("ring_buffer", {})
    if ring.get("_supported", True):
        current = ring.get("current", {})
        ring_params = {}
        for key in ["RX", "TX", "RX Mini", "RX Jumbo"]:
            if key in current:
                val = current[key]
                if val == "n/a" or val == "N/A" or not isinstance(val, int):
                    continue
                ring_params[key.lower().replace(" ", "-")] = val
        if ring_params:
            ok, msg = set_ring_buffer(iface, **ring_params)
            if not ok:
                errors.append(f"Ring buffer: {msg}")

    # Apply channels
    chan = config.get("channels", {})
    if chan.get("_supported", True):
        current = chan.get("current", {})
        chan_params = {}
        for key in ["RX", "TX", "Combined", "Other"]:
            if key in current:
                val = current[key]
                if isinstance(val, int) and val > 0:
                    chan_params[key.lower()] = val
        if chan_params:
            ok, msg = set_channels(iface, **chan_params)
            if not ok:
                errors.append(f"Channels: {msg}")

    # Apply offloads
    offloads = config.get("offloads", {})
    for feat, state_str in offloads.items():
        if feat.startswith("_"):
            continue
        if is_feature_fixed(state_str):
            continue
        state = "on" if is_feature_on(state_str) else "off"
        ok, msg = set_offload(iface, feat, state)
        if not ok:
            errors.append(f"Offload {feat}: {msg}")

    # Apply pause
    pause = config.get("pause", {})
    if pause.get("_supported", True):
        pause_params = {}
        for key in ["Autonegotiate", "RX", "TX"]:
            if key in pause:
                pause_params[key.lower() if key != "Autonegotiate" else "autoneg"] = pause[key]
        if pause_params:
            ok, msg = set_pause(iface, **pause_params)
            if not ok:
                errors.append(f"Pause: {msg}")

    return errors


# ─── RSS (Receive Side Scaling) ─────────────────────────────────────────────

def get_rss_indirection(iface: str) -> Dict[str, Any]:
    """
    Get RSS indirection table, hash key, hash function.
    Returns dict with 'table', 'num_queues', 'hash_key', 'hash_funcs', 'supported'.
    """
    rc, out, err = _run_ethtool(["-x", iface])
    if rc != 0:
        return {"supported": False, "error": err.strip() or "RSS not supported"}

    result = {"supported": True, "table": [], "num_queues": 0,
              "hash_key": "", "hash_funcs": {}, "input_transform": {}}

    # Parse "with N RX ring(s)"
    m = re.search(r"with (\d+) RX ring", out)
    if m:
        result["num_queues"] = int(m.group(1))

    # Parse indirection table entries
    table = []
    for line in out.splitlines():
        # Lines like "    0:      0     1     2     3     4     5     6     7"
        m = re.match(r"\s*\d+:\s+([\d\s]+)", line)
        if m:
            table.extend(int(x) for x in m.group(1).split())
    result["table"] = table

    # Parse hash key
    key_lines = []
    in_key = False
    for line in out.splitlines():
        if "RSS hash key:" in line:
            in_key = True
            continue
        if in_key:
            stripped = line.strip()
            if stripped and re.match(r"^[0-9a-fA-F:]+$", stripped):
                key_lines.append(stripped)
            else:
                in_key = False
    result["hash_key"] = "".join(key_lines)

    # Parse hash function
    for line in out.splitlines():
        for func in ["toeplitz", "xor", "crc32"]:
            m = re.match(rf"\s+{func}:\s+(on|off)", line)
            if m:
                result["hash_funcs"][func] = m.group(1) == "on"

    # Parse input transformation
    for line in out.splitlines():
        for xform in ["symmetric-xor", "symmetric-or-xor"]:
            m = re.match(rf"\s+{xform}:\s+(on|off)", line)
            if m:
                result["input_transform"][xform] = m.group(1) == "on"

    return result


def set_rss_hash_function(iface: str, func: str) -> Tuple[bool, str]:
    """Set RSS hash function: 'toeplitz', 'xor', or 'crc32'."""
    rc, out, err = _run_ethtool(["-X", iface, "hfunc", func])
    if rc != 0:
        return False, err.strip() or f"Failed to set hash function to {func}"
    return True, f"Hash function set to {func}"


def set_rss_hash_key(iface: str, key: str) -> Tuple[bool, str]:
    """Set RSS hash key (hex string with colons)."""
    rc, out, err = _run_ethtool(["-X", iface, "hkey", key])
    if rc != 0:
        return False, err.strip() or "Failed to set hash key"
    return True, "Hash key updated"


def set_rss_indirection_equal(iface: str, num_queues: int) -> Tuple[bool, str]:
    """Set RSS indirection table to equal distribution across N queues."""
    rc, out, err = _run_ethtool(["-X", iface, "equal", str(num_queues)])
    if rc != 0:
        return False, err.strip() or f"Failed to set equal distribution for {num_queues} queues"
    return True, f"RSS indirection set to equal across {num_queues} queues"


def set_rss_indirection_weight(iface: str, weights: List[int]) -> Tuple[bool, str]:
    """Set RSS indirection table by queue weights."""
    args = ["-X", iface, "weight"] + [str(w) for w in weights]
    rc, out, err = _run_ethtool(args)
    if rc != 0:
        return False, err.strip() or "Failed to set RSS weights"
    return True, f"RSS weights set to {weights}"


def get_ntuple_rules(iface: str) -> Dict[str, Any]:
    """Get current ntuple flow steering rules."""
    rc, out, err = _run_ethtool(["-u", iface])
    if rc != 0:
        return {"supported": False, "error": err.strip()}

    result = {"supported": True, "num_queues": 0, "total_rules": 0, "rules": []}

    m = re.search(r"(\d+) RX rings available", out)
    if m:
        result["num_queues"] = int(m.group(1))

    m = re.search(r"Total (\d+) rules", out)
    if m:
        result["total_rules"] = int(m.group(1))

    # Parse individual rules (basic parsing)
    current_rule = {}
    for line in out.splitlines():
        m = re.match(r"Filter:\s+(\d+)", line)
        if m:
            if current_rule:
                result["rules"].append(current_rule)
            current_rule = {"id": int(m.group(1))}
            continue
        if current_rule:
            # Key-value lines like "  Src IP addr: 192.168.1.1"
            m2 = re.match(r"\s+(.+?):\s+(.+)", line)
            if m2:
                current_rule[m2.group(1).strip()] = m2.group(2).strip()
    if current_rule:
        result["rules"].append(current_rule)

    return result


def get_rss_hash_fields(iface: str, flow_type: str) -> Dict[str, Any]:
    """Get hash fields for a specific flow type (tcp4, udp4, etc.)."""
    rc, out, err = _run_ethtool(["-n", iface, "rx-flow-hash", flow_type])
    if rc != 0:
        return {"supported": False, "error": err.strip()}

    fields = {"supported": True, "src_ip": False, "dst_ip": False,
              "src_port": False, "dst_port": False}

    for line in out.splitlines():
        if "SA" in line or "Source" in line.split(":")[0] if ":" in line else "":
            fields["src_ip"] = True
        if "DA" in line or "Destination" in line.split(":")[0] if ":" in line else "":
            fields["dst_ip"] = True
        if "SP" in line:
            fields["src_port"] = True
        if "DP" in line:
            fields["dst_port"] = True

    return fields
