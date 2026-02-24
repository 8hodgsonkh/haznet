# HazNet — Advanced Linux Network Performance Tuning Tool
# Copyright (c) 2025-2026 Hazza. All rights reserved.
# Licensed under the MIT License. See LICENSE.md for details.

"""
profile_manager.py — Profile save/load/export/import and history logging.

Profiles store a complete snapshot of:
  - NIC configuration (ethtool settings)
  - Sysctl parameters
  - IRQ/RPS/XPS configuration

Profiles are stored as JSON under ~/.haznet/profiles/
History is logged to ~/.haznet/history.log
"""

import json
import os
import shutil
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from . import ethtool_wrapper, irq_manager, sysctl_manager


# ─── Paths ──────────────────────────────────────────────────────────────────

def get_base_dir() -> str:
    """Get base config directory, creating it if needed.
    
    When running under sudo/pkexec, resolve the real user's home
    so profiles/baselines are shared between GUI and CLI.
    """
    # Detect the real user's home when elevated
    real_home = None
    sudo_user = os.environ.get("SUDO_USER")
    pkexec_uid = os.environ.get("PKEXEC_UID")

    if sudo_user and sudo_user != "root":
        import pwd
        try:
            real_home = pwd.getpwnam(sudo_user).pw_dir
        except KeyError:
            pass
    elif pkexec_uid and pkexec_uid != "0":
        import pwd
        try:
            real_home = pwd.getpwuid(int(pkexec_uid)).pw_dir
        except (KeyError, ValueError):
            pass

    if not real_home:
        real_home = os.path.expanduser("~")

    base = os.path.join(real_home, ".haznet")

    # Migrate from old ~/.net-tune config directory if it exists
    old_base = os.path.join(real_home, ".net-tune")
    if os.path.isdir(old_base) and not os.path.isdir(base):
        try:
            shutil.copytree(old_base, base)
            log_action("MIGRATE", f"Migrated config from {old_base} → {base}")
        except Exception:
            pass  # Fall through to create fresh

    os.makedirs(base, exist_ok=True)
    return base


def get_profiles_dir() -> str:
    """Get profiles directory, creating it if needed."""
    d = os.path.join(get_base_dir(), "profiles")
    os.makedirs(d, exist_ok=True)
    return d


def get_benchmarks_dir() -> str:
    """Get benchmarks directory, creating it if needed."""
    d = os.path.join(get_base_dir(), "benchmarks")
    os.makedirs(d, exist_ok=True)
    return d


def get_history_path() -> str:
    """Get path to history log file."""
    return os.path.join(get_base_dir(), "history.log")


def get_baseline_path() -> str:
    """Get path to baseline profile."""
    return os.path.join(get_base_dir(), "baseline.json")


# ─── History logging ────────────────────────────────────────────────────────

def log_action(action: str, details: str = "") -> None:
    """Append an action to the history log."""
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    entry = f"[{timestamp}] {action}"
    if details:
        entry += f" — {details}"
    entry += "\n"
    try:
        with open(get_history_path(), "a") as f:
            f.write(entry)
    except OSError:
        pass


def get_history(lines: int = 50) -> List[str]:
    """Read last N lines from history log."""
    path = get_history_path()
    if not os.path.isfile(path):
        return []
    try:
        with open(path, "r") as f:
            all_lines = f.readlines()
        return all_lines[-lines:]
    except OSError:
        return []


def clear_history() -> bool:
    """Clear the history log."""
    try:
        with open(get_history_path(), "w") as f:
            f.write("")
        return True
    except OSError:
        return False


# ─── Profile capture ────────────────────────────────────────────────────────

def capture_full_profile(iface: str, name: str, description: str = "") -> Dict[str, Any]:
    """
    Capture a complete profile of current configuration.
    Returns the profile dict.
    """
    profile = {
        "name": name,
        "description": description,
        "interface": iface,
        "created": datetime.now().isoformat(),
        "version": "1.0",
        "nic": ethtool_wrapper.snapshot_nic_config(iface),
        "sysctl": sysctl_manager.snapshot_sysctl_config(),
        "irq": irq_manager.snapshot_irq_config(iface),
    }
    return profile


# ─── Profile save/load ──────────────────────────────────────────────────────

