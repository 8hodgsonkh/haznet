# HazNet — Advanced Linux Network Performance Tuning Tool
# Copyright (c) 2025-2026 Hazza. All rights reserved.
# Licensed under the MIT License. See LICENSE.md for details.

"""
main.py — Curses-based TUI for HazNet.

Provides a clean menu-driven interface for all network tuning operations.
Also supports non-interactive CLI mode for systemd service integration.
"""

import argparse
import curses
import json
import os
import sys
import textwrap
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import benchmark, ethtool_wrapper, interface, irq_manager
from . import profile_manager, service_manager, sysctl_manager


# ─── Color pairs ─────────────────────────────────────────────────────────────

COLOR_NORMAL = 0
COLOR_HEADER = 1
COLOR_SELECTED = 2
COLOR_SUCCESS = 3
COLOR_ERROR = 4
COLOR_WARNING = 5
COLOR_INFO = 6
COLOR_DIM = 7
COLOR_ACCENT = 8


def init_colors():
    """Initialize curses color pairs."""
    curses.start_color()
    curses.use_default_colors()
    curses.init_pair(COLOR_HEADER, curses.COLOR_CYAN, -1)
    curses.init_pair(COLOR_SELECTED, curses.COLOR_BLACK, curses.COLOR_CYAN)
    curses.init_pair(COLOR_SUCCESS, curses.COLOR_GREEN, -1)
    curses.init_pair(COLOR_ERROR, curses.COLOR_RED, -1)
    curses.init_pair(COLOR_WARNING, curses.COLOR_YELLOW, -1)
    curses.init_pair(COLOR_INFO, curses.COLOR_BLUE, -1)
    curses.init_pair(COLOR_DIM, curses.COLOR_WHITE, -1)
    curses.init_pair(COLOR_ACCENT, curses.COLOR_MAGENTA, -1)


# ─── TUI Helper Functions ───────────────────────────────────────────────────

def safe_addstr(win, y: int, x: int, text: str, attr=0):
    """Safely add string, ignoring out-of-bounds errors."""
    h, w = win.getmaxyx()
    if y < 0 or y >= h or x < 0:
        return
    max_len = w - x - 1
    if max_len <= 0:
        return
    try:
        win.addnstr(y, x, text, max_len, attr)
    except curses.error:
        pass


