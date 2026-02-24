#!/usr/bin/env python3
# HazNet — Advanced Linux Network Performance Tuning Tool
# Copyright (c) 2025-2026 Hazza. All rights reserved.
# Licensed under the MIT License. See LICENSE.md for details.

"""
gui.py — PyQt6 GUI for HazNet network tuning tool.

Full-featured desktop app with layman-terms explanations for every setting,
latency/performance impact indicators, and an easy-to-use interface.
"""

import os
import sys
import json
import traceback
from typing import Any, Dict, List, Optional, Tuple

from PyQt6.QtCore import Qt, QThread, pyqtSignal, QTimer, QSize
from PyQt6.QtGui import QFont, QColor, QIcon, QPalette, QAction
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QTabWidget, QGroupBox, QLabel, QPushButton, QComboBox, QSpinBox,
    QCheckBox, QLineEdit, QTextEdit, QTableWidget, QTableWidgetItem,
    QHeaderView, QMessageBox, QFileDialog, QStatusBar, QFrame,
    QScrollArea, QGridLayout, QSplitter, QToolTip, QProgressBar,
    QDialog, QDialogButtonBox, QFormLayout, QRadioButton, QButtonGroup,
    QSizePolicy, QStyle, QSystemTrayIcon, QMenu,
)

from haznet import interface, ethtool_wrapper, sysctl_manager, irq_manager
from haznet import profile_manager, service_manager, benchmark


# ─── Layman explanations with latency/performance impacts ──────────────────

OFFLOAD_EXPLANATIONS = {
    "generic-receive-offload": {
        "name": "GRO (Generic Receive Offload)",
        "what": "Merges small incoming packets into bigger ones before your apps see them.",
        "latency": "INCREASES latency — holds packets waiting for more to merge.",
        "performance": "Boosts throughput for large downloads/streams.",
        "recommendation": "OFF for gaming/real-time. ON for file servers.",
        "impact": "latency_bad",
    },
    "tcp-segmentation-offload": {
        "name": "TSO (TCP Segmentation Offload)",
        "what": "Lets the NIC split large outgoing data into smaller packets instead of the CPU doing it.",
        "latency": "Slight increase — NIC batches data before sending.",
        "performance": "Saves CPU time on uploads/sending.",
        "recommendation": "OFF for lowest latency. ON for heavy uploads.",
        "impact": "latency_slight",
    },
    "generic-segmentation-offload": {
        "name": "GSO (Generic Segmentation Offload)",
        "what": "Software version of TSO — the kernel splits data just before handing it to the NIC.",
        "latency": "Small increase — similar batching to TSO but in software.",
        "performance": "Less CPU than doing it packet-by-packet.",
        "recommendation": "OFF for lowest latency. ON for balanced workloads.",
        "impact": "latency_slight",
    },
    "large-receive-offload": {
        "name": "LRO (Large Receive Offload)",
        "what": "Hardware version of GRO — the NIC itself merges incoming packets.",
        "latency": "INCREASES latency — same as GRO but done on the NIC chip.",
        "performance": "Best throughput for receive-heavy workloads.",
        "recommendation": "OFF for gaming/real-time. OFF for routing/forwarding too.",
        "impact": "latency_bad",
    },
    "rx-checksumming": {
        "name": "RX Checksum Offload",
        "what": "The NIC verifies incoming packet checksums instead of the CPU.",
        "latency": "No impact — actually FASTER since hardware does it.",
        "performance": "Saves CPU cycles. Free performance.",
        "recommendation": "ON always. No reason to disable this.",
        "impact": "good",
    },
    "tx-checksumming": {
        "name": "TX Checksum Offload",
        "what": "The NIC calculates outgoing checksums instead of the CPU.",
        "latency": "No impact — hardware does it faster than software.",
        "performance": "Saves CPU cycles. Free performance.",
        "recommendation": "ON always. No reason to disable this.",
        "impact": "good",
    },
    "scatter-gather": {
        "name": "Scatter-Gather",
        "what": "Lets the NIC read data from multiple memory locations without copying it all together first.",
        "latency": "No latency impact.",
        "performance": "Reduces memory copies, saves CPU.",
        "recommendation": "ON always. Free performance.",
        "impact": "good",
    },
    "tx-scatter-gather": {
        "name": "TX Scatter-Gather",
        "what": "Same as scatter-gather but specifically for outgoing data.",
        "latency": "No latency impact.",
        "performance": "Reduces memory copies on transmit.",
        "recommendation": "ON always.",
        "impact": "good",
    },
}

SYSCTL_EXPLANATIONS = {
    "net.core.busy_poll": {
        "what": "Instead of sleeping and waiting for packets, the CPU actively checks (\"busy-polls\") the NIC.",
        "latency": "REDUCES latency — packets are found faster (no sleep/wake delay).",
        "performance": "Uses more CPU power. Set to 50µs for gaming, 0 for servers.",
        "recommendation": "50 for low latency, 0 to save power.",
    },
    "net.core.busy_read": {
        "what": "Same as busy_poll but specifically when apps call read() on sockets.",
        "latency": "REDUCES latency for reads.",
        "performance": "Uses more CPU. Match busy_poll value.",
        "recommendation": "50 for low latency, 0 for servers.",
    },
    "net.core.rmem_max": {
        "what": "Maximum size of the receive buffer (inbox) for any network socket.",
        "latency": "Larger = prevents packet drops under load (which cause retransmits = bad latency).",
        "performance": "Larger = better for high-bandwidth connections.",
        "recommendation": "16MB+ for fast networks, default (212KB) is fine for basic use.",
    },
    "net.core.wmem_max": {
        "what": "Maximum size of the send buffer (outbox) for any network socket.",
        "latency": "Larger helps prevent stalls when sending bursts.",
        "performance": "Larger = better for uploads and sending.",
        "recommendation": "16MB+ for fast networks.",
    },
    "net.core.rmem_default": {
        "what": "Default receive buffer size (used when apps don't set their own).",
        "latency": "Indirect — prevents small-buffer bottlenecks.",
        "performance": "Reasonable default handles most workloads.",
        "recommendation": "212992 (default) is usually fine.",
    },
    "net.core.wmem_default": {
        "what": "Default send buffer size (used when apps don't set their own).",
        "latency": "Indirect — prevents small-buffer bottlenecks.",
        "performance": "Reasonable default handles most workloads.",
        "recommendation": "212992 (default) is usually fine.",
    },
    "net.core.netdev_max_backlog": {
        "what": "How many packets can wait in line before the CPU processes them. Like a waiting room.",
        "latency": "Too small = drops under load. Too large = old packets sit in queue.",
        "performance": "5000-10000 for busy servers. 1000 default is okay for desktops.",
        "recommendation": "5000 for gaming, 10000 for servers.",
    },
    "net.core.netdev_budget": {
        "what": "How many packets the kernel processes in one batch before letting other things run.",
        "latency": "Higher = processes more packets at once (less delay per batch).",
        "performance": "Higher = more CPU for networking, less for everything else.",
        "recommendation": "600 for low latency, 300 (default) for balanced.",
    },
    "net.core.netdev_budget_usecs": {
        "what": "Time limit in microseconds for each processing batch.",
        "latency": "Higher = kernel spends more time on packets (lower network latency).",
        "performance": "Higher = less CPU for apps/games between batches.",
        "recommendation": "8000 for low latency, 2000 (default) for balanced.",
    },
    "net.core.somaxconn": {
        "what": "Max number of connections waiting to be accepted. Like a phone queue.",
        "latency": "Only matters for servers accepting many connections.",
        "performance": "Higher prevents connection drops under load.",
        "recommendation": "4096+ for servers. Desktop default (4096) is fine.",
    },
    "net.core.optmem_max": {
        "what": "Max size for ancillary (extra) per-socket data.",
        "latency": "Rarely relevant.",
        "performance": "Bigger helps complex socket apps.",
        "recommendation": "Keep default unless you know you need more.",
    },
    "net.ipv4.tcp_low_latency": {
        "what": "Tells the kernel to prefer low latency over throughput for TCP.",
        "latency": "Deprecated since kernel 4.14 — does nothing on modern kernels.",
        "performance": "No effect on modern kernels.",
        "recommendation": "Ignore. Included for compatibility only.",
    },
    "net.ipv4.tcp_fastopen": {
        "what": "Sends data in the very first connection packet (saves 1 round trip).",
        "latency": "REDUCES latency for new connections by ~1 RTT.",
        "performance": "Great for web browsing and short connections.",
        "recommendation": "3 (both client and server) for best results.",
    },
    "net.ipv4.tcp_rmem": {
        "what": "TCP receive buffer sizes: minimum, default, and maximum.",
        "latency": "Larger max prevents drops on fast connections.",
        "performance": "Auto-tuned by kernel between min and max.",
        "recommendation": "4096 131072 16777216 for most setups.",
    },
    "net.ipv4.tcp_wmem": {
        "what": "TCP send buffer sizes: minimum, default, and maximum.",
        "latency": "Larger max handles burst sends better.",
        "performance": "Auto-tuned by kernel between min and max.",
        "recommendation": "4096 65536 16777216 for most setups.",
    },
    "net.ipv4.tcp_mtu_probing": {
        "what": "Discovers the largest packet size that works on your path. Avoids fragmentation.",
        "latency": "Can help if packets are being fragmented (slows things down).",
        "performance": "Larger packets = fewer packets = more efficient.",
        "recommendation": "1 (default) or 2 (force) for better performance.",
    },
    "net.ipv4.tcp_timestamps": {
        "what": "Adds timestamps to TCP packets for better round-trip time estimates.",
        "latency": "Slightly more data per packet but better congestion detection.",
        "performance": "Helps the kernel tune timeouts and retransmits.",
        "recommendation": "ON (default). Essential for high-speed connections.",
    },
    "net.ipv4.tcp_sack": {
        "what": "Selective ACK — tells the sender exactly which packets were lost instead of re-sending everything.",
        "latency": "REDUCES latency on lossy connections (fewer unnecessary retransmits).",
        "performance": "Critical for connections with any packet loss.",
        "recommendation": "ON (default). Never disable this.",
    },
    "net.ipv4.tcp_window_scaling": {
        "what": "Allows larger TCP windows (more data in-flight). Required for fast connections.",
        "latency": "Indirect — allows higher throughput which fills the pipe faster.",
        "performance": "Required for connections faster than ~1 Gbps.",
        "recommendation": "ON (default). Never disable this.",
    },
    "net.ipv4.tcp_no_metrics_save": {
        "what": "Forgets connection quality data when connections close.",
        "latency": "Prevents old/bad metrics from slowing down new connections.",
        "performance": "Fresh start for each connection. Good for varied destinations.",
        "recommendation": "1 (on) for desktops. 0 for repeated connections to same servers.",
    },
    "net.ipv4.tcp_max_syn_backlog": {
        "what": "Max half-open connections (SYN received, not yet ACK'd). Server protection.",
        "latency": "Only matters for busy servers.",
        "performance": "Prevents SYN flood drops.",
        "recommendation": "4096 for servers. Desktop default is fine.",
    },
}

RPS_EXPLANATION = (
    "RPS (Receive Packet Steering) spreads incoming network packets across "
    "your CPU cores. Without it, one core handles ALL incoming traffic — "
    "creating a bottleneck.\n\n"
    "Think of it like checkout lanes at a store: instead of one cashier "
    "handling every customer, you open more lanes.\n\n"
    "⚡ LATENCY: Fewer cores per queue = less fighting = lower latency\n"
    "📈 THROUGHPUT: More cores = higher total bandwidth capacity"
)

XPS_EXPLANATION = (
    "XPS (Transmit Packet Steering) is the outgoing version of RPS. "
    "It assigns specific CPU cores to specific TX (transmit) queues.\n\n"
    "Without it, any CPU can send through any queue, causing lock "
    "contention (like two people trying to use the same door at once).\n\n"
    "🏎️ PERFECT LOCALITY (recommended): Match each TX queue to the same CPU "
    "that handles the corresponding RX queue's IRQ. This keeps ALL packet "
    "processing (RX interrupt → softirq → app → TX send) on the SAME CPU, "
    "maximising cache warmth and eliminating cross-CPU overhead. This is the "
    "technique that achieved 1.2M req/s in the famous Talawah HTTP tuning post.\n\n"
    "⚡ LATENCY: 1 core per queue = no lock fighting = lowest latency\n"
    "📈 THROUGHPUT: More cores per queue = handles bursts better"
)