def save_profile(profile: Dict[str, Any], name: Optional[str] = None) -> Tuple[bool, str]:
    """
    Save a profile to disk.
    Uses profile['name'] or the name parameter as filename.
    """
    pname = name or profile.get("name", "unnamed")
    # Sanitize filename
    safe_name = "".join(c if c.isalnum() or c in "-_." else "_" for c in pname)
    filepath = os.path.join(get_profiles_dir(), f"{safe_name}.json")
    try:
        with open(filepath, "w") as f:
            json.dump(profile, f, indent=2, default=str)
        log_action("SAVE_PROFILE", f"Saved profile '{pname}' to {filepath}")
        return True, filepath
    except OSError as e:
        return False, str(e)


def load_profile(name: str) -> Tuple[Optional[Dict[str, Any]], str]:
    """Load a profile by name. Returns (profile_dict, message)."""
    safe_name = "".join(c if c.isalnum() or c in "-_." else "_" for c in name)
    filepath = os.path.join(get_profiles_dir(), f"{safe_name}.json")
    if not os.path.isfile(filepath):
        return None, f"Profile '{name}' not found at {filepath}"
    try:
        with open(filepath, "r") as f:
            profile = json.load(f)
        return profile, f"Loaded profile '{name}'"
    except (json.JSONDecodeError, OSError) as e:
        return None, f"Failed to load profile: {e}"


def list_profiles() -> List[Dict[str, str]]:
    """List all saved profiles. Returns list of {name, path, created, description}."""
    profiles = []
    profiles_dir = get_profiles_dir()
    for fname in sorted(os.listdir(profiles_dir)):
        if not fname.endswith(".json"):
            continue
        fpath = os.path.join(profiles_dir, fname)
        try:
            with open(fpath, "r") as f:
                data = json.load(f)
            profiles.append({
                "name": data.get("name", fname[:-5]),
                "path": fpath,
                "created": data.get("created", "unknown"),
                "description": data.get("description", ""),
                "interface": data.get("interface", "unknown"),
            })
        except (json.JSONDecodeError, OSError):
            profiles.append({
                "name": fname[:-5],
                "path": fpath,
                "created": "unknown",
                "description": "Error reading profile",
                "interface": "unknown",
            })
    return profiles


def delete_profile(name: str) -> Tuple[bool, str]:
    """Delete a saved profile."""
    safe_name = "".join(c if c.isalnum() or c in "-_." else "_" for c in name)
    filepath = os.path.join(get_profiles_dir(), f"{safe_name}.json")
    if not os.path.isfile(filepath):
        return False, f"Profile '{name}' not found"
    try:
        os.remove(filepath)
        log_action("DELETE_PROFILE", f"Deleted profile '{name}'")
        return True, f"Deleted profile '{name}'"
    except OSError as e:
        return False, str(e)


# ─── Export/Import ──────────────────────────────────────────────────────────

def export_profile(name: str, export_path: str) -> Tuple[bool, str]:
    """Export a profile to the specified path."""
    profile, msg = load_profile(name)
    if profile is None:
        return False, msg
    try:
        export_path = os.path.expanduser(export_path)
        with open(export_path, "w") as f:
            json.dump(profile, f, indent=2, default=str)
        log_action("EXPORT_PROFILE", f"Exported '{name}' to {export_path}")
        return True, f"Exported to {export_path}"
    except OSError as e:
        return False, str(e)


def import_profile(import_path: str, name: Optional[str] = None) -> Tuple[bool, str]:
    """Import a profile from a JSON file."""
    import_path = os.path.expanduser(import_path)
    if not os.path.isfile(import_path):
        return False, f"File not found: {import_path}"
    try:
        with open(import_path, "r") as f:
            profile = json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        return False, f"Failed to read profile: {e}"

    # Validate structure
    if not isinstance(profile, dict):
        return False, "Invalid profile format"
    required_keys = {"name", "nic", "sysctl"}
    if not required_keys.issubset(profile.keys()):
        return False, f"Profile missing required keys: {required_keys - profile.keys()}"

    if name:
        profile["name"] = name

    ok, msg = save_profile(profile)
    if ok:
        log_action("IMPORT_PROFILE", f"Imported profile from {import_path}")
    return ok, msg


# ─── Baseline ───────────────────────────────────────────────────────────────

def save_baseline(iface: str) -> Tuple[bool, str]:
    """Save current configuration as the baseline default."""
    profile = capture_full_profile(iface, "baseline", "Baseline default configuration")
    filepath = get_baseline_path()
    try:
        with open(filepath, "w") as f:
            json.dump(profile, f, indent=2, default=str)
        log_action("SAVE_BASELINE", f"Saved baseline for {iface}")
        return True, f"Baseline saved to {filepath}"
    except OSError as e:
        return False, str(e)