def draw_header(win, title: str):
    """Draw the application header."""
    h, w = win.getmaxyx()
    header = f" haznet — {title} "
    bar = "═" * w
    safe_addstr(win, 0, 0, bar, curses.color_pair(COLOR_HEADER))
    safe_addstr(win, 0, max(0, (w - len(header)) // 2), header,
                curses.color_pair(COLOR_HEADER) | curses.A_BOLD)


def draw_footer(win, message: str = "↑↓ Navigate  Enter Select  q Back/Quit"):
    """Draw the footer bar."""
    h, w = win.getmaxyx()
    bar = " " * (w - 1)
    safe_addstr(win, h - 1, 0, bar, curses.color_pair(COLOR_SELECTED))
    safe_addstr(win, h - 1, 1, message[:w - 2], curses.color_pair(COLOR_SELECTED))


def draw_status(win, message: str, color_pair: int = COLOR_INFO):
    """Draw a status message at the bottom."""
    h, w = win.getmaxyx()
    safe_addstr(win, h - 2, 1, " " * (w - 2))
    safe_addstr(win, h - 2, 1, message[:w - 3], curses.color_pair(color_pair))


def show_message(win, title: str, lines: List[str], wait: bool = True):
    """Show a message box with scrolling support."""
    win.clear()
    draw_header(win, title)
    h, w = win.getmaxyx()
    draw_footer(win, "Press any key to continue" if wait else "")

    max_lines = h - 4
    offset = 0
    total = len(lines)

    while True:
        # Clear content area
        for y in range(2, h - 2):
            safe_addstr(win, y, 0, " " * (w - 1))

        # Draw lines
        for i in range(min(max_lines, total - offset)):
            line = lines[offset + i]
            safe_addstr(win, i + 2, 1, line)

        # Scroll indicator
        if total > max_lines:
            pct = int((offset / max(1, total - max_lines)) * 100)
            safe_addstr(win, h - 2, w - 10, f" {pct:3d}% ",
                        curses.color_pair(COLOR_DIM))

        win.refresh()

        if not wait and total <= max_lines:
            return

        key = win.getch()
        if key in (ord('q'), ord('\n'), 27):
            return
        elif key == curses.KEY_DOWN and offset < total - max_lines:
            offset += 1
        elif key == curses.KEY_UP and offset > 0:
            offset -= 1
        elif key == curses.KEY_NPAGE:
            offset = min(offset + max_lines, max(0, total - max_lines))
        elif key == curses.KEY_PPAGE:
            offset = max(offset - max_lines, 0)
        elif key == curses.KEY_HOME:
            offset = 0
        elif key == curses.KEY_END:
            offset = max(0, total - max_lines)
        elif not wait:
            return


def menu_select(win, title: str, items: List[str],
                descriptions: Optional[List[str]] = None,
                footer: str = "↑↓ Navigate  Enter Select  q Back") -> int:
    """
    Display a menu and let user select an item.
    Returns selected index, or -1 if cancelled.
    """
    selected = 0
    offset = 0

    while True:
        win.clear()
        draw_header(win, title)
        h, w = win.getmaxyx()
        draw_footer(win, footer)

        max_visible = h - 5
        if selected < offset:
            offset = selected
        if selected >= offset + max_visible:
            offset = selected - max_visible + 1

        for i in range(min(max_visible, len(items) - offset)):
            idx = offset + i
            y = i + 2
            prefix = " ▸ " if idx == selected else "   "
            attr = curses.color_pair(COLOR_SELECTED) | curses.A_BOLD if idx == selected else 0
            text = f"{prefix}{items[idx]}"
            safe_addstr(win, y, 1, text, attr)
            if descriptions and idx < len(descriptions) and descriptions[idx]:
                desc_x = len(text) + 3
                if desc_x < w - 5:
                    safe_addstr(win, y, desc_x, descriptions[idx][:w - desc_x - 2],
                                curses.color_pair(COLOR_DIM))

        # Scroll indicator
        if len(items) > max_visible:
            safe_addstr(win, h - 3, w - 15,
                        f" {selected + 1}/{len(items)} ",
                        curses.color_pair(COLOR_DIM))

        win.refresh()
        key = win.getch()

        if key == curses.KEY_UP:
            selected = max(0, selected - 1)
        elif key == curses.KEY_DOWN:
            selected = min(len(items) - 1, selected + 1)
        elif key == curses.KEY_HOME:
            selected = 0
        elif key == curses.KEY_END:
            selected = len(items) - 1
        elif key == curses.KEY_NPAGE:
            selected = min(len(items) - 1, selected + max_visible)
        elif key == curses.KEY_PPAGE:
            selected = max(0, selected - max_visible)
        elif key in (ord('\n'), curses.KEY_ENTER):
            return selected
        elif key in (ord('q'), 27):
            return -1


def input_string(win, prompt: str, default: str = "",
                 y: int = -1, x: int = 1) -> Optional[str]:
    """Get string input from user. Returns None if cancelled."""
    h, w = win.getmaxyx()
    if y < 0:
        y = h // 2

    curses.echo()
    curses.curs_set(1)

    safe_addstr(win, y, x, f"{prompt} [{default}]: ")
    win.clrtoeol()
    win.refresh()

    try:
        inp = win.getstr(y, x + len(prompt) + len(default) + 5, w - x - len(prompt) - 10)
        result = inp.decode("utf-8").strip()
        if not result:
            result = default
    except (curses.error, UnicodeDecodeError):
        result = None
    finally:
        curses.noecho()
        curses.curs_set(0)

    return result


def confirm(win, message: str, default: bool = False) -> bool:
    """Ask for yes/no confirmation."""
    h, w = win.getmaxyx()
    y = h // 2
    hint = "[Y/n]" if default else "[y/N]"
    safe_addstr(win, y, 1, f"{message} {hint} ", curses.color_pair(COLOR_WARNING))
    win.refresh()
    key = win.getch()
    if key in (ord('y'), ord('Y')):
        return True
    elif key in (ord('n'), ord('N')):
        return False
    return default


def checkbox_select(win, title: str, labels: List[str],
                    checked: List[bool],
                    footer: str = "↑↓ Navigate  Space Toggle  a All  n None  Enter Apply  q Cancel") -> Optional[List[bool]]:
    """
    Display a checkbox list. User toggles items with Space, confirms with Enter.
    Returns updated checked list, or None if cancelled.
    """
    selected = 0
    offset = 0
    state = list(checked)  # copy

    while True:
        win.clear()
        draw_header(win, title)
        h, w = win.getmaxyx()
        draw_footer(win, footer)

        max_visible = h - 5
        if selected < offset:
            offset = selected
        if selected >= offset + max_visible:
            offset = selected - max_visible + 1

        for i in range(min(max_visible, len(labels) - offset)):
            idx = offset + i
            y = i + 2
            check = "[✓]" if state[idx] else "[ ]"
            cursor = "▸" if idx == selected else " "
            attr = curses.color_pair(COLOR_SELECTED) | curses.A_BOLD if idx == selected else 0
            check_attr = curses.color_pair(COLOR_SUCCESS) | curses.A_BOLD if state[idx] else curses.color_pair(COLOR_DIM)
            if idx == selected:
                check_attr = attr
            text = f" {cursor} {check} {labels[idx]}"
            safe_addstr(win, y, 1, text, attr)

        # Summary line
        enabled_count = sum(1 for s in state if s)
        safe_addstr(win, h - 3, 1,
                    f" {enabled_count}/{len(state)} enabled ",
                    curses.color_pair(COLOR_INFO))

        if len(labels) > max_visible:
            safe_addstr(win, h - 3, w - 15,
                        f" {selected + 1}/{len(labels)} ",
                        curses.color_pair(COLOR_DIM))

        win.refresh()
        key = win.getch()

        if key == curses.KEY_UP:
            selected = max(0, selected - 1)
        elif key == curses.KEY_DOWN:
            selected = min(len(labels) - 1, selected + 1)
        elif key == curses.KEY_HOME:
            selected = 0
        elif key == curses.KEY_END:
            selected = len(labels) - 1
        elif key == curses.KEY_NPAGE:
            selected = min(len(labels) - 1, selected + max_visible)
        elif key == curses.KEY_PPAGE:
            selected = max(0, selected - max_visible)
        elif key == ord(' '):
            state[selected] = not state[selected]
            # Auto-advance to next item
            if selected < len(labels) - 1:
                selected += 1
        elif key in (ord('a'), ord('A')):
            state = [True] * len(state)
        elif key in (ord('n'), ord('N')):
            state = [False] * len(state)
        elif key in (ord('\n'), curses.KEY_ENTER):
            return state
        elif key in (ord('q'), 27):
            return None


# ─── Application State ──────────────────────────────────────────────────────

class AppState:
    """Global application state."""

    def __init__(self):
        self.selected_iface: Optional[str] = None
        self.iface_info: Dict[str, str] = {}
        self.running = True


APP = AppState()


# ─── Screen: Interface Selection ─────────────────────────────────────────────

def screen_select_interface(win) -> Optional[str]:
    """Interface selection screen."""
    active = interface.get_active_interfaces()
    all_ifaces = interface.get_all_non_loopback_interfaces()

    if not all_ifaces:
        show_message(win, "Error", ["No non-loopback network interfaces found."])
        return None

    # Build display list
    items = []
    descriptions = []
    iface_list = []

    for iface in active:
        summary = interface.get_interface_summary(iface)
        label = f"{iface} [UP]"
        desc_parts = []
        if "driver" in summary:
            desc_parts.append(f"drv:{summary['driver']}")
        if "speed" in summary:
            desc_parts.append(summary["speed"])
        if "addresses" in summary:
            desc_parts.append(summary["addresses"])
        items.append(label)
        descriptions.append("  ".join(desc_parts))
        iface_list.append(iface)

    # Also show down interfaces
    for iface in all_ifaces:
        if iface not in active:
            items.append(f"{iface} [DOWN]")
            descriptions.append("")
            iface_list.append(iface)

    idx = menu_select(win, "Select Network Interface", items, descriptions)
    if idx < 0:
        return None
    return iface_list[idx]


# ─── Screen: Interface Info ──────────────────────────────────────────────────

def screen_interface_info(win):
    """Show detailed interface information."""
    iface = APP.selected_iface
    if not iface:
        return

    lines = []
    lines.append(f"Interface: {iface}")
    lines.append("─" * 50)

    summary = interface.get_interface_summary(iface)
    for key, val in summary.items():
        if key != "name":
            lines.append(f"  {key:15s}: {val}")

    lines.append("")
    lines.append("Driver Info (ethtool -i):")
    lines.append("─" * 50)
    info = interface.get_interface_info(iface)
    for key, val in info.items():
        lines.append(f"  {key:25s}: {val}")

    lines.append("")
    lines.append("Link Settings:")
    lines.append("─" * 50)
    settings = ethtool_wrapper.get_link_settings(iface)
    for key, val in settings.items():
        if not key.startswith("_"):
            lines.append(f"  {key:30s}: {val}")

    show_message(win, f"Interface Info — {iface}", lines)


# ─── Screen: Coalescing ─────────────────────────────────────────────────────

def screen_coalescing(win):
    """Interrupt coalescing configuration screen."""
    iface = APP.selected_iface
    coal = ethtool_wrapper.get_coalescing(iface)

    if not coal.get("_supported", True):
        show_message(win, "Coalescing", [
            f"Coalescing not supported on {iface}",
            coal.get("_error", ""),
        ])
        return

    editable_keys = [k for k in coal if not k.startswith("_") and not k.startswith("Coalesce")]

    while True:
        # Refresh values
        coal = ethtool_wrapper.get_coalescing(iface)
        items = []
        for key in editable_keys:
            val = coal.get(key, "?")
            items.append(f"{key}: {val}")

        items.append("─── Actions ───")
        items.append("Set adaptive-rx on/off")
        items.append("Set adaptive-tx on/off")
        items.append("Set rx-usecs")
        items.append("Set tx-usecs")
        items.append("Back")

        idx = menu_select(win, f"Coalescing — {iface}", items)
        if idx < 0 or items[idx] == "Back":
            return

        if items[idx].startswith("─"):
            continue
        elif items[idx] == "Set adaptive-rx on/off":
            cur = coal.get("Adaptive RX", coal.get("adaptive-rx", "off"))
            new_val = "off" if "on" in str(cur) else "on"
            if confirm(win, f"Set adaptive-rx to {new_val}?"):
                ok, msg = ethtool_wrapper.set_coalescing(iface, **{"adaptive-rx": new_val})
                draw_status(win, msg, COLOR_SUCCESS if ok else COLOR_ERROR)
                win.getch()
        elif items[idx] == "Set adaptive-tx on/off":
            cur = coal.get("Adaptive TX", coal.get("adaptive-tx", "off"))
            new_val = "off" if "on" in str(cur) else "on"
            if confirm(win, f"Set adaptive-tx to {new_val}?"):
                ok, msg = ethtool_wrapper.set_coalescing(iface, **{"adaptive-tx": new_val})
                draw_status(win, msg, COLOR_SUCCESS if ok else COLOR_ERROR)
                win.getch()
        elif items[idx] == "Set rx-usecs":
            val = input_string(win, "rx-usecs", str(coal.get("rx-usecs", "0")))
            if val and val.isdigit():
                ok, msg = ethtool_wrapper.set_coalescing(iface, **{"rx-usecs": val})
                draw_status(win, msg, COLOR_SUCCESS if ok else COLOR_ERROR)
                win.getch()
        elif items[idx] == "Set tx-usecs":
            val = input_string(win, "tx-usecs", str(coal.get("tx-usecs", "0")))
            if val and val.isdigit():
                ok, msg = ethtool_wrapper.set_coalescing(iface, **{"tx-usecs": val})
                draw_status(win, msg, COLOR_SUCCESS if ok else COLOR_ERROR)
                win.getch()


# ─── Screen: Ring Buffer ────────────────────────────────────────────────────

def screen_ring_buffer(win):
    """Ring buffer configuration screen."""
    iface = APP.selected_iface
    ring = ethtool_wrapper.get_ring_buffer(iface)

    if not ring.get("_supported", True):
        show_message(win, "Ring Buffer", [
            f"Ring buffer config not supported on {iface}",
            ring.get("_error", ""),
        ])
        return

    while True:
        ring = ethtool_wrapper.get_ring_buffer(iface)
        lines_items = []
        max_vals = ring.get("max", {})
        cur_vals = ring.get("current", {})

        for key in cur_vals:
            mx = max_vals.get(key, "?")
            cur = cur_vals[key]
            lines_items.append(f"{key}: {cur}  (max: {mx})")

        lines_items.append("─── Actions ───")
        lines_items.append("Set RX ring size")
        lines_items.append("Set TX ring size")
        lines_items.append("Back")

        idx = menu_select(win, f"Ring Buffer — {iface}", lines_items)
        if idx < 0 or lines_items[idx] == "Back":
            return

        if lines_items[idx].startswith("─"):
            continue
        elif lines_items[idx] == "Set RX ring size":
            mx = max_vals.get("RX", "?")
            val = input_string(win, f"RX ring size (max {mx})",
                               str(cur_vals.get("RX", "")))
            if val and val.isdigit():
                ok, msg = ethtool_wrapper.set_ring_buffer(iface, rx=val)
                draw_status(win, msg, COLOR_SUCCESS if ok else COLOR_ERROR)
                win.getch()
        elif lines_items[idx] == "Set TX ring size":
            mx = max_vals.get("TX", "?")
            val = input_string(win, f"TX ring size (max {mx})",
                               str(cur_vals.get("TX", "")))
            if val and val.isdigit():
                ok, msg = ethtool_wrapper.set_ring_buffer(iface, tx=val)
                draw_status(win, msg, COLOR_SUCCESS if ok else COLOR_ERROR)
                win.getch()


# ─── Screen: Channels/Queues ────────────────────────────────────────────────

def screen_channels(win):
    """Channel/queue count configuration screen."""
    iface = APP.selected_iface
    ch = ethtool_wrapper.get_channels(iface)

    if not ch.get("_supported", True):
        show_message(win, "Channels", [
            f"Channel config not supported on {iface}",
            ch.get("_error", ""),
        ])
        return

    while True:
        ch = ethtool_wrapper.get_channels(iface)
        items = []
        max_vals = ch.get("max", {})
        cur_vals = ch.get("current", {})

        for key in cur_vals:
            mx = max_vals.get(key, "?")
            cur = cur_vals[key]
            items.append(f"{key}: {cur}  (max: {mx})")

        items.append("─── Actions ───")
        for key in ["RX", "TX", "Combined"]:
            if key in cur_vals:
                items.append(f"Set {key} channels")
        items.append("Back")

        idx = menu_select(win, f"Channels — {iface}", items)
        if idx < 0 or items[idx] == "Back":
            return
        if items[idx].startswith("─"):
            continue

        for key in ["RX", "TX", "Combined"]:
            if items[idx] == f"Set {key} channels":
                mx = max_vals.get(key, "?")
                val = input_string(win, f"{key} channels (max {mx})",
                                   str(cur_vals.get(key, "")))
                if val and val.isdigit():
                    ok, msg = ethtool_wrapper.set_channels(iface, **{key.lower(): val})
                    draw_status(win, msg, COLOR_SUCCESS if ok else COLOR_ERROR)
                    win.getch()


# ─── Screen: Offloads ───────────────────────────────────────────────────────

def screen_offloads(win):
    """NIC offload features configuration screen."""
    iface = APP.selected_iface

    key_features = [
        ("generic-receive-offload", "GRO"),
        ("tcp-segmentation-offload", "TSO"),
        ("generic-segmentation-offload", "GSO"),
        ("large-receive-offload", "LRO"),
        ("rx-checksumming", "RX Checksum"),
        ("tx-checksumming", "TX Checksum"),
        ("scatter-gather", "Scatter-Gather"),
    ]

    while True:
        offloads = ethtool_wrapper.get_offloads(iface)
        if not offloads.get("_supported", True):
            show_message(win, "Offloads", [f"Not supported on {iface}"])
            return

        items = []
        feat_keys = []
        for feat_name, label in key_features:
            state = offloads.get(feat_name, "N/A")
            fixed = " [fixed]" if ethtool_wrapper.is_feature_fixed(state) else ""
            items.append(f"{label:20s} {state}{fixed}")
            feat_keys.append(feat_name)

        items.append("─── Toggle Feature ───")
        for feat_name, label in key_features:
            state = offloads.get(feat_name, "")
            if not ethtool_wrapper.is_feature_fixed(state):
                on = ethtool_wrapper.is_feature_on(state)
                action = "Disable" if on else "Enable"
                items.append(f"{action} {label}")
                feat_keys.append(feat_name)

        items.append("Back")
        feat_keys.append(None)

        idx = menu_select(win, f"Offloads — {iface}", items)
        if idx < 0 or items[idx] == "Back":
            return
        if items[idx].startswith("─"):
            continue

        # Handle toggle actions
        if items[idx].startswith("Enable ") or items[idx].startswith("Disable "):
            # Find the feature
            for feat_name, label in key_features:
                if label in items[idx]:
                    state = offloads.get(feat_name, "")
                    new_state = "off" if ethtool_wrapper.is_feature_on(state) else "on"
                    ok, msg = ethtool_wrapper.set_offload(iface, feat_name, new_state)
                    draw_status(win, msg, COLOR_SUCCESS if ok else COLOR_ERROR)
                    win.getch()
                    break


# ─── Screen: Flow Control ───────────────────────────────────────────────────

def screen_flow_control(win):
    """Flow control / pause frames configuration."""
    iface = APP.selected_iface

    while True:
        pause = ethtool_wrapper.get_pause(iface)
        if not pause.get("_supported", True):
            show_message(win, "Flow Control", [
                f"Pause/flow control not supported on {iface}",
                pause.get("_error", ""),
            ])
            return

        items = []
        for key, val in pause.items():
            if not key.startswith("_") and "Pause" not in key:
                items.append(f"{key}: {val}")

        items.append("─── Actions ───")
        items.append("Toggle Autonegotiate")
        items.append("Toggle RX")
        items.append("Toggle TX")
        items.append("Back")

        idx = menu_select(win, f"Flow Control — {iface}", items)
        if idx < 0 or items[idx] == "Back":
            return
        if items[idx].startswith("─"):
            continue

        if items[idx] == "Toggle Autonegotiate":
            cur = pause.get("Autonegotiate", "off")
            new = "off" if cur == "on" else "on"
            ok, msg = ethtool_wrapper.set_pause(iface, autoneg=new)
            draw_status(win, msg, COLOR_SUCCESS if ok else COLOR_ERROR)
            win.getch()
        elif items[idx] == "Toggle RX":
            cur = pause.get("RX", "off")
            new = "off" if cur == "on" else "on"
            ok, msg = ethtool_wrapper.set_pause(iface, rx=new)
            draw_status(win, msg, COLOR_SUCCESS if ok else COLOR_ERROR)
            win.getch()
        elif items[idx] == "Toggle TX":
            cur = pause.get("TX", "off")
            new = "off" if cur == "on" else "on"
            ok, msg = ethtool_wrapper.set_pause(iface, tx=new)
            draw_status(win, msg, COLOR_SUCCESS if ok else COLOR_ERROR)
            win.getch()


# ─── Screen: Sysctl Tuning ──────────────────────────────────────────────────

def screen_sysctl(win):
    """Kernel sysctl tuning screen."""
    iface = APP.selected_iface

    categories = [
        ("Core Network", [
            "net.core.busy_poll", "net.core.busy_read",
            "net.core.rmem_max", "net.core.wmem_max",
            "net.core.rmem_default", "net.core.wmem_default",
            "net.core.netdev_max_backlog",
            "net.core.netdev_budget", "net.core.netdev_budget_usecs",
            "net.core.somaxconn", "net.core.optmem_max",
        ]),
        ("TCP Settings", [
            "net.ipv4.tcp_low_latency", "net.ipv4.tcp_fastopen",
            "net.ipv4.tcp_rmem", "net.ipv4.tcp_wmem",
            "net.ipv4.tcp_mtu_probing", "net.ipv4.tcp_timestamps",
            "net.ipv4.tcp_sack", "net.ipv4.tcp_window_scaling",
            "net.ipv4.tcp_no_metrics_save", "net.ipv4.tcp_max_syn_backlog",
        ]),
        ("Congestion Control", None),
        ("Queue Discipline", None),
    ]

    while True:
        items = []
        for cat_name, _ in categories:
            items.append(cat_name)
        items.append("View All Current Values")
        items.append("Back")

        idx = menu_select(win, f"Sysctl Tuning — {iface}", items)
        if idx < 0 or items[idx] == "Back":
            return

        if items[idx] == "View All Current Values":
            _show_all_sysctls(win)
        elif items[idx] == "Congestion Control":
            _screen_congestion(win)
        elif items[idx] == "Queue Discipline":
            _screen_qdisc(win, iface)
        else:
            # Find category
            for cat_name, keys in categories:
                if cat_name == items[idx] and keys:
                    _screen_sysctl_category(win, cat_name, keys)
                    break


def _show_all_sysctls(win):
    """Display all managed sysctl values."""
    values = sysctl_manager.get_all_managed_values()
    lines = []
    for key, val in sorted(values.items()):
        meta = sysctl_manager.MANAGED_SYSCTLS.get(key, {})
        desc = meta.get("desc", "")
        if val is not None:
            lines.append(f"  {key}")
            lines.append(f"    Value: {val}")
            if desc:
                lines.append(f"    Desc:  {desc}")
            lines.append("")
        else:
            lines.append(f"  {key}  [NOT AVAILABLE]")
            lines.append("")

    # Also show congestion control and qdisc
    cc = sysctl_manager.get_current_congestion_control()
    avail = sysctl_manager.get_available_congestion_controls()
    lines.append(f"  Congestion Control: {cc}")
    lines.append(f"    Available: {', '.join(avail)}")
    lines.append("")
    qdisc = sysctl_manager.get_default_qdisc()
    lines.append(f"  Default Qdisc: {qdisc}")

    show_message(win, "All Sysctl Values", lines)


def _screen_sysctl_category(win, cat_name: str, keys: List[str]):
    """Edit sysctl values in a category."""
    while True:
        items = []
        available_keys = []
        for key in keys:
            val = sysctl_manager.sysctl_read(key)
            meta = sysctl_manager.MANAGED_SYSCTLS.get(key, {})
            desc = meta.get("desc", "")
            if val is not None:
                items.append(f"{key} = {val}")
                available_keys.append(key)
            else:
                items.append(f"{key} [NOT AVAILABLE]")
                available_keys.append(None)

        items.append("Back")
        available_keys.append(None)

        idx = menu_select(win, f"Sysctl: {cat_name}", items)
        if idx < 0 or items[idx] == "Back":
            return

        key = available_keys[idx]
        if key is None:
            continue

        # Get current value and metadata
        cur_val = sysctl_manager.sysctl_read(key)
        meta = sysctl_manager.MANAGED_SYSCTLS.get(key, {})
        vtype = meta.get("type", "int")
        desc = meta.get("desc", "")

        # Show info and prompt
        win.clear()
        draw_header(win, f"Edit: {key}")
        h, w = win.getmaxyx()
        safe_addstr(win, 2, 1, f"Key:     {key}")
        safe_addstr(win, 3, 1, f"Current: {cur_val}")
        safe_addstr(win, 4, 1, f"Type:    {vtype}")
        if desc:
            safe_addstr(win, 5, 1, f"Desc:    {desc}")
        if "min" in meta:
            safe_addstr(win, 6, 1, f"Range:   {meta.get('min')} — {meta.get('max')}")

        new_val = input_string(win, "New value", cur_val or "", y=8)
        if new_val is None:
            continue

        # Validate
        valid, vmsg = sysctl_manager.validate_value(key, new_val)
        if not valid:
            draw_status(win, f"Invalid: {vmsg}", COLOR_ERROR)
            win.getch()
            continue

        if confirm(win, f"Set {key} = {new_val}?"):
            ok, msg = sysctl_manager.sysctl_write(key, new_val)
            draw_status(win, msg, COLOR_SUCCESS if ok else COLOR_ERROR)
            profile_manager.log_action("SYSCTL_SET", f"{key} = {new_val}: {msg}")
            win.getch()


def _screen_congestion(win):
    """Congestion control selection."""
    available = sysctl_manager.get_available_congestion_controls()
    current = sysctl_manager.get_current_congestion_control()

    items = []
    for algo in available:
        marker = " ◄ active" if algo == current else ""
        items.append(f"{algo}{marker}")

    # Add BBR option if not available
    if "bbr" not in available:
        items.append("Enable BBR (load module)")

    items.append("Back")

    idx = menu_select(win, "Congestion Control", items)
    if idx < 0 or items[idx] == "Back":
        return

    if items[idx] == "Enable BBR (load module)":
        ok, msg = sysctl_manager.set_congestion_control("bbr")
        draw_status(win, msg, COLOR_SUCCESS if ok else COLOR_ERROR)
        win.getch()
    else:
        algo = items[idx].split()[0]
        if algo != current:
            ok, msg = sysctl_manager.set_congestion_control(algo)
            draw_status(win, msg, COLOR_SUCCESS if ok else COLOR_ERROR)
            win.getch()


def _screen_qdisc(win, iface: str):
    """Queue discipline selection."""
    current_default = sysctl_manager.get_default_qdisc()
    current_iface = sysctl_manager.get_interface_qdisc(iface)

    items = [
        f"Default qdisc: {current_default}",
        f"Interface qdisc ({iface}): {current_iface or 'unknown'}",
        "─── Set Default Qdisc ───",
    ]

    qdiscs = ["fq", "fq_codel", "pfifo_fast", "sfq", "cake", "noqueue"]
    for q in qdiscs:
        marker = " ◄" if q == current_default else ""
        items.append(f"  {q}{marker}")

    items.append("─── Set Interface Qdisc ───")
    for q in ["fq", "fq_codel", "cake"]:
        items.append(f"  Apply {q} to {iface}")
    items.append("Back")

    idx = menu_select(win, "Queue Discipline", items)
    if idx < 0 or items[idx] == "Back":
        return
    if items[idx].startswith("─"):
        return

    text = items[idx].strip()
    # Set default qdisc
    for q in qdiscs:
        if text == q or text == f"{q} ◄":
            ok, msg = sysctl_manager.set_default_qdisc(q)
            draw_status(win, msg, COLOR_SUCCESS if ok else COLOR_ERROR)
            win.getch()
            return

    # Set interface qdisc
    if text.startswith("Apply "):
        parts = text.split()
        if len(parts) >= 2:
            q = parts[1]
            ok, msg = sysctl_manager.set_interface_qdisc(iface, q)
            draw_status(win, msg, COLOR_SUCCESS if ok else COLOR_ERROR)
            win.getch()


# ─── Screen: IRQ / RPS / XPS ────────────────────────────────────────────────

def screen_irq(win):
    """IRQ affinity, RPS, and XPS configuration."""
    iface = APP.selected_iface

    while True:
        items = [
            "View IRQ Affinities",
            "View RPS Configuration",
            "View XPS Configuration",
            "View CPU Isolation Info",
            "─── Actions ───",
            "Distribute IRQs across CPUs",
            "Configure RPS (per-core checkboxes)",
            "Configure XPS (per-core checkboxes)",
            "Set NAPI Weight",
            "Back",
        ]

        idx = menu_select(win, f"IRQ / RPS / XPS — {iface}", items)
        if idx < 0 or items[idx] == "Back":
            return
        if items[idx].startswith("─"):
            continue

        if items[idx] == "View IRQ Affinities":
            _show_irq_affinities(win, iface)
        elif items[idx] == "View RPS Configuration":
            _show_rps(win, iface)
        elif items[idx] == "View XPS Configuration":
            _show_xps(win, iface)
        elif items[idx] == "View CPU Isolation Info":
            _show_cpu_info(win)
        elif items[idx] == "Distribute IRQs across CPUs":
            _distribute_irqs(win, iface)
        elif items[idx] == "Configure RPS (per-core checkboxes)":
            _set_rps(win, iface)
        elif items[idx] == "Configure XPS (per-core checkboxes)":
            _set_xps(win, iface)
        elif items[idx] == "Set NAPI Weight":
            _set_napi(win, iface)


def _show_irq_affinities(win, iface: str):
    """Show IRQ affinities for the interface."""
    affinities = irq_manager.get_all_irq_affinities(iface)
    lines = []
    if not affinities:
        lines.append(f"No IRQs found for {iface}")
    else:
        lines.append(f"{'IRQ':>6s}  {'Name':20s}  {'Mask':20s}  CPUs")
        lines.append("─" * 70)
        for irq, info in sorted(affinities.items()):
            lines.append(f"{irq:>6d}  {info['name']:20s}  {info['mask']:20s}  {info['cpus']}")
    show_message(win, f"IRQ Affinities — {iface}", lines)


def _show_rps(win, iface: str):
    """Show RPS configuration with per-core visual."""
    rps = irq_manager.get_rps_cpus(iface)
    num_cpus = irq_manager.get_cpu_count()
    lines = []
    if not rps:
        lines.append(f"No RX queues found for {iface}")
    else:
        # Header with CPU numbers
        cpu_hdr = "          " + " ".join(f"{c:>2d}" for c in range(num_cpus))
        lines.append("RPS — Receive Packet Steering")
        lines.append("Each ✓ means that CPU processes packets for that RX queue")
        lines.append("")
        lines.append(cpu_hdr)
        lines.append("          " + "───" * num_cpus)
        for queue, mask in sorted(rps.items()):
            cpus = set(irq_manager.mask_to_cpu_list(mask))
            row = f"{queue:8s}  " + " ".join(
                " ✓" if c in cpus else " ·" for c in range(num_cpus)
            )
            lines.append(row)

        enabled = set(irq_manager.mask_to_cpu_list(list(rps.values())[0])) if rps else set()
        lines.append("")
        lines.append(f"  Enabled cores: {len(enabled)}/{num_cpus}")
        lines.append(f"  Mask: {list(rps.values())[0] if rps else 'N/A'}")

    rps_fc = irq_manager.get_rps_flow_cnt(iface)
    if rps_fc:
        lines.append("")
        lines.append("RPS Flow Count:")
        for queue, cnt in sorted(rps_fc.items()):
            lines.append(f"  {queue}: {cnt}")

    show_message(win, f"RPS — {iface}", lines)


def _show_xps(win, iface: str):
    """Show XPS configuration with per-core visual."""
    xps = irq_manager.get_xps_cpus(iface)
    num_cpus = irq_manager.get_cpu_count()
    lines = []
    if not xps:
        lines.append(f"No TX queues found for {iface}")
    else:
        cpu_hdr = "          " + " ".join(f"{c:>2d}" for c in range(num_cpus))
        lines.append("XPS — Transmit Packet Steering")
        lines.append("Each ✓ means that CPU can transmit on that TX queue")
        lines.append("")
        lines.append(cpu_hdr)
        lines.append("          " + "───" * num_cpus)
        for queue, mask in sorted(xps.items()):
            cpus = set(irq_manager.mask_to_cpu_list(mask))
            row = f"{queue:8s}  " + " ".join(
                " ✓" if c in cpus else " ·" for c in range(num_cpus)
            )
            lines.append(row)
    show_message(win, f"XPS — {iface}", lines)


def _show_cpu_info(win):
    """Show CPU isolation information."""
    online = irq_manager.get_online_cpus()
    isolated = irq_manager.get_isolated_cpus()
    non_isolated = irq_manager.get_non_isolated_cpus()

    lines = [
        f"Total CPUs:        {irq_manager.get_cpu_count()}",
        f"Online CPUs:       {','.join(str(c) for c in online)}",
        f"Isolated CPUs:     {','.join(str(c) for c in isolated) if isolated else 'none'}",
        f"Non-isolated CPUs: {','.join(str(c) for c in non_isolated)}",
        "",
    ]

    try:
        with open("/proc/cmdline", "r") as f:
            cmdline = f.read().strip()
        lines.append("Kernel command line:")
        # Wrap long command line
        for i in range(0, len(cmdline), 70):
            lines.append(f"  {cmdline[i:i+70]}")
    except OSError:
        pass

    show_message(win, "CPU Info", lines)


def _distribute_irqs(win, iface: str):
    """Distribute IRQs across CPUs."""
    non_iso = irq_manager.get_non_isolated_cpus()
    msg = f"Distribute IRQs across CPUs: {','.join(str(c) for c in non_iso)}?"

    if confirm(win, msg):
        errors = irq_manager.distribute_irqs_across_cpus(iface, non_iso)
        if errors:
            show_message(win, "IRQ Distribution", ["Errors:"] + errors)
        else:
            draw_status(win, "IRQs distributed successfully", COLOR_SUCCESS)
            win.getch()


def _set_rps(win, iface: str):
    """Set RPS with smart distribution modes."""
    rps = irq_manager.get_rps_cpus(iface)
    if not rps:
        show_message(win, "RPS", [f"No RX queues found for {iface}"])
        return

    queues = sorted(rps.keys())
    num_queues = len(queues)
    topo = irq_manager.get_smt_topology()
    physical_cores = irq_manager.get_physical_cores()
    non_iso = irq_manager.get_non_isolated_cpus()
    num_cpus = irq_manager.get_cpu_count()
    isolated = set(irq_manager.get_isolated_cpus())
    has_smt = any(len(sibs) > 1 for sibs in topo.values())

    info = [
        f"  {num_queues} RX queues,  {len(physical_cores)} physical cores"
        + (f",  {num_cpus} threads (SMT on)" if has_smt else ""),
        "",
        "RPS steers incoming packets to CPUs. Each RX queue needs a",
        "CPU assignment. Fewer CPUs per queue = less lock contention",
        "= lower latency. More CPUs = higher throughput.",
    ]

    mode_items = [
        "Physical cores only (1 core per queue, lowest latency)",
    ]
    mode_help = [
        "Assigns queue 0→core 0, queue 1→core 1, etc. No SMT",
        "sharing means zero contention on execution units.",
    ]

    if has_smt:
        mode_items.append("Core pairs (physical + SMT sibling per queue)")
        mode_help.append(
            "Assigns queue 0→cores 0,8  queue 1→cores 1,9 etc."
            " Low latency with a fallback thread for bursts."
        )

    mode_items.extend([
        "All CPUs on every queue (maximum throughput)",
        "Custom — pick CPUs per queue individually",
        "Custom — same CPUs for all queues",
        "Back",
    ])

    # Build fancy title
    title_lines = [f"RPS — {iface}"] + info
    idx = menu_select(win, "\n".join(title_lines), mode_items)
    if idx < 0 or mode_items[idx] == "Back":
        return

    chosen = mode_items[idx]
    errors = []

    if chosen.startswith("Physical cores only"):
        # 1 physical core per queue, round-robin
        usable = [c for c in physical_cores if c not in isolated]
        if not usable:
            usable = physical_cores
        for i, q in enumerate(queues):
            cpu = usable[i % len(usable)]
            mask = irq_manager.cpu_list_to_mask([cpu])
            ok, msg = irq_manager.set_rps_cpus(iface, q, mask)
            if not ok:
                errors.append(msg)
        _rps_done(win, iface, errors, f"1 physical core per queue ({len(usable)} cores)")

    elif chosen.startswith("Core pairs"):
        # Physical core + SMT sibling per queue
        usable_pairs = []
        for siblings in topo.values():
            if siblings[0] not in isolated:
                usable_pairs.append(siblings)
        if not usable_pairs:
            usable_pairs = list(topo.values())
        for i, q in enumerate(queues):
            pair = usable_pairs[i % len(usable_pairs)]
            mask = irq_manager.cpu_list_to_mask(pair)
            ok, msg = irq_manager.set_rps_cpus(iface, q, mask)
            if not ok:
                errors.append(msg)
        _rps_done(win, iface, errors, f"core pairs ({len(usable_pairs)} pairs)")

    elif chosen.startswith("All CPUs"):
        mask = irq_manager.cpu_list_to_mask(non_iso if non_iso else list(range(num_cpus)))
        errs = irq_manager.set_rps_all_queues(iface, mask)
        _rps_done(win, iface, errs, f"all {len(non_iso)} CPUs on every queue")

    elif chosen.startswith("Custom — pick CPUs per queue"):
        for q in queues:
            cur_mask = rps.get(q, "0")
            cur_cpus = set(irq_manager.mask_to_cpu_list(cur_mask))
            labels = []
            checked = []
            for cpu in range(num_cpus):
                tag = " (isolated)" if cpu in isolated else ""
                sib = irq_manager.get_core_pair(cpu)
                sib_str = f" [pair: {','.join(str(s) for s in sib)}]" if has_smt else ""
                labels.append(f"CPU {cpu:2d}{tag}{sib_str}")
                checked.append(cpu in cur_cpus)
            result = checkbox_select(
                win, f"RPS — Select CPUs for {q} on {iface}",
                labels, checked
            )
            if result is None:
                return  # cancelled
            selected = [i for i, on in enumerate(result) if on]
            mask = irq_manager.cpu_list_to_mask(selected) if selected else "0"
            ok, msg = irq_manager.set_rps_cpus(iface, q, mask)
            if not ok:
                errors.append(msg)
        _rps_done(win, iface, errors, "custom per-queue")

    elif chosen.startswith("Custom — same CPUs"):
        first_mask = list(rps.values())[0]
        current_cpus = set(irq_manager.mask_to_cpu_list(first_mask))
        labels = []
        checked = []
        for cpu in range(num_cpus):
            tag = " (isolated)" if cpu in isolated else ""
            sib = irq_manager.get_core_pair(cpu)
            sib_str = f" [pair: {','.join(str(s) for s in sib)}]" if has_smt else ""
            labels.append(f"CPU {cpu:2d}{tag}{sib_str}")
            checked.append(cpu in current_cpus)
        result = checkbox_select(
            win, f"RPS — Select CPUs for ALL queues on {iface}",
            labels, checked
        )
        if result is None:
            return
        selected = [i for i, on in enumerate(result) if on]
        mask = irq_manager.cpu_list_to_mask(selected) if selected else "0"
        errs = irq_manager.set_rps_all_queues(iface, mask)
        _rps_done(win, iface, errs, f"{len(selected)} CPUs on all queues")


def _rps_done(win, iface, errors, desc):
    """Show RPS result."""
    if errors:
        show_message(win, "RPS", ["Errors:"] + errors)
    else:
        draw_status(win, f"RPS set: {desc}", COLOR_SUCCESS)
        profile_manager.log_action("RPS_SET", f"{iface} {desc}")
        win.getch()


def _set_xps(win, iface: str):
    """Set XPS with smart distribution modes."""
    xps = irq_manager.get_xps_cpus(iface)
    if not xps:
        show_message(win, "XPS", [f"No TX queues found for {iface}"])
        return

    queues = sorted(xps.keys())
    num_queues = len(queues)
    topo = irq_manager.get_smt_topology()
    physical_cores = irq_manager.get_physical_cores()
    non_iso = irq_manager.get_non_isolated_cpus()
    num_cpus = irq_manager.get_cpu_count()
    isolated = set(irq_manager.get_isolated_cpus())
    has_smt = any(len(sibs) > 1 for sibs in topo.values())

    info = [
        f"  {num_queues} TX queues,  {len(physical_cores)} physical cores"
        + (f",  {num_cpus} threads (SMT on)" if has_smt else ""),
        "",
        "XPS steers outgoing packets to TX queues. Pinning each queue",
        "to a specific CPU avoids lock contention when multiple CPUs",
        "try to transmit. Fewer CPUs per queue = less fighting.",
    ]

    mode_items = [
        "Physical cores only (1 core per queue, lowest latency)",
    ]
    if has_smt:
        mode_items.append("Core pairs (physical + SMT sibling per queue)")
    mode_items.extend([
        "All CPUs on every queue (maximum throughput)",
        "Custom — pick CPUs per queue individually",
        "Custom — same CPUs for all queues",
        "Back",
    ])

    title_lines = [f"XPS — {iface}"] + info
    idx = menu_select(win, "\n".join(title_lines), mode_items)
    if idx < 0 or mode_items[idx] == "Back":
        return

    chosen = mode_items[idx]
    errors = []

    if chosen.startswith("Physical cores only"):
        usable = [c for c in physical_cores if c not in isolated]
        if not usable:
            usable = physical_cores
        for i, q in enumerate(queues):
            cpu = usable[i % len(usable)]
            mask = irq_manager.cpu_list_to_mask([cpu])
            ok, msg = irq_manager.set_xps_cpus(iface, q, mask)
            if not ok:
                errors.append(msg)
        _xps_done(win, iface, errors, f"1 physical core per queue ({len(usable)} cores)")

    elif chosen.startswith("Core pairs"):
        usable_pairs = []
        for siblings in topo.values():
            if siblings[0] not in isolated:
                usable_pairs.append(siblings)
        if not usable_pairs:
            usable_pairs = list(topo.values())
        for i, q in enumerate(queues):
            pair = usable_pairs[i % len(usable_pairs)]
            mask = irq_manager.cpu_list_to_mask(pair)
            ok, msg = irq_manager.set_xps_cpus(iface, q, mask)
            if not ok:
                errors.append(msg)
        _xps_done(win, iface, errors, f"core pairs ({len(usable_pairs)} pairs)")

    elif chosen.startswith("All CPUs"):
        mask = irq_manager.cpu_list_to_mask(non_iso if non_iso else list(range(num_cpus)))
        errs = []
        for q in queues:
            ok, msg = irq_manager.set_xps_cpus(iface, q, mask)
            if not ok:
                errs.append(msg)
        _xps_done(win, iface, errs, f"all {len(non_iso)} CPUs on every queue")

    elif chosen.startswith("Custom — pick CPUs per queue"):
        for q in queues:
            cur_mask = xps.get(q, "0")
            cur_cpus = set(irq_manager.mask_to_cpu_list(cur_mask))
            labels = []
            checked = []
            for cpu in range(num_cpus):
                tag = " (isolated)" if cpu in isolated else ""
                sib = irq_manager.get_core_pair(cpu)
                sib_str = f" [pair: {','.join(str(s) for s in sib)}]" if has_smt else ""
                labels.append(f"CPU {cpu:2d}{tag}{sib_str}")
                checked.append(cpu in cur_cpus)
            result = checkbox_select(
                win, f"XPS — Select CPUs for {q} on {iface}",
                labels, checked
            )
            if result is None:
                return
            selected = [i for i, on in enumerate(result) if on]
            mask = irq_manager.cpu_list_to_mask(selected) if selected else "0"
            ok, msg = irq_manager.set_xps_cpus(iface, q, mask)
            if not ok:
                errors.append(msg)
        _xps_done(win, iface, errors, "custom per-queue")

    elif chosen.startswith("Custom — same CPUs"):
        first_mask = list(xps.values())[0]
        current_cpus = set(irq_manager.mask_to_cpu_list(first_mask))
        labels = []
        checked = []
        for cpu in range(num_cpus):
            tag = " (isolated)" if cpu in isolated else ""
            sib = irq_manager.get_core_pair(cpu)
            sib_str = f" [pair: {','.join(str(s) for s in sib)}]" if has_smt else ""
            labels.append(f"CPU {cpu:2d}{tag}{sib_str}")
            checked.append(cpu in current_cpus)
        result = checkbox_select(
            win, f"XPS — Select CPUs for ALL queues on {iface}",
            labels, checked
        )
        if result is None:
            return
        selected = [i for i, on in enumerate(result) if on]
        mask = irq_manager.cpu_list_to_mask(selected) if selected else "0"
        errs = []
        for q in queues:
            ok, msg = irq_manager.set_xps_cpus(iface, q, mask)
            if not ok:
                errs.append(msg)
        _xps_done(win, iface, errs, f"{len(selected)} CPUs on all queues")


def _xps_done(win, iface, errors, desc):
    """Show XPS result."""
    if errors:
        show_message(win, "XPS", ["Errors:"] + errors)
    else:
        draw_status(win, f"XPS set: {desc}", COLOR_SUCCESS)
        profile_manager.log_action("XPS_SET", f"{iface} {desc}")
        win.getch()


def _set_napi(win, iface: str):
    """Set NAPI weight."""
    current = irq_manager.get_napi_weight(iface)
    if current is None:
        show_message(win, "NAPI", ["NAPI weight not exposed via sysfs for this interface."])
        return

    val = input_string(win, f"NAPI weight (current: {current})", str(current))
    if val and val.isdigit():
        ok, msg = irq_manager.set_napi_weight(iface, int(val))
        draw_status(win, msg, COLOR_SUCCESS if ok else COLOR_ERROR)
        win.getch()


# ─── Screen: Profiles ───────────────────────────────────────────────────────

def screen_profiles(win):
    """Profile management screen."""
    iface = APP.selected_iface

    while True:
        items = [
            "Save Current Config as Profile",
            "Load & Apply Profile",
            "Apply Preset (Low Latency / Throughput / Balanced)",
            "List Saved Profiles",
            "Export Profile to JSON",
            "Import Profile from JSON",
            "Delete Profile",
            "─── Baseline ───",
            "Save Current as Baseline",
            "Restore Baseline",
            "─── History ───",
            "View History Log",
            "Back",
        ]

        idx = menu_select(win, f"Profiles — {iface}", items)
        if idx < 0 or items[idx] == "Back":
            return
        if items[idx].startswith("─"):
            continue

        if items[idx] == "Save Current Config as Profile":
            _save_profile(win, iface)
        elif items[idx] == "Load & Apply Profile":
            _load_apply_profile(win, iface)
        elif items[idx].startswith("Apply Preset"):
            _apply_preset(win, iface)
        elif items[idx] == "List Saved Profiles":
            _list_profiles(win)
        elif items[idx] == "Export Profile to JSON":
            _export_profile(win)
        elif items[idx] == "Import Profile from JSON":
            _import_profile(win)
        elif items[idx] == "Delete Profile":
            _delete_profile(win)
        elif items[idx] == "Save Current as Baseline":
            if confirm(win, "Save current configuration as baseline?"):
                ok, msg = profile_manager.save_baseline(iface)
                draw_status(win, msg, COLOR_SUCCESS if ok else COLOR_ERROR)
                win.getch()
        elif items[idx] == "Restore Baseline":
            if confirm(win, "Restore baseline configuration?"):
                ok, errors = profile_manager.restore_baseline(iface)
                if ok:
                    draw_status(win, "Baseline restored", COLOR_SUCCESS)
                else:
                    show_message(win, "Restore Baseline", ["Errors:"] + errors)
                win.getch()
        elif items[idx] == "View History Log":
            history = profile_manager.get_history(100)
            if history:
                show_message(win, "History Log", [l.rstrip() for l in history])
            else:
                show_message(win, "History Log", ["No history entries yet."])


def _save_profile(win, iface: str):
    """Save current config as a named profile."""
    name = input_string(win, "Profile name")
    if not name:
        return
    desc = input_string(win, "Description (optional)", "")

    profile = profile_manager.capture_full_profile(iface, name, desc or "")
    ok, msg = profile_manager.save_profile(profile)
    draw_status(win, msg, COLOR_SUCCESS if ok else COLOR_ERROR)
    win.getch()


def _load_apply_profile(win, iface: str):
    """Load and apply a saved profile."""
    profiles = profile_manager.list_profiles()
    if not profiles:
        show_message(win, "Profiles", ["No saved profiles found."])
        return

    items = [f"{p['name']}  ({p['interface']}, {p['created'][:10]})" for p in profiles]
    items.append("Back")

    idx = menu_select(win, "Select Profile to Apply", items)
    if idx < 0 or items[idx] == "Back":
        return

    pname = profiles[idx]["name"]
    if confirm(win, f"Apply profile '{pname}' to {iface}?"):
        # Save baseline first if none exists
        if not profile_manager.has_baseline():
            profile_manager.save_baseline(iface)

        ok, errors = profile_manager.apply_profile_by_name(pname, iface)
        if ok:
            draw_status(win, f"Profile '{pname}' applied successfully", COLOR_SUCCESS)
        else:
            lines = [f"Profile '{pname}' applied with errors:"] + errors
            show_message(win, "Apply Profile", lines)
        win.getch()


def _apply_preset(win, iface: str):
    """Apply a built-in preset."""
    presets = profile_manager.get_preset_names()
    items = [p.replace("_", " ").title() for p in presets]
    items.append("Back")

    idx = menu_select(win, "Select Preset", items)
    if idx < 0 or items[idx] == "Back":
        return

    preset_name = presets[idx]
    if confirm(win, f"Apply {items[idx]} preset to {iface}?"):
        # Save baseline first
        if not profile_manager.has_baseline():
            profile_manager.save_baseline(iface)

        profile = profile_manager.create_preset_profile(preset_name, iface)
        ok, errors = profile_manager.apply_profile(profile, iface)
        if ok:
            draw_status(win, f"{items[idx]} preset applied", COLOR_SUCCESS)
        else:
            show_message(win, "Apply Preset", ["Errors:"] + errors)
        win.getch()


def _list_profiles(win):
    """Show list of saved profiles."""
    profiles = profile_manager.list_profiles()
    if not profiles:
        show_message(win, "Profiles", ["No saved profiles."])
        return

    lines = []
    for p in profiles:
        lines.append(f"  Name:      {p['name']}")
        lines.append(f"  Interface: {p['interface']}")
        lines.append(f"  Created:   {p['created']}")
        lines.append(f"  Desc:      {p['description']}")
        lines.append(f"  Path:      {p['path']}")
        lines.append("")
    show_message(win, "Saved Profiles", lines)


def _export_profile(win):
    """Export a profile to an external path."""
    profiles = profile_manager.list_profiles()
    if not profiles:
        show_message(win, "Export", ["No profiles to export."])
        return

    items = [p["name"] for p in profiles]
    items.append("Back")
    idx = menu_select(win, "Select Profile to Export", items)
    if idx < 0 or items[idx] == "Back":
        return

    pname = profiles[idx]["name"]
    path = input_string(win, "Export path", f"~/haznet-{pname}.json")
    if path:
        ok, msg = profile_manager.export_profile(pname, path)
        draw_status(win, msg, COLOR_SUCCESS if ok else COLOR_ERROR)
        win.getch()


def _import_profile(win):
    """Import a profile from a JSON file."""
    path = input_string(win, "Import JSON file path")
    if not path:
        return
    name = input_string(win, "Profile name (optional, leave empty for auto)")

    ok, msg = profile_manager.import_profile(path, name if name else None)
    draw_status(win, msg, COLOR_SUCCESS if ok else COLOR_ERROR)
    win.getch()


def _delete_profile(win):
    """Delete a saved profile."""
    profiles = profile_manager.list_profiles()
    if not profiles:
        show_message(win, "Delete", ["No profiles to delete."])
        return

    items = [p["name"] for p in profiles]
    items.append("Back")
    idx = menu_select(win, "Select Profile to Delete", items)
    if idx < 0 or items[idx] == "Back":
        return

    pname = profiles[idx]["name"]
    if confirm(win, f"Delete profile '{pname}'? This cannot be undone."):
        ok, msg = profile_manager.delete_profile(pname)
        draw_status(win, msg, COLOR_SUCCESS if ok else COLOR_ERROR)
        win.getch()


# ─── Screen: Boot Persistence ───────────────────────────────────────────────

def screen_boot_persistence(win):
    """systemd service management for boot persistence."""
    iface = APP.selected_iface

    while True:
        status = service_manager.get_service_status()
        items = [
            f"Service Status: {status}",
            "─── Actions ───",
            "Make Profile Apply at Boot",
            "Regenerate Service File",
            "View Service File",
            "Disable Boot Persistence",
            "Back",
        ]

        idx = menu_select(win, f"Boot Persistence — {iface}", items)
        if idx < 0 or items[idx] == "Back":
            return
        if items[idx].startswith("─") or items[idx].startswith("Service"):
            continue

        if items[idx] == "Make Profile Apply at Boot":
            _enable_boot(win, iface)
        elif items[idx] == "Regenerate Service File":
            _regen_service(win, iface)
        elif items[idx] == "View Service File":
            content = service_manager.get_service_details()
            if content:
                show_message(win, "Service File", content.splitlines())
            else:
                show_message(win, "Service File", ["No service file installed."])
        elif items[idx] == "Disable Boot Persistence":
            if confirm(win, "Disable boot persistence and remove service?"):
                ok, msg = service_manager.uninstall_service()
                draw_status(win, msg, COLOR_SUCCESS if ok else COLOR_ERROR)
                win.getch()


def _enable_boot(win, iface: str):
    """Enable boot persistence with a profile."""
    profiles = profile_manager.list_profiles()
    if not profiles:
        show_message(win, "Boot Persistence", [
            "No saved profiles. Save a profile first.",
        ])
        return

    items = [p["name"] for p in profiles]
    items.append("Back")
    idx = menu_select(win, "Select Profile for Boot", items)
    if idx < 0 or items[idx] == "Back":
        return

    pname = profiles[idx]["name"]
    if confirm(win, f"Apply '{pname}' at every boot on {iface}?"):
        ok, msg = service_manager.install_service(pname, iface)
        draw_status(win, msg, COLOR_SUCCESS if ok else COLOR_ERROR)
        win.getch()


def _regen_service(win, iface: str):
    """Regenerate the service file."""
    profiles = profile_manager.list_profiles()
    if not profiles:
        show_message(win, "Regenerate", ["No profiles available."])
        return

    items = [p["name"] for p in profiles]
    items.append("Back")
    idx = menu_select(win, "Select Profile for Service", items)
    if idx < 0 or items[idx] == "Back":
        return

    pname = profiles[idx]["name"]
    ok, msg = service_manager.regenerate_service(pname, iface)
    draw_status(win, msg, COLOR_SUCCESS if ok else COLOR_ERROR)
    win.getch()


# ─── Screen: Benchmark ──────────────────────────────────────────────────────

def screen_benchmark(win):
    """Benchmark mode screen."""
    iface = APP.selected_iface

    while True:
        items = [
            "Run Ping Jitter Test",
            "Run Full Benchmark (Before/After)",
            "Run iperf3 Test",
            "View Saved Benchmarks",
            "Back",
        ]

        descs = [
            "Quick latency check",
            "Benchmark before & after profile change",
            "Requires iperf3 server" + (" [installed]" if benchmark.iperf3_available() else " [NOT INSTALLED]"),
            "",
            "",
        ]

        idx = menu_select(win, f"Benchmark — {iface}", items, descs)
        if idx < 0 or items[idx] == "Back":
            return

        if items[idx] == "Run Ping Jitter Test":
            _run_ping(win)
        elif items[idx] == "Run Full Benchmark (Before/After)":
            _run_full_benchmark(win, iface)
        elif items[idx] == "Run iperf3 Test":
            _run_iperf(win)
        elif items[idx] == "View Saved Benchmarks":
            _view_benchmarks(win)


def _run_ping(win):
    """Run a standalone ping test."""
    target = input_string(win, "Ping target", "8.8.8.8")
    if not target:
        return

    draw_status(win, "Running ping test...", COLOR_INFO)
    win.refresh()

    result = benchmark.run_ping_test(target=target)
    lines = []
    if result.get("success"):
        lines.append(f"Target:      {target}")
        lines.append(f"Min:         {result.get('min_ms', '?')} ms")
        lines.append(f"Avg:         {result.get('avg_ms', '?')} ms")
        lines.append(f"Max:         {result.get('max_ms', '?')} ms")
        lines.append(f"Jitter:      {result.get('jitter_ms', '?')} ms")
        lines.append(f"Packet loss: {result.get('packet_loss_pct', '?')}%")
    else:
        lines.append(f"Ping failed: {result.get('error', 'unknown error')}")
    show_message(win, "Ping Results", lines)


def _run_full_benchmark(win, iface: str):
    """Run a before/after benchmark."""
    target = input_string(win, "Ping target", "8.8.8.8")
    if not target:
        return

    iperf_server = None
    if benchmark.iperf3_available():
        iperf_server = input_string(win, "iperf3 server (empty to skip)", "")
        if not iperf_server:
            iperf_server = None

    # Run 'before' benchmark
    draw_status(win, "Running BEFORE benchmark...", COLOR_INFO)
    win.refresh()

    results = benchmark.run_before_after_benchmark(
        ping_target=target, iperf_server=iperf_server
    )
    bench_id = results.get("benchmark_id", "")

    show_message(win, "Before Benchmark Complete", [
        "BEFORE benchmark completed and saved.",
        f"Benchmark ID: {bench_id}",
        "",
        "Now apply your profile/preset changes, then come back",
        "and select 'Complete After Benchmark' from the benchmark menu.",
        "",
        f"To complete later, use benchmark ID: {bench_id}",
    ])

    # Ask if they want to run 'after' now
    if confirm(win, "Run AFTER benchmark now?"):
        draw_status(win, "Running AFTER benchmark...", COLOR_INFO)
        win.refresh()

        results = benchmark.complete_benchmark(
            bench_id, ping_target=target, iperf_server=iperf_server
        )
        formatted = benchmark.format_benchmark_results(results)
        show_message(win, "Benchmark Results", formatted.splitlines())


def _run_iperf(win):
    """Run a standalone iperf3 test."""
    if not benchmark.iperf3_available():
        show_message(win, "iperf3", ["iperf3 is not installed.", "Install it with your package manager."])
        return

    server = input_string(win, "iperf3 server address")
    if not server:
        return
    port = input_string(win, "Port", "5201")
    if not port:
        return

    draw_status(win, "Running iperf3 test...", COLOR_INFO)
    win.refresh()

    result = benchmark.run_iperf3_test(server=server, port=int(port))
    lines = []
    if result.get("success"):
        lines.append(f"Server:       {server}:{port}")
        lines.append(f"Protocol:     {result.get('protocol', 'TCP')}")
        lines.append(f"Send:         {result.get('sent_mbps', 0):.2f} Mbps")
        lines.append(f"Receive:      {result.get('received_mbps', 0):.2f} Mbps")
        lines.append(f"Retransmits:  {result.get('retransmits', '?')}")
    else:
        lines.append(f"iperf3 failed: {result.get('error', 'unknown')}")
    show_message(win, "iperf3 Results", lines)


def _view_benchmarks(win):
    """View saved benchmark results."""
    benchmarks = benchmark.list_benchmarks()
    if not benchmarks:
        show_message(win, "Benchmarks", ["No saved benchmarks."])
        return

    items = []
    for b in benchmarks:
        complete = "Complete" if b["has_after"] else "Before only"
        items.append(f"{b['id']}  [{complete}]  {b['timestamp']}")
    items.append("Back")

    idx = menu_select(win, "Saved Benchmarks", items)
    if idx < 0 or items[idx] == "Back":
        return

    # Load and display
    bench = benchmarks[idx]
    try:
        with open(bench["path"], "r") as f:
            data = json.load(f)
        formatted = benchmark.format_benchmark_results(data)
        show_message(win, f"Benchmark: {bench['id']}", formatted.splitlines())
    except (json.JSONDecodeError, OSError) as e:
        show_message(win, "Error", [str(e)])


# ─── Main Menu ──────────────────────────────────────────────────────────────

def main_menu(win):
    """Main application menu loop."""
    init_colors()
    curses.curs_set(0)

    # Check root
    if os.geteuid() != 0:
        show_message(win, "Warning", [
            "haznet should be run as root for full functionality.",
            "Some operations will fail without root privileges.",
            "",
            "Re-run with: sudo haznet",
            "",
            "Press any key to continue anyway...",
        ])

    # Check ethtool
    if not ethtool_wrapper.ethtool_available():
        show_message(win, "Warning", [
            "ethtool is not installed!",
            "NIC hardware tuning features will not work.",
            "",
            "Install: sudo pacman -S ethtool   (Arch)",
            "         sudo apt install ethtool  (Debian/Ubuntu)",
            "         sudo dnf install ethtool  (Fedora)",
        ])

    # Interface selection
    iface = screen_select_interface(win)
    if not iface:
        return

    APP.selected_iface = iface
    APP.iface_info = interface.get_interface_info(iface)
    profile_manager.log_action("SESSION_START", f"Selected interface: {iface}")

    while APP.running:
        driver = APP.iface_info.get("driver", "?")
        speed = interface.get_link_speed(iface) or "?"

        items = [
            f"Interface: {iface}  (driver: {driver}, speed: {speed})",
            "═" * 50,
            "Interface Info",
            "NIC Tuning (ethtool)",
            "Kernel Tuning (sysctl)",
            "IRQ / RPS / XPS",
            "Profiles",
            "Boot Persistence (systemd)",
            "Benchmark",
            "═" * 50,
            "Change Interface",
            "Quit",
        ]

        descs = [
            "", "",
            "Driver, firmware, link details",
            "Coalescing, ring buffers, offloads, flow control",
            "Buffer sizes, busy poll, congestion, qdisc",
            "IRQ affinity, RPS/XPS steering, NAPI",
            "Save/load/export/import profiles, presets",
            "Apply profile at boot via systemd service",
            "Ping jitter, iperf3 throughput tests",
            "", "", "",
        ]

        idx = menu_select(win, "Main Menu", items, descs,
                          footer="↑↓ Navigate  Enter Select  q Quit")
        if idx < 0 or items[idx] == "Quit":
            APP.running = False
            profile_manager.log_action("SESSION_END", "")
            return

        selected = items[idx]
        if selected.startswith("═") or selected.startswith("Interface:"):
            continue

        if selected == "Interface Info":
            screen_interface_info(win)
        elif selected == "NIC Tuning (ethtool)":
            _screen_nic_tuning(win)
        elif selected == "Kernel Tuning (sysctl)":
            screen_sysctl(win)
        elif selected == "IRQ / RPS / XPS":
            screen_irq(win)
        elif selected == "Profiles":
            screen_profiles(win)
        elif selected == "Boot Persistence (systemd)":
            screen_boot_persistence(win)
        elif selected == "Benchmark":
            screen_benchmark(win)
        elif selected == "Change Interface":
            new_iface = screen_select_interface(win)
            if new_iface:
                APP.selected_iface = new_iface
                iface = new_iface
                APP.iface_info = interface.get_interface_info(iface)


def _screen_nic_tuning(win):
    """NIC tuning sub-menu."""
    while True:
        items = [
            "Interrupt Coalescing",
            "Ring Buffer Sizes",
            "Channel / Queue Counts",
            "Offload Features (GRO/TSO/GSO/LRO/Checksum)",
            "Flow Control (Pause Frames)",
            "Back",
        ]

        idx = menu_select(win, f"NIC Tuning — {APP.selected_iface}", items)
        if idx < 0 or items[idx] == "Back":
            return

        if items[idx] == "Interrupt Coalescing":
            screen_coalescing(win)
        elif items[idx] == "Ring Buffer Sizes":
            screen_ring_buffer(win)
        elif items[idx] == "Channel / Queue Counts":
            screen_channels(win)
        elif items[idx].startswith("Offload Features"):
            screen_offloads(win)
        elif items[idx].startswith("Flow Control"):
            screen_flow_control(win)


# ─── Non-interactive CLI mode ────────────────────────────────────────────────

def run_non_interactive(args):
    """Run in non-interactive mode (for systemd service)."""
    errors = []

    if args.restore_baseline:
        iface = args.interface
        ok, errs = profile_manager.restore_baseline(iface)
        if not ok:
            for e in errs:
                print(f"ERROR: {e}", file=sys.stderr)
            sys.exit(1)
        print("Baseline restored successfully.")
        sys.exit(0)

    if args.apply_profile:
        profile_path = args.apply_profile
        iface = args.interface

        # Load profile
        if os.path.isfile(profile_path):
            # Direct file path
            try:
                with open(profile_path, "r") as f:
                    profile = json.load(f)
            except (json.JSONDecodeError, OSError) as e:
                print(f"ERROR: Failed to load profile: {e}", file=sys.stderr)
                sys.exit(1)
        else:
            # Try as profile name
            profile, msg = profile_manager.load_profile(profile_path)
            if profile is None:
                print(f"ERROR: {msg}", file=sys.stderr)
                sys.exit(1)

        # Check if interface exists
        if iface:
            all_ifaces = interface.get_all_non_loopback_interfaces()
            if iface not in all_ifaces:
                print(f"WARNING: Interface {iface} not found. Available: {', '.join(all_ifaces)}",
                      file=sys.stderr)
                # Don't fail — interface might come up later
                # But exit with code 1 as a warning
                sys.exit(1)

        # Apply
        ok, errs = profile_manager.apply_profile(profile, iface)
        if errs:
            for e in errs:
                print(f"WARNING: {e}", file=sys.stderr)
        if ok:
            print(f"Profile applied successfully to {iface or 'default interface'}.")
            sys.exit(0)
        else:
            print(f"Profile applied with {len(errs)} error(s).", file=sys.stderr)
            sys.exit(1 if not ok else 0)


# ─── Entry point ─────────────────────────────────────────────────────────────

def parse_args():
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        prog="haznet",
        description="Advanced Linux Network Performance Tuning Tool"
    )
    parser.add_argument("--apply-profile", metavar="PATH_OR_NAME",
                        help="Apply profile (non-interactive mode)")
    parser.add_argument("--restore-baseline", action="store_true",
                        help="Restore baseline configuration")
    parser.add_argument("--interface", "-i", metavar="IFACE",
                        help="Network interface to use")
    parser.add_argument("--non-interactive", action="store_true",
                        help="Run without TUI (for service mode)")
    parser.add_argument("--version", action="version", version="haznet 1.0.0")
    return parser.parse_args()


def main():
    """Main entry point."""
    args = parse_args()

    # Non-interactive mode
    if args.non_interactive or args.apply_profile or args.restore_baseline:
        run_non_interactive(args)
        return

    # Interactive TUI mode
    try:
        curses.wrapper(main_menu)
    except KeyboardInterrupt:
        print("\nExiting.")
    except curses.error as e:
        print(f"Terminal error: {e}")
        print("Try resizing your terminal window (minimum 80x24).")
        sys.exit(1)


if __name__ == "__main__":
    main()