COALESCING_EXPLANATION = (
    "Interrupt coalescing controls how often the NIC interrupts the CPU.\n\n"
    "Normally, every packet triggers a CPU interrupt. Coalescing batches "
    "them: 'wait X microseconds and tell me about all packets at once'.\n\n"
    "⚡ LOW rx-usecs/tx-usecs = Lower latency (packets processed immediately)\n"
    "📈 HIGH rx-usecs/tx-usecs = Less CPU usage (fewer interrupts)\n"
    "🔄 Adaptive = NIC auto-adjusts based on traffic patterns"
)

RING_BUFFER_EXPLANATION = (
    "Ring buffers are the NIC's packet queues — a waiting area between "
    "the NIC hardware and the kernel.\n\n"
    "Small buffers = packets get dropped when traffic spikes.\n"
    "Large buffers = survives traffic bursts but adds queuing delay.\n\n"
    "⚡ LATENCY: Smaller is better (less queuing time)\n"
    "📈 THROUGHPUT: Larger prevents packet loss under load"
)

FLOW_CONTROL_EXPLANATION = (
    "Pause frames tell the other end to stop sending when your NIC "
    "is overwhelmed. Like saying 'hold on, I'm still processing'.\n\n"
    "⚡ LATENCY: OFF is better — pause frames add unpredictable delays\n"
    "📈 RELIABILITY: ON prevents packet loss at the cost of pauses"
)


# ─── Impact badge colors ────────────────────────────────────────────────────

IMPACT_COLORS = {
    "latency_bad":   ("#FF4444", "⚠ Adds latency"),
    "latency_slight": ("#E8A020", "~ Slight latency"),
    "good":          ("#33BB55", "✓ Recommended ON"),
    "neutral":       ("#5599DD", "— Neutral"),
}


# ─── Helper widgets ─────────────────────────────────────────────────────────

class InfoLabel(QLabel):
    """A styled explanation label with word wrap."""
    def __init__(self, text: str, parent=None):
        super().__init__(text, parent)
        self.setWordWrap(True)
        self.setStyleSheet(
            "QLabel { color: #D0D0D0; font-size: 12px; padding: 6px 10px; "
            "background: #181825; border: 1px solid #313244; border-radius: 4px; margin: 2px 0; }"
        )
        self.setTextFormat(Qt.TextFormat.RichText)


class ImpactBadge(QLabel):
    """Colored badge showing latency/performance impact."""
    def __init__(self, impact: str, parent=None):
        color, text = IMPACT_COLORS.get(impact, ("#5599DD", "— Info"))
        super().__init__(text, parent)
        self.setStyleSheet(
            f"QLabel {{ color: #FFFFFF; font-size: 11px; font-weight: bold; "
            f"padding: 2px 8px; background: {color}; border: 1px solid {color}; "
            f"border-radius: 3px; }}"
        )
        self.setFixedHeight(22)


class SectionHeader(QLabel):
    """Bold section header with optional description."""
    def __init__(self, title: str, desc: str = "", parent=None):
        text = f"<b>{title}</b>"
        if desc:
            text += f"<br><span style='color: #888; font-size: 12px;'>{desc}</span>"
        super().__init__(text, parent)
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setStyleSheet("QLabel { font-size: 14px; padding: 4px 0; }")


class ExplanationBox(QFrame):
    """A collapsible explanation panel."""
    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        self.label = QLabel(text)
        self.label.setWordWrap(True)
        self.label.setStyleSheet(
            "QLabel { color: #C0C0C0; font-size: 12px; line-height: 1.4; }"
        )
        layout.addWidget(self.label)
        self.setStyleSheet(
            "ExplanationBox { background: #252530; border: 1px solid #3A3A4A; "
            "border-radius: 6px; margin: 4px 0; }"
        )


# ─── Worker thread for background operations ────────────────────────────────

class WorkerThread(QThread):
    """Run operations in background to keep GUI responsive."""
    finished = pyqtSignal(object)
    error = pyqtSignal(str)

    def __init__(self, func, *args, **kwargs):
        super().__init__()
        self.func = func
        self.args = args
        self.kwargs = kwargs

    def run(self):
        try:
            result = self.func(*self.args, **self.kwargs)
            self.finished.emit(result)
        except Exception as e:
            self.error.emit(f"{e}\n{traceback.format_exc()}")


# ─── Main Window ────────────────────────────────────────────────────────────

class NetTuneWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("HazNet — Network Performance Tuner")
        self.setMinimumSize(1000, 700)
        self.current_iface = None
        self._workers = []  # prevent GC

        self._setup_ui()
        self._apply_theme()
        self._detect_interfaces()

    def _apply_theme(self):
        """Apply dark theme."""
        self.setStyleSheet("""
            QMainWindow { background: #1E1E2E; }
            QTabWidget::pane { border: 1px solid #3A3A4A; background: #1E1E2E; }
            QTabBar::tab {
                background: #2A2A3A; color: #CDD6F4; padding: 8px 16px;
                border: 1px solid #3A3A4A; border-bottom: none;
                border-top-left-radius: 6px; border-top-right-radius: 6px;
                margin-right: 2px; font-size: 13px;
            }
            QTabBar::tab:selected {
                background: #1E1E2E; color: #89B4FA;
                border-bottom: 2px solid #89B4FA;
            }
            QTabBar::tab:hover { background: #313244; }
            QGroupBox {
                color: #CDD6F4; border: 1px solid #3A3A4A;
                border-radius: 8px; margin-top: 12px; padding-top: 16px;
                font-weight: bold; font-size: 13px;
                background: #1E1E2E;
            }
            QGroupBox::title {
                subcontrol-origin: margin; left: 12px; padding: 0 6px;
                background: #1E1E2E;
            }
            QLabel { color: #CDD6F4; font-size: 13px; }
            QPushButton {
                background: #3A3A4A; color: #CDD6F4; border: 1px solid #4A4A5A;
                border-radius: 6px; padding: 6px 14px; font-size: 13px;
            }
            QPushButton:hover { background: #4A4A5A; border-color: #89B4FA; }
            QPushButton:pressed { background: #89B4FA; color: #1E1E2E; }
            QPushButton:disabled { background: #2A2A3A; color: #666; }
            QComboBox {
                background: #2A2A3A; color: #CDD6F4; border: 1px solid #4A4A5A;
                border-radius: 4px; padding: 4px 8px; font-size: 13px;
            }
            QComboBox:hover { border-color: #89B4FA; }
            QComboBox QAbstractItemView {
                background: #2A2A3A; color: #CDD6F4; selection-background-color: #89B4FA;
            }
            QSpinBox, QLineEdit {
                background: #2A2A3A; color: #CDD6F4; border: 1px solid #4A4A5A;
                border-radius: 4px; padding: 4px 8px; font-size: 13px;
            }
            QSpinBox:hover, QLineEdit:hover { border-color: #89B4FA; }
            QCheckBox { color: #CDD6F4; font-size: 13px; spacing: 6px; }
            QCheckBox::indicator {
                width: 18px; height: 18px; border-radius: 4px;
                border: 2px solid #4A4A5A; background: #2A2A3A;
            }
            QCheckBox::indicator:checked {
                background: #89B4FA; border-color: #89B4FA;
            }
            QCheckBox::indicator:hover { border-color: #89B4FA; }
            QTextEdit {
                background: #181825; color: #CDD6F4; border: 1px solid #3A3A4A;
                border-radius: 6px; font-family: monospace; font-size: 12px;
            }
            QScrollArea { border: none; background: #1E1E2E; }
            QScrollBar:vertical {
                background: #1E1E2E; width: 10px; border: none;
            }
            QScrollBar::handle:vertical {
                background: #3A3A4A; border-radius: 5px; min-height: 20px;
            }
            QScrollBar::handle:vertical:hover { background: #4A4A5A; }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
            QStatusBar { background: #181825; color: #A6ADC8; font-size: 12px; }
            QTableWidget {
                background: #1E1E2E; color: #CDD6F4; gridline-color: #3A3A4A;
                border: 1px solid #3A3A4A; font-size: 13px;
            }
            QTableWidget::item { padding: 4px; }
            QTableWidget::item:selected { background: #313244; }
            QHeaderView::section {
                background: #2A2A3A; color: #89B4FA; border: 1px solid #3A3A4A;
                padding: 4px; font-weight: bold;
            }
            QRadioButton { color: #CDD6F4; font-size: 13px; }
            QRadioButton::indicator {
                width: 16px; height: 16px;
                border: 2px solid #4A4A5A; border-radius: 9px;
                background: #2A2A3A;
            }
            QRadioButton::indicator:checked {
                background: #89B4FA; border-color: #89B4FA;
            }
        """)

    def _setup_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(8, 8, 8, 4)

        # Interface selector bar
        iface_bar = QHBoxLayout()
        iface_bar.addWidget(QLabel("Network Interface:"))
        self.iface_combo = QComboBox()
        self.iface_combo.setMinimumWidth(200)
        self.iface_combo.currentTextChanged.connect(self._on_iface_changed)
        iface_bar.addWidget(self.iface_combo)
        self.refresh_btn = QPushButton("↻ Refresh")
        self.refresh_btn.clicked.connect(self._detect_interfaces)
        iface_bar.addWidget(self.refresh_btn)
        self.iface_info_label = QLabel("")
        self.iface_info_label.setStyleSheet("color: #A6ADC8; font-size: 12px;")
        iface_bar.addWidget(self.iface_info_label, 1)
        main_layout.addLayout(iface_bar)

        # Tab widget
        self.tabs = QTabWidget()
        self.tabs.addTab(self._create_overview_tab(), "📊 Overview")
        self.tabs.addTab(self._create_offloads_tab(), "⚙ Offloads")
        self.tabs.addTab(self._create_coalescing_tab(), "⏱ Coalescing")
        self.tabs.addTab(self._create_ring_tab(), "💾 Ring Buffer")
        self.tabs.addTab(self._create_rps_xps_tab(), "🔀 RPS / XPS")
        self.tabs.addTab(self._create_rss_tab(), "📡 RSS")
        self.tabs.addTab(self._create_sysctl_tab(), "🔧 Sysctl")
        self.tabs.addTab(self._create_profiles_tab(), "📁 Profiles")
        self.tabs.addTab(self._create_boot_tab(), "🚀 Boot Service")
        self.tabs.addTab(self._create_benchmark_tab(), "📈 Benchmark")
        main_layout.addWidget(self.tabs)

        # Status bar
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_bar.showMessage("Ready — select a network interface to begin")

    # ─── Interface Detection ─────────────────────────────────────────────

    def _detect_interfaces(self):
        self.iface_combo.clear()
        ifaces = interface.get_active_interfaces()
        if ifaces:
            for iface_name in ifaces:
                info = interface.get_interface_summary(iface_name)
                label = f"{iface_name}"
                if info.get("ip"):
                    label += f"  ({info['ip']})"
                self.iface_combo.addItem(label, iface_name)
        else:
            self.iface_combo.addItem("No interfaces found")
        self._update_all_tabs()

    def _on_iface_changed(self):
        idx = self.iface_combo.currentIndex()
        if idx >= 0:
            self.current_iface = self.iface_combo.itemData(idx)
            if self.current_iface:
                info = interface.get_interface_summary(self.current_iface)
                details = []
                if info.get("speed"):
                    details.append(info["speed"])
                if info.get("driver"):
                    details.append(f"driver: {info['driver']}")
                if info.get("mac"):
                    details.append(info["mac"])
                self.iface_info_label.setText("  |  ".join(details))
                self._update_all_tabs()

    def _update_all_tabs(self):
        if not self.current_iface:
            return
        self._refresh_overview()
        self._refresh_offloads()
        self._refresh_coalescing()
        self._refresh_ring()
        self._refresh_rps_xps()
        self._refresh_rss()
        self._refresh_sysctl()
        self._refresh_profiles()
        self._refresh_boot()
        self.status_bar.showMessage(f"Loaded settings for {self.current_iface}")

    # ═══════════════════════════════════════════════════════════════════════
    #  OVERVIEW TAB
    # ═══════════════════════════════════════════════════════════════════════

    def _create_overview_tab(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        widget = QWidget()
        self.overview_layout = QVBoxLayout(widget)
        self.overview_layout.setSpacing(8)

        self.overview_text = QTextEdit()
        self.overview_text.setReadOnly(True)
        self.overview_text.setMinimumHeight(400)
        self.overview_layout.addWidget(self.overview_text)

        btn_row = QHBoxLayout()
        refresh_btn = QPushButton("↻ Refresh Overview")
        refresh_btn.clicked.connect(self._refresh_overview)
        btn_row.addWidget(refresh_btn)
        btn_row.addStretch()
        self.overview_layout.addLayout(btn_row)
        self.overview_layout.addStretch()

        scroll.setWidget(widget)
        return scroll

    def _refresh_overview(self):
        if not self.current_iface:
            return
        iface = self.current_iface
        lines = []

        lines.append(f"<h3 style='color: #89B4FA;'>Interface: {iface}</h3>")

        # Basic info
        info = interface.get_interface_info(iface)
        for k, v in info.items():
            lines.append(f"<b>{k}:</b> {v}")

        # Offloads summary
        lines.append("<br><h4 style='color: #F9E2AF;'>Offload Status</h4>")
        if ethtool_wrapper.ethtool_available():
            offloads = ethtool_wrapper.get_offloads(iface)
            for key in ["generic-receive-offload", "tcp-segmentation-offload",
                        "generic-segmentation-offload", "large-receive-offload",
                        "rx-checksumming", "tx-checksumming", "scatter-gather"]:
                if key in offloads:
                    state = offloads[key]
                    color = "#A6E3A1" if "on" in state else "#F38BA8"
                    expl = OFFLOAD_EXPLANATIONS.get(key, {})
                    name = expl.get("name", key)
                    lines.append(f"  <span style='color: {color};'>●</span> {name}: "
                                 f"<b style='color: {color};'>{state}</b>")

        # RPS/XPS
        lines.append("<br><h4 style='color: #F9E2AF;'>Packet Steering</h4>")
        rps = irq_manager.get_rps_cpus(iface)
        for q, mask in sorted(rps.items()):
            cpus = irq_manager.mask_to_cpu_list(mask)
            cpu_str = ",".join(str(c) for c in cpus) if cpus else "none"
            lines.append(f"  RPS {q}: CPUs [{cpu_str}]")

        xps = irq_manager.get_xps_cpus(iface)
        for q, mask in sorted(xps.items()):
            cpus = irq_manager.mask_to_cpu_list(mask)
            cpu_str = ",".join(str(c) for c in cpus) if cpus else "none"
            lines.append(f"  XPS {q}: CPUs [{cpu_str}]")

        # RSS
        lines.append("<br><h4 style='color: #F9E2AF;'>Hardware RSS</h4>")
        rss = ethtool_wrapper.get_rss_indirection(iface)
        if rss.get("supported"):
            active_funcs = [f for f, on in rss.get("hash_funcs", {}).items() if on]
            lines.append(f"  Queues: <b>{rss['num_queues']}</b>  |  "
                         f"Hash: <b>{', '.join(active_funcs) or 'unknown'}</b>  |  "
                         f"Table: <b>{len(rss['table'])} entries</b>")
        else:
            lines.append("  <span style='color: #F38BA8;'>RSS not supported</span>")

        # Sysctl highlights
        lines.append("<br><h4 style='color: #F9E2AF;'>Key Sysctl Values</h4>")
        for key in ["net.core.busy_poll", "net.core.busy_read",
                     "net.core.rmem_max", "net.core.wmem_max"]:
            val = sysctl_manager.sysctl_read(key)
            lines.append(f"  {key} = <b>{val}</b>")

        cc = sysctl_manager.get_current_congestion_control()
        lines.append(f"  Congestion control: <b>{cc}</b>")
        qdisc = sysctl_manager.get_default_qdisc()
        lines.append(f"  Default qdisc: <b>{qdisc}</b>")

        # CPU topology
        topo = irq_manager.get_smt_topology()
        num_phys = len(topo)
        num_total = irq_manager.get_cpu_count()
        has_smt = any(len(s) > 1 for s in topo.values())
        lines.append(f"<br><h4 style='color: #F9E2AF;'>CPU Topology</h4>")
        lines.append(f"  {num_phys} physical cores, {num_total} threads"
                      f"{' (SMT/HT enabled)' if has_smt else ''}")
        if has_smt:
            pairs = [f"  Core {i}: CPUs {','.join(str(c) for c in s)}"
                     for i, s in topo.items()]
            for p in pairs:
                lines.append(p)

        self.overview_text.setHtml("<br>".join(lines))

    # ═══════════════════════════════════════════════════════════════════════
    #  OFFLOADS TAB
    # ═══════════════════════════════════════════════════════════════════════

    def _create_offloads_tab(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setSpacing(6)

        layout.addWidget(ExplanationBox(
            "Offloads let the NIC hardware do work instead of the CPU. Some add latency "
            "(packet batching), some are free performance (checksums). Each setting below "
            "explains the trade-off."
        ))

        self.offload_widgets = {}
        self.offloads_layout = layout

        # Will be populated by refresh
        self.offloads_container = QVBoxLayout()
        layout.addLayout(self.offloads_container)

        # Buttons
        btn_row = QHBoxLayout()
        refresh_btn = QPushButton("↻ Refresh")
        refresh_btn.clicked.connect(self._refresh_offloads)
        btn_row.addWidget(refresh_btn)
        low_lat_btn = QPushButton("⚡ Low Latency Preset")
        low_lat_btn.setToolTip("GRO/LRO/TSO/GSO off, checksums on")
        low_lat_btn.clicked.connect(lambda: self._apply_offload_preset("low_latency"))
        btn_row.addWidget(low_lat_btn)
        perf_btn = QPushButton("📈 Throughput Preset")
        perf_btn.setToolTip("Everything on for max throughput")
        perf_btn.clicked.connect(lambda: self._apply_offload_preset("throughput"))
        btn_row.addWidget(perf_btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)
        layout.addStretch()

        scroll.setWidget(widget)
        return scroll

    def _refresh_offloads(self):
        if not self.current_iface or not ethtool_wrapper.ethtool_available():
            return

        # Clear existing
        while self.offloads_container.count():
            item = self.offloads_container.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        self.offload_widgets = {}
        offloads = ethtool_wrapper.get_offloads(self.current_iface)

        # Show key offloads with explanations
        for ethtool_key, expl in OFFLOAD_EXPLANATIONS.items():
            state = offloads.get(ethtool_key)
            if state is None:
                continue

            group = QGroupBox(expl["name"])
            glayout = QVBoxLayout(group)
            glayout.setSpacing(4)

            # What it does
            what_label = InfoLabel(f"<b>What:</b> {expl['what']}")
            glayout.addWidget(what_label)

            # Impact row
            impact_row = QHBoxLayout()
            impact_row.addWidget(ImpactBadge(expl["impact"]))
            lat_label = QLabel(f"⚡ {expl['latency']}")
            lat_label.setStyleSheet("color: #E8A735; font-size: 12px; font-weight: bold;")
            lat_label.setWordWrap(True)
            impact_row.addWidget(lat_label, 1)
            glayout.addLayout(impact_row)

            # Recommendation
            rec_label = QLabel(f"💡 {expl['recommendation']}")
            rec_label.setStyleSheet("color: #2DC4A0; font-size: 12px; font-weight: bold;")
            rec_label.setWordWrap(True)
            glayout.addWidget(rec_label)

            # Toggle row
            toggle_row = QHBoxLayout()
            is_on = ethtool_wrapper.is_feature_on(state)
            is_fixed = ethtool_wrapper.is_feature_fixed(state)

            status_label = QLabel(f"Current: <b>{'ON' if is_on else 'OFF'}</b>")
            color = "#A6E3A1" if is_on else "#F38BA8"
            status_label.setStyleSheet(f"color: {color}; font-size: 13px;")
            toggle_row.addWidget(status_label)

            if is_fixed:
                fixed_label = QLabel("[fixed — cannot change]")
                fixed_label.setStyleSheet("color: #666; font-size: 12px;")
                toggle_row.addWidget(fixed_label)
            else:
                toggle_btn = QPushButton("Turn ON" if not is_on else "Turn OFF")
                toggle_btn.setFixedWidth(100)
                if is_on:
                    toggle_btn.setStyleSheet(
                        "QPushButton { background: #F38BA8; color: #1E1E2E; }"
                        "QPushButton:hover { background: #EBA0AC; }"
                    )
                else:
                    toggle_btn.setStyleSheet(
                        "QPushButton { background: #A6E3A1; color: #1E1E2E; }"
                        "QPushButton:hover { background: #B5EAB1; }"
                    )
                toggle_btn.clicked.connect(
                    lambda checked, k=ethtool_key, on=is_on: self._toggle_offload(k, on)
                )
                toggle_row.addWidget(toggle_btn)

            toggle_row.addStretch()
            glayout.addLayout(toggle_row)

            self.offload_widgets[ethtool_key] = group
            self.offloads_container.addWidget(group)

    def _toggle_offload(self, feature_key: str, currently_on: bool):
        new_state = "off" if currently_on else "on"
        ok, msg = ethtool_wrapper.set_offload(self.current_iface, feature_key, new_state)
        if ok:
            self.status_bar.showMessage(f"{feature_key}: {new_state}")
            profile_manager.log_action("OFFLOAD", f"{feature_key} -> {new_state}")
            self._refresh_offloads()
            self._refresh_overview()
        else:
            QMessageBox.warning(self, "Offload Error", msg)

    def _apply_offload_preset(self, preset: str):
        if not self.current_iface:
            return
        settings = {}
        if preset == "low_latency":
            settings = {
                "generic-receive-offload": "off",
                "large-receive-offload": "off",
                "tcp-segmentation-offload": "off",
                "generic-segmentation-offload": "off",
                "rx-checksumming": "on",
                "tx-checksumming": "on",
                "scatter-gather": "on",
            }
            desc = "Low Latency (GRO/LRO/TSO/GSO off, checksums on)"
        else:
            settings = {
                "generic-receive-offload": "on",
                "large-receive-offload": "on",
                "tcp-segmentation-offload": "on",
                "generic-segmentation-offload": "on",
                "rx-checksumming": "on",
                "tx-checksumming": "on",
                "scatter-gather": "on",
            }
            desc = "Throughput (all offloads on)"

        reply = QMessageBox.question(
            self, "Apply Preset",
            f"Apply {desc} preset?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        results = ethtool_wrapper.set_multiple_offloads(self.current_iface, settings)
        errors = [msg for _, ok, msg in results if not ok]
        if errors:
            QMessageBox.warning(self, "Preset Errors", "\n".join(errors))
        else:
            self.status_bar.showMessage(f"Applied {desc}")
        profile_manager.log_action("OFFLOAD_PRESET", desc)
        self._refresh_offloads()
        self._refresh_overview()

    # ═══════════════════════════════════════════════════════════════════════
    #  COALESCING TAB
    # ═══════════════════════════════════════════════════════════════════════

    def _create_coalescing_tab(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        widget = QWidget()
        layout = QVBoxLayout(widget)

        layout.addWidget(ExplanationBox(COALESCING_EXPLANATION))

        self.coal_group = QGroupBox("Interrupt Coalescing")
        self.coal_layout = QFormLayout(self.coal_group)
        self.coal_widgets = {}
        layout.addWidget(self.coal_group)

        btn_row = QHBoxLayout()
        apply_btn = QPushButton("✓ Apply Changes")
        apply_btn.clicked.connect(self._apply_coalescing)
        btn_row.addWidget(apply_btn)
        refresh_btn = QPushButton("↻ Refresh")
        refresh_btn.clicked.connect(self._refresh_coalescing)
        btn_row.addWidget(refresh_btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)
        layout.addStretch()

        scroll.setWidget(widget)
        return scroll

    def _refresh_coalescing(self):
        if not self.current_iface or not ethtool_wrapper.ethtool_available():
            return

        # Clear existing
        while self.coal_layout.count():
            self.coal_layout.removeRow(0)
        self.coal_widgets = {}

        coal = ethtool_wrapper.get_coalescing(self.current_iface)
        if not coal:
            self.coal_layout.addRow(QLabel("Coalescing not supported on this NIC"))
            return

        key_explanations = {
            "rx-usecs": ("RX Interrupt Delay (µs)",
                         "How long the NIC waits before telling the CPU about received packets. "
                         "Lower = faster response. Higher = fewer interrupts."),
            "tx-usecs": ("TX Interrupt Delay (µs)",
                         "How long the NIC waits before confirming sent packets. "
                         "Lower = faster send confirmation."),
            "rx-frames": ("RX Frame Count",
                          "How many received packets to batch before interrupting. "
                          "Lower = more responsive."),
            "tx-frames": ("TX Frame Count",
                          "How many sent packets to batch before interrupt."),
            "adaptive-rx": ("Adaptive RX",
                            "Let the NIC auto-tune RX coalescing based on traffic."),
            "adaptive-tx": ("Adaptive TX",
                            "Let the NIC auto-tune TX coalescing based on traffic."),
        }

        # Only show known ethtool -C parameters, skip headers and n/a values
        VALID_COAL_KEYS = {
            "rx-usecs", "tx-usecs", "rx-frames", "tx-frames",
            "rx-usecs-irq", "tx-usecs-irq", "rx-frames-irq", "tx-frames-irq",
            "rx-usecs-low", "tx-usecs-low", "rx-usecs-high", "tx-usecs-high",
            "rx-frame-low", "tx-frame-low", "rx-frame-high", "tx-frame-high",
            "stats-block-usecs", "sample-interval", "pkt-rate-low", "pkt-rate-high",
            "tx-aggr-max-bytes", "tx-aggr-max-frames", "tx-aggr-time-usecs",
        }
        # Map display names from ethtool -c output to ethtool -C parameter names
        ADAPTIVE_MAP = {
            "Adaptive RX": "adaptive-rx",
            "Adaptive TX": "adaptive-tx",
        }

        for key, value in sorted(coal.items()):
            if key.startswith("_"):
                continue
            if value == "n/a" or value == "":
                continue

            # Handle Adaptive RX/TX (displayed differently than the -C param name)
            if key in ADAPTIVE_MAP:
                param_key = ADAPTIVE_MAP[key]
                name, tooltip = key_explanations.get(param_key, (key, ""))
                cb = QCheckBox()
                cb.setChecked(str(value).lower() in ("on", "true", "1"))
                self.coal_widgets[param_key] = cb
                row = QHBoxLayout()
                row.addWidget(cb)
                if tooltip:
                    info = QLabel(f"  ({tooltip})")
                    info.setStyleSheet("color: #888; font-size: 11px;")
                    info.setWordWrap(True)
                    row.addWidget(info, 1)
                label = QLabel(name)
                if tooltip:
                    label.setToolTip(tooltip)
                self.coal_layout.addRow(label, row)
            elif key in VALID_COAL_KEYS:
                name, tooltip = key_explanations.get(key, (key, ""))
                label = QLabel(name)
                if tooltip:
                    label.setToolTip(tooltip)
                spin = QSpinBox()
                spin.setRange(0, 100000)
                try:
                    spin.setValue(int(value))
                except (ValueError, TypeError):
                    continue  # skip non-numeric values
                self.coal_widgets[key] = spin
                row = QHBoxLayout()
                row.addWidget(spin)
                if tooltip:
                    info = QLabel(f"  {tooltip}")
                    info.setStyleSheet("color: #888; font-size: 11px;")
                    info.setWordWrap(True)
                    row.addWidget(info, 1)
                self.coal_layout.addRow(label, row)

    def _apply_coalescing(self):
        if not self.current_iface or not self.coal_widgets:
            return

        # Collect current vs original values, only send changed ones
        kwargs = {}
        for key, widget in self.coal_widgets.items():
            if isinstance(widget, QCheckBox):
                kwargs[key] = "on" if widget.isChecked() else "off"
            elif isinstance(widget, QSpinBox):
                kwargs[key] = widget.value()

        if not kwargs:
            return

        # Apply each param individually so one failure doesn't block others
        applied = []
        errors = []
        for key, val in kwargs.items():
            ok, msg = ethtool_wrapper.set_coalescing(self.current_iface, **{key: val})
            if ok:
                applied.append(key)
            else:
                errors.append(f"{key}: {msg}")

        if errors and applied:
            QMessageBox.warning(
                self, "Coalescing Partial",
                f"Applied: {', '.join(applied)}\n\nFailed:\n" + "\n".join(errors)
            )
        elif errors:
            QMessageBox.warning(self, "Coalescing Error", "\n".join(errors))
        else:
            self.status_bar.showMessage(f"Coalescing applied: {', '.join(applied)}")

        profile_manager.log_action("COALESCING", str({k: kwargs[k] for k in applied}))
        self._refresh_coalescing()

    # ═══════════════════════════════════════════════════════════════════════
    #  RING BUFFER TAB
    # ═══════════════════════════════════════════════════════════════════════

    def _create_ring_tab(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        widget = QWidget()
        layout = QVBoxLayout(widget)

        layout.addWidget(ExplanationBox(RING_BUFFER_EXPLANATION))

        self.ring_group = QGroupBox("Ring Buffer Sizes")
        self.ring_layout = QFormLayout(self.ring_group)
        self.ring_widgets = {}
        layout.addWidget(self.ring_group)

        # Flow control
        layout.addWidget(ExplanationBox(FLOW_CONTROL_EXPLANATION))
        self.pause_group = QGroupBox("Flow Control (Pause Frames)")
        self.pause_layout = QFormLayout(self.pause_group)
        self.pause_widgets = {}
        layout.addWidget(self.pause_group)

        btn_row = QHBoxLayout()
        apply_ring_btn = QPushButton("✓ Apply Ring Changes")
        apply_ring_btn.clicked.connect(self._apply_ring)
        btn_row.addWidget(apply_ring_btn)
        apply_pause_btn = QPushButton("✓ Apply Flow Control")
        apply_pause_btn.clicked.connect(self._apply_pause)
        btn_row.addWidget(apply_pause_btn)
        refresh_btn = QPushButton("↻ Refresh")
        refresh_btn.clicked.connect(self._refresh_ring)
        btn_row.addWidget(refresh_btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)
        layout.addStretch()

        scroll.setWidget(widget)
        return scroll

    def _refresh_ring(self):
        if not self.current_iface or not ethtool_wrapper.ethtool_available():
            return

        # Ring buffers
        while self.ring_layout.count():
            self.ring_layout.removeRow(0)
        self.ring_widgets = {}

        ring = ethtool_wrapper.get_ring_buffer(self.current_iface)
        if ring and ring.get("_supported"):
            maxes = ring.get("max", {})
            current = ring.get("current", {})
            # ethtool returns uppercase keys: "RX", "TX", "RX Mini", "RX Jumbo"
            key_map = [
                ("RX", "rx", "Receive ring — incoming packet buffer"),
                ("TX", "tx", "Transmit ring — outgoing packet buffer"),
                ("RX Mini", "rx-mini", "Mini receive ring (rarely used)"),
                ("RX Jumbo", "rx-jumbo", "Jumbo frame receive ring"),
            ]
            for ethtool_key, param_key, description in key_map:
                max_val = maxes.get(ethtool_key, 0)
                cur_val = current.get(ethtool_key, 0)
                # Skip n/a or zero entries
                if not isinstance(max_val, int) or not isinstance(cur_val, int):
                    continue
                if max_val == 0 and cur_val == 0:
                    continue

                label = QLabel(f"{ethtool_key} (max: {max_val})")
                spin = QSpinBox()
                spin.setRange(0, max_val if max_val else 99999)
                spin.setValue(cur_val)
                self.ring_widgets[param_key] = spin

                row = QHBoxLayout()
                row.addWidget(spin)
                pct = (cur_val / max_val * 100) if max_val else 0
                pct_color = "#A6E3A1" if pct < 50 else ("#F9E2AF" if pct < 80 else "#F38BA8")
                info = QLabel(f"  Using {pct:.0f}% of max  —  {description}")
                info.setStyleSheet(f"color: {pct_color}; font-size: 11px;")
                info.setWordWrap(True)
                row.addWidget(info, 1)
                self.ring_layout.addRow(label, row)

            if not self.ring_widgets:
                self.ring_layout.addRow(QLabel("No adjustable ring buffers found"))
        else:
            err = ring.get("_error", "Not supported") if ring else "Not available"
            self.ring_layout.addRow(QLabel(f"Ring buffer info not available: {err}"))

        # Pause/flow control
        while self.pause_layout.count():
            self.pause_layout.removeRow(0)
        self.pause_widgets = {}

        pause = ethtool_wrapper.get_pause(self.current_iface)
        if pause and pause.get("_supported"):
            # ethtool returns: "Autonegotiate", "RX", "TX" (uppercase)
            pause_map = [
                ("Autonegotiate", "autoneg",
                 "Auto-negotiate pause settings with link partner"),
                ("RX", "rx",
                 "Accept pause frames from other end (they tell us to slow down).\n"
                 "⚡ Adds latency — pauses are unpredictable delays."),
                ("TX", "tx",
                 "Send pause frames to other end (we tell them to slow down).\n"
                 "⚡ Adds latency — can stall the remote end."),
            ]
            for ethtool_key, param_key, description in pause_map:
                val = pause.get(ethtool_key)
                if val is None:
                    continue
                label = QLabel(f"Pause {ethtool_key}")
                cb = QCheckBox()
                cb.setChecked(str(val).lower() in ("on", "true", "1"))
                self.pause_widgets[param_key] = cb

                row = QHBoxLayout()
                row.addWidget(cb)
                info = QLabel(f"  {description}")
                info.setStyleSheet("color: #B0B0B0; font-size: 11px;")
                info.setWordWrap(True)
                row.addWidget(info, 1)
                self.pause_layout.addRow(label, row)
        else:
            self.pause_layout.addRow(QLabel("Pause/flow control not supported"))

    def _apply_ring(self):
        if not self.current_iface or not self.ring_widgets:
            return
        kwargs = {k: w.value() for k, w in self.ring_widgets.items()}
        ok, msg = ethtool_wrapper.set_ring_buffer(self.current_iface, **kwargs)
        if ok:
            self.status_bar.showMessage("Ring buffer sizes applied")
            profile_manager.log_action("RING_BUFFER", str(kwargs))
        else:
            QMessageBox.warning(self, "Ring Buffer Error", msg)
        self._refresh_ring()

    def _apply_pause(self):
        if not self.current_iface or not self.pause_widgets:
            return
        kwargs = {k: "on" if w.isChecked() else "off" for k, w in self.pause_widgets.items()}
        ok, msg = ethtool_wrapper.set_pause(self.current_iface, **kwargs)
        if ok:
            self.status_bar.showMessage("Flow control applied")
            profile_manager.log_action("PAUSE", str(kwargs))
        else:
            QMessageBox.warning(self, "Flow Control Error", msg)
        self._refresh_ring()

    # ═══════════════════════════════════════════════════════════════════════
    #  RPS / XPS TAB
    # ═══════════════════════════════════════════════════════════════════════

    def _create_rps_xps_tab(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        widget = QWidget()
        layout = QVBoxLayout(widget)

        # RPS section
        layout.addWidget(ExplanationBox(RPS_EXPLANATION))
        self.rps_group = QGroupBox("RPS — Receive Packet Steering")
        self.rps_layout = QVBoxLayout(self.rps_group)
        layout.addWidget(self.rps_group)

        rps_btn_row = QHBoxLayout()
        self.rps_mode_combo = QComboBox()
        self.rps_mode_combo.addItems([
            "Physical cores only (lowest latency)",
            "Core pairs (physical + SMT sibling)",
            "All CPUs (max throughput)",
            "⛔ Disabled (off — let NIC driver decide)",
        ])
        rps_btn_row.addWidget(QLabel("Quick set:"))
        rps_btn_row.addWidget(self.rps_mode_combo)
        rps_apply = QPushButton("Apply RPS Mode")
        rps_apply.clicked.connect(self._apply_rps_mode)
        rps_btn_row.addWidget(rps_apply)
        rps_btn_row.addStretch()
        layout.addLayout(rps_btn_row)

        # XPS section
        layout.addWidget(ExplanationBox(XPS_EXPLANATION))
        self.xps_group = QGroupBox("XPS — Transmit Packet Steering")
        self.xps_layout = QVBoxLayout(self.xps_group)
        layout.addWidget(self.xps_group)

        xps_btn_row = QHBoxLayout()
        self.xps_mode_combo = QComboBox()
        self.xps_mode_combo.addItems([
            "🏎️ Perfect Locality (match RX IRQ → same CPU)",
            "Physical cores only (lowest latency)",
            "Core pairs (physical + SMT sibling)",
            "All CPUs (max throughput)",
            "⛔ Disabled (off — let NIC driver decide)",
        ])
        xps_btn_row.addWidget(QLabel("Quick set:"))
        xps_btn_row.addWidget(self.xps_mode_combo)
        xps_apply = QPushButton("Apply XPS Mode")
        xps_apply.clicked.connect(self._apply_xps_mode)
        xps_btn_row.addWidget(xps_apply)
        xps_btn_row.addStretch()
        layout.addLayout(xps_btn_row)

        # Refresh
        refresh_btn = QPushButton("↻ Refresh RPS/XPS")
        refresh_btn.clicked.connect(self._refresh_rps_xps)
        layout.addWidget(refresh_btn)

        layout.addStretch()
        scroll.setWidget(widget)
        return scroll

    def _refresh_rps_xps(self):
        if not self.current_iface:
            return

        topo = irq_manager.get_smt_topology()
        num_cpus = irq_manager.get_cpu_count()
        has_smt = any(len(s) > 1 for s in topo.values())

        # Disable SMT option if no SMT
        self.rps_mode_combo.model().item(1).setEnabled(has_smt)
        self.xps_mode_combo.model().item(2).setEnabled(has_smt)  # index 2 = "Core pairs" (after Perfect Locality at 0)

        # RPS grid
        self._populate_steering_grid(
            self.rps_layout,
            irq_manager.get_rps_cpus(self.current_iface),
            num_cpus, topo, "RX"
        )

        # XPS grid
        self._populate_steering_grid(
            self.xps_layout,
            irq_manager.get_xps_cpus(self.current_iface),
            num_cpus, topo, "TX"
        )

    def _populate_steering_grid(self, layout: QVBoxLayout, queue_data: dict,
                                 num_cpus: int, topo: dict, direction: str):
        """Create a visual grid showing which CPUs are assigned to which queues."""
        # Clear existing
        while layout.count():
            item = layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                self._clear_layout(item.layout())

        if not queue_data:
            layout.addWidget(QLabel(f"No {direction} queues found"))
            return

        queues = sorted(queue_data.keys())
        physical_cores = irq_manager.get_physical_cores()

        # Grid: rows = queues, cols = CPUs
        grid = QGridLayout()
        grid.setSpacing(2)

        # Header row: CPU numbers
        for cpu in range(num_cpus):
            lbl = QLabel(str(cpu))
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setFixedSize(28, 20)
            is_physical = cpu in physical_cores
            lbl.setStyleSheet(
                f"font-size: 10px; font-weight: {'bold' if is_physical else 'normal'}; "
                f"color: {'#89B4FA' if is_physical else '#666'};"
            )
            lbl.setToolTip(f"CPU {cpu} — {'physical core' if is_physical else 'SMT thread'}")
            grid.addWidget(lbl, 0, cpu + 1)

        # Queue rows
        for row_idx, q in enumerate(queues):
            # Queue label
            qlbl = QLabel(q)
            qlbl.setStyleSheet("font-size: 11px; font-weight: bold; color: #F9E2AF;")
            grid.addWidget(qlbl, row_idx + 1, 0)

            mask = queue_data[q]
            assigned_cpus = set(irq_manager.mask_to_cpu_list(mask))

            for cpu in range(num_cpus):
                cell = QLabel("✓" if cpu in assigned_cpus else "·")
                cell.setAlignment(Qt.AlignmentFlag.AlignCenter)
                cell.setFixedSize(28, 20)
                if cpu in assigned_cpus:
                    cell.setStyleSheet(
                        "background: #A6E3A1; color: #1E1E2E; border-radius: 3px; "
                        "font-weight: bold; font-size: 11px;"
                    )
                else:
                    cell.setStyleSheet(
                        "color: #444; font-size: 11px;"
                    )
                grid.addWidget(cell, row_idx + 1, cpu + 1)

        grid_widget = QWidget()
        grid_widget.setLayout(grid)
        layout.addWidget(grid_widget)

        # Legend
        legend = QLabel(
            "<span style='color: #89B4FA; font-weight: bold;'>Bold #</span> = physical core  "
            "<span style='color: #666;'>Regular #</span> = SMT thread  "
            "<span style='background: #A6E3A1; color: #1E1E2E; padding: 1px 4px; "
            "border-radius: 2px;'>✓</span> = assigned"
        )
        legend.setTextFormat(Qt.TextFormat.RichText)
        legend.setStyleSheet("font-size: 11px; padding: 4px;")
        layout.addWidget(legend)

    def _apply_rps_mode(self):
        self._apply_steering_mode("rps", self.rps_mode_combo.currentIndex())

    def _apply_xps_mode(self):
        self._apply_steering_mode("xps", self.xps_mode_combo.currentIndex())

    def _apply_steering_mode(self, steering: str, mode_idx: int):
        if not self.current_iface:
            return

        topo = irq_manager.get_smt_topology()
        physical_cores = irq_manager.get_physical_cores()
        isolated = set(irq_manager.get_isolated_cpus())
        non_iso = irq_manager.get_non_isolated_cpus()
        num_cpus = irq_manager.get_cpu_count()

        # XPS has an extra mode at index 0 (Perfect Locality)
        # Remap XPS indices: 0=PerfectLocality, 1=Physical, 2=Pairs, 3=All, 4=Disabled
        # RPS indices remain: 0=Physical, 1=Pairs, 2=All, 3=Disabled
        if steering == "xps" and mode_idx == 0:
            # Perfect Locality: match each TX queue to the IRQ's CPU
            errors = irq_manager.set_xps_perfect_locality(self.current_iface)
            mode_name = "perfect locality (IRQ-matched)"
            if errors:
                QMessageBox.warning(self, "XPS Error", "\n".join(errors))
            else:
                self.status_bar.showMessage(f"XPS set: {mode_name}")
                profile_manager.log_action(
                    "XPS_SET", f"{self.current_iface} mode={mode_name}"
                )
            self._refresh_rps_xps()
            self._refresh_overview()
            return

        # For XPS, shift mode_idx down by 1 to normalise with RPS
        effective_idx = mode_idx - 1 if steering == "xps" else mode_idx

        if steering == "rps":
            queues_data = irq_manager.get_rps_cpus(self.current_iface)
        else:
            queues_data = irq_manager.get_xps_cpus(self.current_iface)

        queues = sorted(queues_data.keys())
        errors = []

        if effective_idx == 0:  # Physical cores only
            usable = [c for c in physical_cores if c not in isolated] or physical_cores
            for i, q in enumerate(queues):
                cpu = usable[i % len(usable)]
                mask = irq_manager.cpu_list_to_mask([cpu])
                if steering == "rps":
                    ok, msg = irq_manager.set_rps_cpus(self.current_iface, q, mask)
                else:
                    ok, msg = irq_manager.set_xps_cpus(self.current_iface, q, mask)
                if not ok:
                    errors.append(msg)

        elif effective_idx == 1:  # Core pairs
            usable_pairs = [s for s in topo.values() if s[0] not in isolated]
            if not usable_pairs:
                usable_pairs = list(topo.values())
            for i, q in enumerate(queues):
                pair = usable_pairs[i % len(usable_pairs)]
                mask = irq_manager.cpu_list_to_mask(pair)
                if steering == "rps":
                    ok, msg = irq_manager.set_rps_cpus(self.current_iface, q, mask)
                else:
                    ok, msg = irq_manager.set_xps_cpus(self.current_iface, q, mask)
                if not ok:
                    errors.append(msg)

        elif effective_idx == 2:  # All CPUs
            cpus = non_iso or list(range(num_cpus))
            mask = irq_manager.cpu_list_to_mask(cpus)
            for q in queues:
                if steering == "rps":
                    ok, msg = irq_manager.set_rps_cpus(self.current_iface, q, mask)
                else:
                    ok, msg = irq_manager.set_xps_cpus(self.current_iface, q, mask)
                if not ok:
                    errors.append(msg)

        elif effective_idx == 3:  # Disabled
            for q in queues:
                if steering == "rps":
                    ok, msg = irq_manager.set_rps_cpus(self.current_iface, q, "0")
                else:
                    ok, msg = irq_manager.set_xps_cpus(self.current_iface, q, "0")
                if not ok:
                    errors.append(msg)

        mode_names = ["physical cores only", "core pairs", "all CPUs", "disabled (off)"]
        if errors:
            QMessageBox.warning(self, f"{steering.upper()} Error", "\n".join(errors))
        else:
            self.status_bar.showMessage(
                f"{steering.upper()} set: {mode_names[effective_idx]}"
            )
            profile_manager.log_action(
                f"{steering.upper()}_SET",
                f"{self.current_iface} mode={mode_names[effective_idx]}"
            )

        self._refresh_rps_xps()
        self._refresh_overview()

    # ═══════════════════════════════════════════════════════════════════════
    #  RSS TAB (Hardware Receive Side Scaling)
    # ═══════════════════════════════════════════════════════════════════════

    def _create_rss_tab(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        widget = QWidget()
        layout = QVBoxLayout(widget)

        layout.addWidget(ExplanationBox(
            "RSS (Receive Side Scaling) is HARDWARE-level packet distribution — "
            "your NIC's built-in traffic splitter. Unlike RPS (software), RSS happens "
            "on the NIC chip itself with zero CPU overhead.\n\n"
            "The NIC hashes each packet's flow info (IPs + ports) and uses an "
            "indirection table to decide which RX queue gets it. Each queue has its "
            "own IRQ → CPU, so this controls which core processes each connection.\n\n"
            "⚡ This is the RIGHT way to distribute network load for gaming — "
            "hardware RSS + IRQ affinity pinning, NO software RPS needed.\n\n"
            "🎮 GAMING TIP: If your NIC has 8 queues, using all 8 with equal "
            "distribution and IRQ affinity pinning is optimal. Software RPS on top "
            "of this adds overhead and cache thrashing."
        ))

        # Status summary
        self.rss_status_group = QGroupBox("RSS Status")
        self.rss_status_layout = QVBoxLayout(self.rss_status_group)
        self.rss_status_label = QTextEdit()
        self.rss_status_label.setReadOnly(True)
        self.rss_status_label.setMaximumHeight(120)
        self.rss_status_layout.addWidget(self.rss_status_label)
        layout.addWidget(self.rss_status_group)

        # Hash Function
        hash_group = QGroupBox("Hash Function")
        hash_layout = QVBoxLayout(hash_group)
        hash_layout.addWidget(InfoLabel(
            "<b>What:</b> The algorithm the NIC uses to hash packets into queues.<br>"
            "<b>Toeplitz:</b> Standard, good distribution, most compatible. "
            "<span style='color: #A6E3A1;'>✓ Recommended</span><br>"
            "<b>XOR:</b> Simpler/faster hash but less even distribution.<br>"
            "<b>CRC32:</b> Better distribution than XOR, slightly more CPU on NIC."
        ))
        hash_row = QHBoxLayout()
        self.rss_hash_combo = QComboBox()
        self.rss_hash_combo.addItems(["toeplitz", "xor", "crc32"])
        hash_row.addWidget(QLabel("Algorithm:"))
        hash_row.addWidget(self.rss_hash_combo)
        hash_apply = QPushButton("Apply")
        hash_apply.clicked.connect(self._apply_rss_hash_func)
        hash_row.addWidget(hash_apply)
        hash_row.addStretch()
        hash_layout.addLayout(hash_row)
        layout.addWidget(hash_group)

        # Queue Distribution
        dist_group = QGroupBox("Queue Distribution")
        dist_layout = QVBoxLayout(dist_group)
        dist_layout.addWidget(InfoLabel(
            "<b>What:</b> How many RX queues the indirection table spreads traffic across.<br>"
            "<b>More queues</b> = load spread across more cores = better for throughput.<br>"
            "<b>Fewer queues</b> = traffic concentrated on fewer cores = can reduce latency "
            "for single-connection workloads (gaming).\n\n"
            "<b>⚡ GAMING:</b> Using all queues (8) with IRQ pinning is usually best. "
            "Reducing to 4 can help if you want to keep network off your game's cores.<br>"
            "<b>💡 Weight mode:</b> Give more traffic to specific queues "
            "(e.g., give queue 0 more weight if your game server hits that flow)."
        ))

        equal_row = QHBoxLayout()
        equal_row.addWidget(QLabel("Equal across N queues:"))
        self.rss_equal_spin = QSpinBox()
        self.rss_equal_spin.setMinimum(1)
        self.rss_equal_spin.setMaximum(32)
        self.rss_equal_spin.setValue(8)
        equal_row.addWidget(self.rss_equal_spin)
        equal_apply = QPushButton("Apply Equal")
        equal_apply.clicked.connect(self._apply_rss_equal)
        equal_row.addWidget(equal_apply)
        equal_row.addStretch()
        dist_layout.addLayout(equal_row)

        # Weight-based distribution
        weight_row = QHBoxLayout()
        weight_row.addWidget(QLabel("Queue weights:"))
        self.rss_weight_edit = QLineEdit()
        self.rss_weight_edit.setPlaceholderText("e.g. 1 1 1 1 1 1 1 1 (one per queue)")
        self.rss_weight_edit.setMinimumWidth(250)
        weight_row.addWidget(self.rss_weight_edit)
        weight_apply = QPushButton("Apply Weights")
        weight_apply.clicked.connect(self._apply_rss_weights)
        weight_row.addWidget(weight_apply)
        weight_row.addStretch()
        dist_layout.addLayout(weight_row)

        layout.addWidget(dist_group)

        # Indirection Table visualization
        self.rss_table_group = QGroupBox("Indirection Table")
        self.rss_table_layout = QVBoxLayout(self.rss_table_group)
        self.rss_table_layout.addWidget(InfoLabel(
            "<b>What:</b> This table maps hash buckets → RX queues. "
            "Each incoming packet is hashed and the hash value indexes into this table "
            "to determine which queue (and therefore which CPU) processes it.\n"
            "<b>Green</b> cells show which queue each bucket maps to."
        ))
        layout.addWidget(self.rss_table_group)

        # Ntuple rules
        self.ntuple_group = QGroupBox("Flow Steering Rules (ntuple)")
        self.ntuple_layout = QVBoxLayout(self.ntuple_group)
        self.ntuple_layout.addWidget(InfoLabel(
            "<b>What:</b> Ntuple filters let you force specific traffic to specific queues. "
            "For example, steer your game server's IP to queue 0 so it always lands on "
            "CPU 0. This overrides RSS for matching packets.\n"
            "<b>⚡ GAMING:</b> Pin your game server's traffic to a dedicated queue+CPU "
            "for minimal jitter."
        ))
        self.ntuple_text = QTextEdit()
        self.ntuple_text.setReadOnly(True)
        self.ntuple_text.setMaximumHeight(100)
        self.ntuple_layout.addWidget(self.ntuple_text)
        layout.addWidget(self.ntuple_group)

        # Refresh
        refresh_btn = QPushButton("↻ Refresh RSS")
        refresh_btn.clicked.connect(self._refresh_rss)
        layout.addWidget(refresh_btn)

        layout.addStretch()
        scroll.setWidget(widget)
        return scroll

    def _refresh_rss(self):
        if not self.current_iface:
            return

        rss = ethtool_wrapper.get_rss_indirection(self.current_iface)

        if not rss.get("supported"):
            self.rss_status_label.setHtml(
                f"<span style='color: #F38BA8;'>RSS not supported: {rss.get('error', 'unknown')}</span>"
            )
            return

        # Status summary
        num_q = rss["num_queues"]
        table = rss["table"]
        active_funcs = [f for f, on in rss.get("hash_funcs", {}).items() if on]
        func_str = ", ".join(active_funcs) if active_funcs else "unknown"

        # Count distribution
        from collections import Counter
        dist = Counter(table)
        dist_str = "  ".join(f"Q{q}:{cnt}" for q, cnt in sorted(dist.items()))

        status_html = (
            f"<b>RX Queues:</b> {num_q}  |  "
            f"<b>Hash function:</b> {func_str}  |  "
            f"<b>Table size:</b> {len(table)} entries<br>"
            f"<b>Distribution:</b> {dist_str}"
        )

        xforms = rss.get("input_transform", {})
        if any(xforms.values()):
            active_xforms = [x for x, on in xforms.items() if on]
            status_html += f"<br><b>Input transform:</b> {', '.join(active_xforms)}"

        self.rss_status_label.setHtml(status_html)

        # Set combo to current hash func
        for i in range(self.rss_hash_combo.count()):
            if self.rss_hash_combo.itemText(i) in active_funcs:
                self.rss_hash_combo.setCurrentIndex(i)
                break

        # Set equal spin to current queue count
        self.rss_equal_spin.setValue(num_q)

        # Indirection table grid
        self._populate_rss_table(table, num_q)

        # Ntuple rules
        rules = ethtool_wrapper.get_ntuple_rules(self.current_iface)
        if rules.get("supported"):
            if rules["total_rules"] == 0:
                self.ntuple_text.setHtml(
                    "<span style='color: #9399B2;'>No flow steering rules configured. "
                    "Traffic uses RSS indirection table only.</span>"
                )
            else:
                lines = [f"<b>{rules['total_rules']} rules active:</b>"]
                for rule in rules.get("rules", []):
                    rule_id = rule.get("id", "?")
                    rule_parts = [f"Rule #{rule_id}:"]
                    for k, v in rule.items():
                        if k != "id":
                            rule_parts.append(f"{k}={v}")
                    lines.append("  " + "  ".join(rule_parts))
                self.ntuple_text.setHtml("<br>".join(lines))
        else:
            self.ntuple_text.setHtml(
                f"<span style='color: #F38BA8;'>ntuple not supported: {rules.get('error', '')}</span>"
            )

    def _populate_rss_table(self, table: list, num_queues: int):
        """Create a visual grid of the RSS indirection table."""
        # Clear existing widgets after the info label
        while self.rss_table_layout.count() > 1:
            item = self.rss_table_layout.takeAt(1)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                self._clear_layout(item.layout())

        if not table:
            self.rss_table_layout.addWidget(QLabel("No indirection table data"))
            return

        # Color palette for queues
        queue_colors = [
            "#89B4FA", "#A6E3A1", "#F9E2AF", "#F38BA8",
            "#CBA6F7", "#94E2D5", "#FAB387", "#89DCEB",
            "#B4BEFE", "#F2CDCD", "#ABE9B3", "#E8A2AF",
            "#DDB6F2", "#96CDFB", "#F8BD96", "#C9CBFF",
        ]

        grid = QGridLayout()
        grid.setSpacing(2)

        # Header
        hdr = QLabel("Bucket")
        hdr.setStyleSheet("font-size: 10px; color: #9399B2; font-weight: bold;")
        grid.addWidget(hdr, 0, 0)
        for col in range(8):
            lbl = QLabel(f"+{col}")
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setFixedSize(36, 20)
            lbl.setStyleSheet("font-size: 10px; color: #9399B2; font-weight: bold;")
            grid.addWidget(lbl, 0, col + 1)

        # Table rows (8 entries per row)
        for row_start in range(0, len(table), 8):
            row_idx = row_start // 8 + 1
            # Row label
            rlbl = QLabel(f"{row_start}:")
            rlbl.setStyleSheet("font-size: 10px; color: #9399B2; font-weight: bold;")
            grid.addWidget(rlbl, row_idx, 0)

            for col in range(8):
                idx = row_start + col
                if idx >= len(table):
                    break
                q = table[idx]
                color = queue_colors[q % len(queue_colors)]
                cell = QLabel(str(q))
                cell.setAlignment(Qt.AlignmentFlag.AlignCenter)
                cell.setFixedSize(36, 22)
                cell.setStyleSheet(
                    f"background: {color}; color: #1E1E2E; border-radius: 3px; "
                    f"font-weight: bold; font-size: 11px;"
                )
                cell.setToolTip(f"Bucket {idx} → RX queue {q}")
                grid.addWidget(cell, row_idx, col + 1)

        grid_widget = QWidget()
        grid_widget.setLayout(grid)
        self.rss_table_layout.addWidget(grid_widget)

        # Legend
        legend_parts = []
        used_queues = sorted(set(table))
        for q in used_queues:
            color = queue_colors[q % len(queue_colors)]
            legend_parts.append(
                f"<span style='background: {color}; color: #1E1E2E; padding: 1px 6px; "
                f"border-radius: 2px; font-weight: bold;'>Q{q}</span>"
            )
        legend = QLabel(" ".join(legend_parts))
        legend.setTextFormat(Qt.TextFormat.RichText)
        legend.setStyleSheet("padding: 4px;")
        self.rss_table_layout.addWidget(legend)

    def _apply_rss_hash_func(self):
        if not self.current_iface:
            return
        func = self.rss_hash_combo.currentText()
        ok, msg = ethtool_wrapper.set_rss_hash_function(self.current_iface, func)
        if ok:
            self.status_bar.showMessage(f"RSS hash function set to {func}")
            profile_manager.log_action("RSS_HASH", f"{self.current_iface} → {func}")
        else:
            QMessageBox.warning(self, "RSS Error", msg)
        self._refresh_rss()

    def _apply_rss_equal(self):
        if not self.current_iface:
            return
        n = self.rss_equal_spin.value()
        ok, msg = ethtool_wrapper.set_rss_indirection_equal(self.current_iface, n)
        if ok:
            self.status_bar.showMessage(f"RSS: equal distribution across {n} queues")
            profile_manager.log_action("RSS_EQUAL", f"{self.current_iface} → {n} queues")
        else:
            QMessageBox.warning(self, "RSS Error", msg)
        self._refresh_rss()

    def _apply_rss_weights(self):
        if not self.current_iface:
            return
        text = self.rss_weight_edit.text().strip()
        if not text:
            QMessageBox.warning(self, "RSS Error", "Enter weights separated by spaces")
            return
        try:
            weights = [int(x) for x in text.split()]
        except ValueError:
            QMessageBox.warning(self, "RSS Error", "Weights must be integers")
            return
        ok, msg = ethtool_wrapper.set_rss_indirection_weight(self.current_iface, weights)
        if ok:
            self.status_bar.showMessage(f"RSS weights applied: {weights}")
            profile_manager.log_action("RSS_WEIGHT", f"{self.current_iface} → {weights}")
        else:
            QMessageBox.warning(self, "RSS Error", msg)
        self._refresh_rss()

    # ═══════════════════════════════════════════════════════════════════════
    #  SYSCTL TAB
    # ═══════════════════════════════════════════════════════════════════════

    def _create_sysctl_tab(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        widget = QWidget()
        layout = QVBoxLayout(widget)

        layout.addWidget(ExplanationBox(
            "Sysctl settings control how the Linux kernel handles network traffic at "
            "the OS level. These affect ALL network connections and interfaces.\n\n"
            "Each setting below explains what it does in plain English, plus the "
            "latency and performance impact."
        ))

        self.sysctl_container = QVBoxLayout()
        layout.addLayout(self.sysctl_container)
        self.sysctl_widgets = {}

        # Congestion control
        cc_group = QGroupBox("Congestion Control Algorithm")
        cc_layout = QVBoxLayout(cc_group)
        cc_layout.addWidget(InfoLabel(
            "<b>What:</b> Controls how TCP handles congestion (packet loss/delay). "
            "BBR is Google's algorithm that measures actual bandwidth instead of "
            "relying on packet loss. CUBIC is the traditional default.<br>"
            "<b>⚡ Latency:</b> BBR often has lower latency — doesn't wait for loss.<br>"
            "<b>💡 Recommendation:</b> BBR for most use cases. CUBIC for ultra-stable networks."
        ))
        cc_row = QHBoxLayout()
        self.cc_combo = QComboBox()
        cc_row.addWidget(QLabel("Algorithm:"))
        cc_row.addWidget(self.cc_combo)
        cc_apply = QPushButton("Apply")
        cc_apply.clicked.connect(self._apply_congestion)
        cc_row.addWidget(cc_apply)
        cc_row.addStretch()
        cc_layout.addLayout(cc_row)
        layout.addWidget(cc_group)

        # Qdisc
        qdisc_group = QGroupBox("Queue Discipline (qdisc)")
        qdisc_layout = QVBoxLayout(qdisc_group)
        qdisc_layout.addWidget(InfoLabel(
            "<b>What:</b> Controls how packets are queued before sending. Like choosing "
            "between a simple FIFO line vs a smart priority queue.<br>"
            "<b>fq_codel:</b> Fair queuing + smart buffer management (good default)<br>"
            "<b>cake:</b> Like fq_codel but smarter — auto-detects link speed, good for gaming<br>"
            "<b>noqueue/pfifo_fast:</b> Simplest, lowest overhead"
        ))
        qdisc_row = QHBoxLayout()
        self.qdisc_combo = QComboBox()
        self.qdisc_combo.addItems(["fq", "fq_codel", "cake", "pfifo_fast", "noqueue"])
        qdisc_row.addWidget(QLabel("Default qdisc:"))
        qdisc_row.addWidget(self.qdisc_combo)
        qdisc_apply = QPushButton("Apply")
        qdisc_apply.clicked.connect(self._apply_qdisc)
        qdisc_row.addWidget(qdisc_apply)
        qdisc_row.addStretch()
        qdisc_layout.addLayout(qdisc_row)
        layout.addWidget(qdisc_group)

        # Presets
        preset_row = QHBoxLayout()
        preset_row.addWidget(QLabel("Quick Presets:"))
        for name, label, desc in [
            ("low_latency", "⚡ Low Latency", "Busy poll, small buffers, fast TCP"),
            ("throughput", "📈 Throughput", "Large buffers, no busy poll, max bandwidth"),
            ("balanced", "⚖ Balanced", "Moderate settings for mixed workloads"),
        ]:
            btn = QPushButton(label)
            btn.setToolTip(desc)
            btn.clicked.connect(lambda checked, n=name: self._apply_sysctl_preset(n))
            preset_row.addWidget(btn)
        preset_row.addStretch()
        layout.addLayout(preset_row)

        # Refresh
        btn_row = QHBoxLayout()
        refresh_btn = QPushButton("↻ Refresh All")
        refresh_btn.clicked.connect(self._refresh_sysctl)
        btn_row.addWidget(refresh_btn)
        apply_all_btn = QPushButton("✓ Apply All Changes")
        apply_all_btn.clicked.connect(self._apply_all_sysctl)
        btn_row.addWidget(apply_all_btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        layout.addStretch()
        scroll.setWidget(widget)
        return scroll

    def _refresh_sysctl(self):
        # Clear existing sysctl widgets
        while self.sysctl_container.count():
            item = self.sysctl_container.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.sysctl_widgets = {}

        values = sysctl_manager.get_all_managed_values()

        # Group by category
        categories = {
            "Core Network": [k for k in values if k.startswith("net.core.")],
            "TCP Settings": [k for k in values if k.startswith("net.ipv4.tcp_")],
        }

        for cat_name, keys in categories.items():
            group = QGroupBox(cat_name)
            glayout = QVBoxLayout(group)

            for key in sorted(keys):
                val = values.get(key)
                meta = sysctl_manager.MANAGED_SYSCTLS.get(key, {})
                expl = SYSCTL_EXPLANATIONS.get(key, {})

                row_widget = QWidget()
                row_layout = QVBoxLayout(row_widget)
                row_layout.setContentsMargins(4, 4, 4, 4)
                row_layout.setSpacing(2)

                # Key name + current value
                top_row = QHBoxLayout()
                key_label = QLabel(f"<b>{key}</b>")
                key_label.setStyleSheet("font-size: 13px;")
                top_row.addWidget(key_label)

                if meta.get("type") == "bool":
                    widget = QCheckBox()
                    widget.setChecked(str(val) == "1")
                    top_row.addWidget(widget)
                elif meta.get("type") == "triple":
                    widget = QLineEdit(str(val) if val else "")
                    widget.setMinimumWidth(200)
                    top_row.addWidget(widget)
                else:
                    widget = QSpinBox()
                    widget.setRange(meta.get("min", 0), meta.get("max", 999999999))
                    try:
                        widget.setValue(int(val) if val else 0)
                    except (ValueError, TypeError):
                        widget.setValue(0)
                    widget.setMinimumWidth(150)
                    top_row.addWidget(widget)

                self.sysctl_widgets[key] = widget
                top_row.addStretch()
                row_layout.addLayout(top_row)

                # Explanation
                if expl:
                    what = expl.get("what", "")
                    lat = expl.get("latency", "")
                    perf = expl.get("performance", "")
                    rec = expl.get("recommendation", "")
                    info_text = f"<b>What:</b> {what}"
                    if lat:
                        info_text += f"<br><b>⚡ Latency:</b> {lat}"
                    if rec:
                        info_text += f"<br><b>💡 Tip:</b> {rec}"
                    info_label = InfoLabel(info_text)
                    row_layout.addWidget(info_label)

                glayout.addWidget(row_widget)

            self.sysctl_container.addWidget(group)

        # Congestion control
        self.cc_combo.clear()
        available = sysctl_manager.get_available_congestion_controls()
        current = sysctl_manager.get_current_congestion_control()
        self.cc_combo.addItems(available)
        if current and current in available:
            self.cc_combo.setCurrentText(current)

        # Qdisc
        current_qdisc = sysctl_manager.get_default_qdisc()
        if current_qdisc:
            idx = self.qdisc_combo.findText(current_qdisc)
            if idx >= 0:
                self.qdisc_combo.setCurrentIndex(idx)

    def _apply_all_sysctl(self):
        settings = {}
        for key, widget in self.sysctl_widgets.items():
            if isinstance(widget, QCheckBox):
                settings[key] = "1" if widget.isChecked() else "0"
            elif isinstance(widget, QLineEdit):
                settings[key] = widget.text().strip()
            elif isinstance(widget, QSpinBox):
                settings[key] = str(widget.value())

        results = sysctl_manager.apply_sysctl_dict(settings)
        errors = [msg for _, ok, msg in results if not ok]
        if errors:
            QMessageBox.warning(self, "Sysctl Errors", "\n".join(errors[:10]))
        else:
            self.status_bar.showMessage(f"Applied {len(settings)} sysctl settings")
        profile_manager.log_action("SYSCTL_APPLY", f"{len(settings)} settings")
        self._refresh_sysctl()
        self._refresh_overview()

    def _apply_congestion(self):
        algo = self.cc_combo.currentText()
        ok, msg = sysctl_manager.set_congestion_control(algo)
        if ok:
            self.status_bar.showMessage(f"Congestion control: {algo}")
            profile_manager.log_action("CONGESTION", algo)
        else:
            QMessageBox.warning(self, "Error", msg)
        self._refresh_overview()

    def _apply_qdisc(self):
        qdisc = self.qdisc_combo.currentText()
        ok, msg = sysctl_manager.set_default_qdisc(qdisc)
        if ok:
            self.status_bar.showMessage(f"Default qdisc: {qdisc}")
            profile_manager.log_action("QDISC", qdisc)
        else:
            QMessageBox.warning(self, "Error", msg)

    def _apply_sysctl_preset(self, preset_name: str):
        presets = {
            "low_latency": sysctl_manager.PRESET_LOW_LATENCY,
            "throughput": sysctl_manager.PRESET_THROUGHPUT,
            "balanced": sysctl_manager.PRESET_BALANCED,
        }
        preset = presets.get(preset_name)
        if not preset:
            return
        reply = QMessageBox.question(
            self, "Apply Preset",
            f"Apply {preset_name.replace('_', ' ').title()} sysctl preset?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        results = sysctl_manager.apply_sysctl_dict(preset)
        errors = [msg for _, ok, msg in results if not ok]
        if errors:
            QMessageBox.warning(self, "Preset Errors", "\n".join(errors[:10]))
        else:
            self.status_bar.showMessage(f"Applied {preset_name} preset")
        profile_manager.log_action("SYSCTL_PRESET", preset_name)
        self._refresh_sysctl()
        self._refresh_overview()

    # ═══════════════════════════════════════════════════════════════════════
    #  PROFILES TAB
    # ═══════════════════════════════════════════════════════════════════════

    def _create_profiles_tab(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)

        layout.addWidget(ExplanationBox(
            "Profiles save ALL your current settings (offloads, sysctl, RPS, XPS, etc.) "
            "so you can switch between them. Save a 'gaming' profile and a 'download' "
            "profile, then swap with one click.\n\n"
            "Baseline = snapshot of your settings BEFORE you changed anything."
        ))

        # Profile list
        self.profile_table = QTableWidget()
        self.profile_table.setColumnCount(3)
        self.profile_table.setHorizontalHeaderLabels(["Name", "Interface", "Date"])
        self.profile_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch
        )
        layout.addWidget(self.profile_table)

        # Buttons
        btn_row1 = QHBoxLayout()
        save_btn = QPushButton("💾 Save Current")
        save_btn.clicked.connect(self._save_profile)
        btn_row1.addWidget(save_btn)
        load_btn = QPushButton("📂 Load & Apply")
        load_btn.clicked.connect(self._load_profile)
        btn_row1.addWidget(load_btn)
        delete_btn = QPushButton("🗑 Delete")
        delete_btn.clicked.connect(self._delete_profile)
        btn_row1.addWidget(delete_btn)
        btn_row1.addStretch()
        layout.addLayout(btn_row1)

        btn_row2 = QHBoxLayout()
        export_btn = QPushButton("📤 Export")
        export_btn.clicked.connect(self._export_profile)
        btn_row2.addWidget(export_btn)
        import_btn = QPushButton("📥 Import")
        import_btn.clicked.connect(self._import_profile)
        btn_row2.addWidget(import_btn)
        baseline_save = QPushButton("📌 Save Baseline")
        baseline_save.clicked.connect(self._save_baseline)
        btn_row2.addWidget(baseline_save)
        baseline_restore = QPushButton("⏪ Restore Baseline")
        baseline_restore.clicked.connect(self._restore_baseline)
        btn_row2.addWidget(baseline_restore)
        btn_row2.addStretch()
        layout.addLayout(btn_row2)

        # History
        history_group = QGroupBox("Change History")
        hlayout = QVBoxLayout(history_group)
        self.history_text = QTextEdit()
        self.history_text.setReadOnly(True)
        self.history_text.setMaximumHeight(150)
        hlayout.addWidget(self.history_text)
        layout.addWidget(history_group)

        return widget

    def _refresh_profiles(self):
        profiles = profile_manager.list_profiles()
        self.profile_table.setRowCount(len(profiles))
        for row, p in enumerate(profiles):
            self.profile_table.setItem(row, 0, QTableWidgetItem(p.get("name", "")))
            self.profile_table.setItem(row, 1, QTableWidgetItem(p.get("interface", "")))
            self.profile_table.setItem(row, 2, QTableWidgetItem(p.get("date", "")))

        # History
        history = profile_manager.get_history(30)
        self.history_text.setPlainText("\n".join(history) if history else "No history yet")

    def _save_profile(self):
        if not self.current_iface:
            return
        from PyQt6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(self, "Save Profile", "Profile name:")
        if ok and name:
            profile = profile_manager.capture_full_profile(self.current_iface, name)
            ok, msg = profile_manager.save_profile(profile, name)
            if ok:
                self.status_bar.showMessage(f"Profile '{name}' saved")
            else:
                QMessageBox.warning(self, "Save Error", msg)
            self._refresh_profiles()

    def _load_profile(self):
        row = self.profile_table.currentRow()
        if row < 0:
            QMessageBox.information(self, "Load", "Select a profile first")
            return
        name = self.profile_table.item(row, 0).text()
        reply = QMessageBox.question(
            self, "Apply Profile",
            f"Apply profile '{name}'? This will change your current settings.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            ok, errors = profile_manager.apply_profile_by_name(name, self.current_iface)
            if ok:
                self.status_bar.showMessage(f"Profile '{name}' applied")
            else:
                QMessageBox.warning(self, "Apply Errors", "\n".join(errors))
            self._update_all_tabs()

    def _delete_profile(self):
        row = self.profile_table.currentRow()
        if row < 0:
            return
        name = self.profile_table.item(row, 0).text()
        reply = QMessageBox.question(
            self, "Delete", f"Delete profile '{name}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            profile_manager.delete_profile(name)
            self._refresh_profiles()

    def _export_profile(self):
        row = self.profile_table.currentRow()
        if row < 0:
            return
        name = self.profile_table.item(row, 0).text()
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Profile", f"{name}.json", "JSON (*.json)"
        )
        if path:
            ok, msg = profile_manager.export_profile(name, path)
            if ok:
                self.status_bar.showMessage(f"Exported to {path}")
            else:
                QMessageBox.warning(self, "Export Error", msg)

    def _import_profile(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Import Profile", "", "JSON (*.json)"
        )
        if path:
            ok, msg = profile_manager.import_profile(path)
            if ok:
                self.status_bar.showMessage("Profile imported")
            else:
                QMessageBox.warning(self, "Import Error", msg)
            self._refresh_profiles()

    def _save_baseline(self):
        if not self.current_iface:
            return
        ok, msg = profile_manager.save_baseline(self.current_iface)
        if ok:
            self.status_bar.showMessage("Baseline saved")
        else:
            QMessageBox.warning(self, "Baseline Error", msg)

    def _restore_baseline(self):
        if not profile_manager.has_baseline():
            QMessageBox.information(self, "Baseline", "No baseline saved yet")
            return
        reply = QMessageBox.question(
            self, "Restore Baseline",
            "Restore all settings to the saved baseline?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            ok, errors = profile_manager.restore_baseline(self.current_iface)
            if ok:
                self.status_bar.showMessage("Baseline restored")
            else:
                QMessageBox.warning(self, "Restore Errors", "\n".join(errors))
            self._update_all_tabs()

    # ═══════════════════════════════════════════════════════════════════════
    #  BOOT SERVICE TAB
    # ═══════════════════════════════════════════════════════════════════════

    def _create_boot_tab(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)

        layout.addWidget(ExplanationBox(
            "Creates a systemd service that re-applies your network settings on every boot. "
            "Without this, all your tuning is lost when you restart.\n\n"
            "The service runs once at boot (Type=oneshot) after the network is up, "
            "and applies whatever profile you select."
        ))

        self.boot_status_label = QLabel("Checking service status...")
        self.boot_status_label.setStyleSheet("font-size: 14px; padding: 8px;")
        layout.addWidget(self.boot_status_label)

        self.boot_details = QTextEdit()
        self.boot_details.setReadOnly(True)
        self.boot_details.setMaximumHeight(200)
        layout.addWidget(self.boot_details)

        btn_row = QHBoxLayout()

        self.boot_profile_combo = QComboBox()
        btn_row.addWidget(QLabel("Profile:"))
        btn_row.addWidget(self.boot_profile_combo)

        install_btn = QPushButton("📦 Install Service")
        install_btn.clicked.connect(self._install_service)
        btn_row.addWidget(install_btn)

        regen_btn = QPushButton("🔄 Regenerate")
        regen_btn.clicked.connect(self._regenerate_service)
        btn_row.addWidget(regen_btn)

        uninstall_btn = QPushButton("🗑 Uninstall")
        uninstall_btn.clicked.connect(self._uninstall_service)
        btn_row.addWidget(uninstall_btn)

        btn_row.addStretch()
        layout.addLayout(btn_row)

        refresh_btn = QPushButton("↻ Refresh Status")
        refresh_btn.clicked.connect(self._refresh_boot)
        layout.addWidget(refresh_btn)

        layout.addStretch()
        return widget

    def _refresh_boot(self):
        installed = service_manager.is_service_installed()
        enabled = service_manager.is_service_enabled()
        active = service_manager.is_service_active()

        parts = []
        if installed:
            parts.append("<span style='color: #A6E3A1;'>✓ Installed</span>")
            parts.append(f"<span style='color: {'#A6E3A1' if enabled else '#F38BA8'};'>"
                         f"{'✓ Enabled' if enabled else '✗ Disabled'}</span>")
            parts.append(f"<span style='color: {'#A6E3A1' if active else '#F9E2AF'};'>"
                         f"{'✓ Active' if active else '○ Inactive'}</span>")
        else:
            parts.append("<span style='color: #F38BA8;'>✗ Not installed</span>")

        self.boot_status_label.setText("  |  ".join(parts))
        self.boot_status_label.setTextFormat(Qt.TextFormat.RichText)

        details = service_manager.get_service_details()
        self.boot_details.setPlainText(details if details else "Service not installed")

        # Populate profile combo
        self.boot_profile_combo.clear()
        for p in profile_manager.list_profiles():
            self.boot_profile_combo.addItem(p.get("name", ""))

    def _install_service(self):
        if not self.current_iface:
            return
        profile_name = self.boot_profile_combo.currentText()
        if not profile_name:
            QMessageBox.information(self, "Install", "Save a profile first")
            return
        ok, msg = service_manager.install_service(profile_name, self.current_iface)
        if ok:
            self.status_bar.showMessage("Boot service installed and enabled")
        else:
            QMessageBox.warning(self, "Install Error", msg)
        self._refresh_boot()

    def _regenerate_service(self):
        if not self.current_iface:
            return
        profile_name = self.boot_profile_combo.currentText()
        if not profile_name:
            return
        ok, msg = service_manager.regenerate_service(profile_name, self.current_iface)
        if ok:
            self.status_bar.showMessage("Service regenerated")
        else:
            QMessageBox.warning(self, "Error", msg)
        self._refresh_boot()

    def _uninstall_service(self):
        reply = QMessageBox.question(
            self, "Uninstall",
            "Remove the boot service? Settings will no longer persist across reboots.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            ok, msg = service_manager.uninstall_service()
            if ok:
                self.status_bar.showMessage("Service removed")
            else:
                QMessageBox.warning(self, "Error", msg)
            self._refresh_boot()

    # ═══════════════════════════════════════════════════════════════════════
    #  BENCHMARK TAB
    # ═══════════════════════════════════════════════════════════════════════

    def _create_benchmark_tab(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)

        layout.addWidget(ExplanationBox(
            "Run network benchmarks to measure the impact of your changes. "
            "Ping test measures latency and jitter. iperf3 measures throughput.\n\n"
            "Use 'Before/After' to benchmark, make changes, then benchmark again "
            "to see the difference."
        ))

        # Ping test
        ping_group = QGroupBox("Ping / Latency Test")
        playout = QHBoxLayout(ping_group)
        playout.addWidget(QLabel("Target:"))
        self.ping_target = QLineEdit("8.8.8.8")
        self.ping_target.setMaximumWidth(200)
        playout.addWidget(self.ping_target)
        playout.addWidget(QLabel("Count:"))
        self.ping_count = QSpinBox()
        self.ping_count.setRange(5, 100)
        self.ping_count.setValue(20)
        playout.addWidget(self.ping_count)
        ping_btn = QPushButton("▶ Run Ping")
        ping_btn.clicked.connect(self._run_ping)
        playout.addWidget(ping_btn)
        playout.addStretch()
        layout.addWidget(ping_group)

        # iperf3
        iperf_group = QGroupBox("iperf3 Throughput Test")
        ilayout = QHBoxLayout(iperf_group)
        ilayout.addWidget(QLabel("Server:"))
        self.iperf_server = QLineEdit()
        self.iperf_server.setPlaceholderText("iperf3 server IP")
        self.iperf_server.setMaximumWidth(200)
        ilayout.addWidget(self.iperf_server)
        ilayout.addWidget(QLabel("Duration:"))
        self.iperf_duration = QSpinBox()
        self.iperf_duration.setRange(3, 60)
        self.iperf_duration.setValue(10)
        ilayout.addWidget(self.iperf_duration)
        iperf_btn = QPushButton("▶ Run iperf3")
        iperf_btn.clicked.connect(self._run_iperf)
        ilayout.addWidget(iperf_btn)
        ilayout.addStretch()
        layout.addWidget(iperf_group)

        # Results
        self.bench_results = QTextEdit()
        self.bench_results.setReadOnly(True)
        layout.addWidget(self.bench_results)

        # Saved benchmarks
        btn_row = QHBoxLayout()
        list_btn = QPushButton("📋 List Saved")
        list_btn.clicked.connect(self._list_benchmarks)
        btn_row.addWidget(list_btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        return widget

    def _run_ping(self):
        target = self.ping_target.text().strip()
        count = self.ping_count.value()
        if not target:
            return
        self.bench_results.setPlainText(f"Running ping test to {target} ({count} packets)...")
        self.status_bar.showMessage("Ping test running...")

        def run():
            return benchmark.run_ping_test(target, count)

        worker = WorkerThread(run)
        worker.finished.connect(lambda r: self._show_bench_result(r))
        worker.error.connect(lambda e: self.bench_results.setPlainText(f"Error: {e}"))
        self._workers.append(worker)
        worker.start()

    def _run_iperf(self):
        server = self.iperf_server.text().strip()
        duration = self.iperf_duration.value()
        if not server:
            QMessageBox.information(self, "iperf3", "Enter an iperf3 server address")
            return
        self.bench_results.setPlainText(f"Running iperf3 to {server} ({duration}s)...")
        self.status_bar.showMessage("iperf3 test running...")

        def run():
            return benchmark.run_iperf3_test(server, duration=duration)

        worker = WorkerThread(run)
        worker.finished.connect(lambda r: self._show_bench_result(r))
        worker.error.connect(lambda e: self.bench_results.setPlainText(f"Error: {e}"))
        self._workers.append(worker)
        worker.start()

    def _show_bench_result(self, results):
        if isinstance(results, dict):
            text = benchmark.format_benchmark_results(results)
            self.bench_results.setPlainText(text)
            self.status_bar.showMessage("Benchmark complete")
        else:
            self.bench_results.setPlainText(str(results))

    def _list_benchmarks(self):
        saved = benchmark.list_benchmarks()
        if not saved:
            self.bench_results.setPlainText("No saved benchmarks")
            return
        lines = ["Saved Benchmarks:", "=" * 40]
        for b in saved:
            lines.append(f"  {b.get('id', '?')}  |  {b.get('date', '?')}  |  {b.get('type', '?')}")
        self.bench_results.setPlainText("\n".join(lines))

    # ─── Utility ─────────────────────────────────────────────────────────

    def _clear_layout(self, layout):
        """Recursively clear a layout."""
        while layout.count():
            item = layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                self._clear_layout(item.layout())


# ─── Entry point ─────────────────────────────────────────────────────────────

def main():
    app = QApplication(sys.argv)
    app.setApplicationName("HazNet")
    app.setApplicationVersion("1.0.0")

    # Set fusion style for consistent look
    app.setStyle("Fusion")

    window = NetTuneWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