def load_baseline() -> Tuple[Optional[Dict[str, Any]], str]:
    """Load the baseline profile."""
    filepath = get_baseline_path()
    if not os.path.isfile(filepath):
        return None, "No baseline saved. Save one first."
    try:
        with open(filepath, "r") as f:
            profile = json.load(f)
        return profile, "Baseline loaded"
    except (json.JSONDecodeError, OSError) as e:
        return None, f"Failed to load baseline: {e}"


def has_baseline() -> bool:
    """Check if a baseline profile exists."""
    return os.path.isfile(get_baseline_path())


# ─── Apply profile ─────────────────────────────────────────────────────────

def apply_profile(profile: Dict[str, Any], iface: Optional[str] = None) -> Tuple[bool, List[str]]:
    """
    Apply a complete profile. Returns (overall_success, list_of_errors).
    If iface is provided, overrides the profile's interface setting.
    """
    errors = []
    target_iface = iface or profile.get("interface")
    if not target_iface:
        return False, ["No interface specified in profile or arguments"]

    profile_name = profile.get("name", "unnamed")
    log_action("APPLY_PROFILE", f"Applying profile '{profile_name}' to {target_iface}")

    # Apply NIC config
    nic_config = profile.get("nic", {})
    if nic_config:
        nic_errors = ethtool_wrapper.apply_nic_config(target_iface, nic_config)
        errors.extend(nic_errors)

    # Apply sysctl config
    sysctl_config = profile.get("sysctl", {})
    if sysctl_config:
        sysctl_errors = sysctl_manager.apply_sysctl_config(sysctl_config)
        errors.extend(sysctl_errors)

    # Apply IRQ config
    irq_config = profile.get("irq", {})
    if irq_config:
        irq_errors = irq_manager.apply_irq_config(target_iface, irq_config)
        errors.extend(irq_errors)

    success = len(errors) == 0
    status = "SUCCESS" if success else f"PARTIAL ({len(errors)} errors)"
    log_action("APPLY_RESULT", f"{status} for profile '{profile_name}'")

    return success, errors


def apply_profile_by_name(name: str, iface: Optional[str] = None) -> Tuple[bool, List[str]]:
    """Load and apply a profile by name."""
    profile, msg = load_profile(name)
    if profile is None:
        return False, [msg]
    return apply_profile(profile, iface)


def restore_baseline(iface: Optional[str] = None) -> Tuple[bool, List[str]]:
    """Restore the baseline configuration."""
    baseline, msg = load_baseline()
    if baseline is None:
        return False, [msg]
    log_action("RESTORE_BASELINE", f"Restoring baseline for {iface or 'default interface'}")
    return apply_profile(baseline, iface)


# ─── Presets ─────────────────────────────────────────────────────────────────

def create_preset_profile(preset_name: str, iface: str) -> Dict[str, Any]:
    """
    Create a profile from a built-in preset.
    preset_name: 'low_latency', 'throughput', or 'balanced'
    """
    preset_sysctl = sysctl_manager.PRESETS.get(preset_name)
    if not preset_sysctl:
        raise ValueError(f"Unknown preset: {preset_name}")

    # Start with current NIC/IRQ config, override sysctl
    profile = capture_full_profile(iface, f"preset_{preset_name}",
                                   f"Built-in {preset_name.replace('_', ' ').title()} preset")
    profile["sysctl"] = preset_sysctl

    # Adjust offloads based on preset
    if preset_name == "low_latency":
        profile["nic"]["offloads"] = {
            "generic-receive-offload": "on",
            "tcp-segmentation-offload": "on",
            "generic-segmentation-offload": "on",
            "large-receive-offload": "off",
            "rx-checksumming": "on",
            "tx-checksumming": "on",
        }
    elif preset_name == "throughput":
        profile["nic"]["offloads"] = {
            "generic-receive-offload": "on",
            "tcp-segmentation-offload": "on",
            "generic-segmentation-offload": "on",
            "large-receive-offload": "on",
            "rx-checksumming": "on",
            "tx-checksumming": "on",
        }

    return profile


def get_preset_names() -> List[str]:
    """Get list of available preset names."""
    return list(sysctl_manager.PRESETS.keys())
