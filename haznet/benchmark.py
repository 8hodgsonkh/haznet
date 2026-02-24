# HazNet — Advanced Linux Network Performance Tuning Tool
# Copyright (c) 2025-2026 Hazza. All rights reserved.
# Licensed under the MIT License. See LICENSE.md for details.

"""
benchmark.py — Network benchmarking before/after profile application.

Supports:
  - Ping jitter test (built-in)
  - iperf3 throughput test (if available)

Results are logged to ~/.haznet/benchmarks/
"""

import json
import os
import re
import shutil
import subprocess
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from . import profile_manager


def _timestamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def iperf3_available() -> bool:
    """Check if iperf3 is installed."""
    return shutil.which("iperf3") is not None


def ping_available() -> bool:
    """Check if ping is available."""
    return shutil.which("ping") is not None


# ─── Ping jitter test ───────────────────────────────────────────────────────

def run_ping_test(target: str = "8.8.8.8", count: int = 20,
                  interval: float = 0.2) -> Dict[str, Any]:
    """
    Run a ping test and compute latency statistics.
    Returns dict with min, avg, max, mdev, jitter, packet_loss, raw_output.
    """
    result = {
        "test": "ping",
        "target": target,
        "count": count,
        "timestamp": datetime.now().isoformat(),
        "success": False,
    }

    try:
        proc = subprocess.run(
            ["ping", "-c", str(count), "-i", str(interval), "-q", target],
            capture_output=True, text=True, timeout=count * 5 + 10
        )
        result["raw_output"] = proc.stdout + proc.stderr
        result["returncode"] = proc.returncode

        if proc.returncode in (0, 1):  # 1 = some packet loss
            # Parse packet loss
            loss_match = re.search(r'(\d+(?:\.\d+)?)% packet loss', proc.stdout)
            if loss_match:
                result["packet_loss_pct"] = float(loss_match.group(1))

            # Parse rtt stats: rtt min/avg/max/mdev = 1.234/5.678/10.123/2.345 ms
            rtt_match = re.search(
                r'rtt min/avg/max/mdev = ([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+)\s*ms',
                proc.stdout
            )
            if rtt_match:
                result["min_ms"] = float(rtt_match.group(1))
                result["avg_ms"] = float(rtt_match.group(2))
                result["max_ms"] = float(rtt_match.group(3))
                result["mdev_ms"] = float(rtt_match.group(4))
                result["jitter_ms"] = result["mdev_ms"]
                result["success"] = True

            # Parse packets transmitted/received
            pkt_match = re.search(
                r'(\d+) packets transmitted, (\d+) received', proc.stdout
            )
            if pkt_match:
                result["packets_sent"] = int(pkt_match.group(1))
                result["packets_received"] = int(pkt_match.group(2))

    except FileNotFoundError:
        result["error"] = "ping not found"
    except subprocess.TimeoutExpired:
        result["error"] = "ping timed out"
    except Exception as e:
        result["error"] = str(e)

    return result


# ─── iperf3 test ─────────────────────────────────────────────────────────────

def run_iperf3_test(server: str, port: int = 5201, duration: int = 10,
                     reverse: bool = False, tcp: bool = True,
                     parallel: int = 1) -> Dict[str, Any]:
    """
    Run an iperf3 test against a server.
    Returns dict with bandwidth, retransmits, jitter (UDP), etc.
    """
    result = {
        "test": "iperf3",
        "server": server,
        "port": port,
        "duration": duration,
        "protocol": "TCP" if tcp else "UDP",
        "timestamp": datetime.now().isoformat(),
        "success": False,
    }

    if not iperf3_available():
        result["error"] = "iperf3 not installed"
        return result

    cmd = ["iperf3", "-c", server, "-p", str(port), "-t", str(duration),
           "-P", str(parallel), "-J"]  # JSON output
    if reverse:
        cmd.append("-R")
    if not tcp:
        cmd.append("-u")

    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=duration + 30
        )
        result["returncode"] = proc.returncode

        if proc.returncode == 0:
            try:
                data = json.loads(proc.stdout)
                result["raw_json"] = data

                # Extract summary
                end = data.get("end", {})
                if tcp:
                    sum_sent = end.get("sum_sent", {})
                    sum_received = end.get("sum_received", {})
                    result["sent_bps"] = sum_sent.get("bits_per_second", 0)
                    result["sent_mbps"] = result["sent_bps"] / 1e6
                    result["received_bps"] = sum_received.get("bits_per_second", 0)
                    result["received_mbps"] = result["received_bps"] / 1e6
                    result["retransmits"] = sum_sent.get("retransmits", 0)
                else:
                    sum_data = end.get("sum", {})
                    result["bps"] = sum_data.get("bits_per_second", 0)
                    result["mbps"] = result["bps"] / 1e6
                    result["jitter_ms"] = sum_data.get("jitter_ms", 0)
                    result["lost_packets"] = sum_data.get("lost_packets", 0)
                    result["total_packets"] = sum_data.get("packets", 0)

                result["success"] = True
            except (json.JSONDecodeError, KeyError) as e:
                result["error"] = f"Failed to parse iperf3 output: {e}"
                result["raw_output"] = proc.stdout[:2000]
        else:
            result["error"] = proc.stderr.strip() or "iperf3 failed"

    except subprocess.TimeoutExpired:
        result["error"] = "iperf3 timed out"
    except Exception as e:
        result["error"] = str(e)

    return result


# ─── Benchmark suite ────────────────────────────────────────────────────────

def run_benchmark_suite(ping_target: str = "8.8.8.8",
                        iperf_server: Optional[str] = None,
                        iperf_port: int = 5201,
                        label: str = "") -> Dict[str, Any]:
    """
    Run a full benchmark suite (ping + optionally iperf3).
    Returns combined results dict.
    """
    results = {
        "label": label,
        "timestamp": datetime.now().isoformat(),
        "tests": {},
    }

    # Ping test
    if ping_available():
        results["tests"]["ping"] = run_ping_test(target=ping_target)
    else:
        results["tests"]["ping"] = {"error": "ping not available", "success": False}

    # iperf3 test
    if iperf_server and iperf3_available():
        results["tests"]["iperf3_tcp"] = run_iperf3_test(
            server=iperf_server, port=iperf_port, duration=10
        )
        results["tests"]["iperf3_tcp_reverse"] = run_iperf3_test(
            server=iperf_server, port=iperf_port, duration=10, reverse=True
        )
    elif iperf_server:
        results["tests"]["iperf3"] = {"error": "iperf3 not installed", "success": False}

    return results


def run_before_after_benchmark(ping_target: str = "8.8.8.8",
                                iperf_server: Optional[str] = None,
                                iperf_port: int = 5201) -> Dict[str, Any]:
    """
    Run a 'before' benchmark. Returns benchmark ID and results.
    The 'after' benchmark should be run via complete_benchmark().
    """
    bench_id = _timestamp()
    results = {
        "benchmark_id": bench_id,
        "before": run_benchmark_suite(
            ping_target=ping_target,
            iperf_server=iperf_server,
            iperf_port=iperf_port,
            label="before"
        ),
    }

    # Save intermediate results
    _save_benchmark(bench_id, results)
    return results


def complete_benchmark(bench_id: str, ping_target: str = "8.8.8.8",
                       iperf_server: Optional[str] = None,
                       iperf_port: int = 5201) -> Dict[str, Any]:
    """
    Run the 'after' benchmark and generate comparison.
    """
    # Load 'before' results
    bench_path = os.path.join(
        profile_manager.get_benchmarks_dir(), f"{bench_id}.json"
    )
    results = {}
    if os.path.isfile(bench_path):
        try:
            with open(bench_path, "r") as f:
                results = json.load(f)
        except (json.JSONDecodeError, OSError):
            pass

    results["after"] = run_benchmark_suite(
        ping_target=ping_target,
        iperf_server=iperf_server,
        iperf_port=iperf_port,
        label="after"
    )

    # Generate comparison
    results["comparison"] = _compare_results(
        results.get("before", {}),
        results.get("after", {})
    )

    # Save final results
    _save_benchmark(bench_id, results)

    profile_manager.log_action("BENCHMARK_COMPLETE", f"Benchmark {bench_id} completed")
    return results


def _compare_results(before: Dict, after: Dict) -> Dict[str, Any]:
    """Compare before/after benchmark results."""
    comp = {}
    before_tests = before.get("tests", {})
    after_tests = after.get("tests", {})

    # Compare ping
    bp = before_tests.get("ping", {})
    ap = after_tests.get("ping", {})
    if bp.get("success") and ap.get("success"):
        comp["ping"] = {
            "avg_ms_before": bp.get("avg_ms", 0),
            "avg_ms_after": ap.get("avg_ms", 0),
            "avg_ms_change": ap.get("avg_ms", 0) - bp.get("avg_ms", 0),
            "jitter_ms_before": bp.get("jitter_ms", 0),
            "jitter_ms_after": ap.get("jitter_ms", 0),
            "jitter_ms_change": ap.get("jitter_ms", 0) - bp.get("jitter_ms", 0),
        }

    # Compare iperf3 TCP
    bi = before_tests.get("iperf3_tcp", {})
    ai = after_tests.get("iperf3_tcp", {})
    if bi.get("success") and ai.get("success"):
        comp["iperf3_tcp"] = {
            "sent_mbps_before": bi.get("sent_mbps", 0),
            "sent_mbps_after": ai.get("sent_mbps", 0),
            "sent_mbps_change": ai.get("sent_mbps", 0) - bi.get("sent_mbps", 0),
            "received_mbps_before": bi.get("received_mbps", 0),
            "received_mbps_after": ai.get("received_mbps", 0),
            "received_mbps_change": ai.get("received_mbps", 0) - bi.get("received_mbps", 0),
        }

    return comp


def _save_benchmark(bench_id: str, results: Dict) -> None:
    """Save benchmark results to file."""
    bench_dir = profile_manager.get_benchmarks_dir()
    filepath = os.path.join(bench_dir, f"{bench_id}.json")
    try:
        # Remove raw JSON to keep file size manageable
        clean = _strip_raw_json(results)
        with open(filepath, "w") as f:
            json.dump(clean, f, indent=2, default=str)
    except OSError:
        pass


def _strip_raw_json(obj: Any) -> Any:
    """Recursively remove 'raw_json' and 'raw_output' keys."""
    if isinstance(obj, dict):
        return {k: _strip_raw_json(v) for k, v in obj.items()
                if k not in ("raw_json", "raw_output")}
    elif isinstance(obj, list):
        return [_strip_raw_json(item) for item in obj]
    return obj


def list_benchmarks() -> List[Dict[str, str]]:
    """List saved benchmark files."""
    bench_dir = profile_manager.get_benchmarks_dir()
    results = []
    for fname in sorted(os.listdir(bench_dir), reverse=True):
        if fname.endswith(".json"):
            fpath = os.path.join(bench_dir, fname)
            try:
                with open(fpath, "r") as f:
                    data = json.load(f)
                results.append({
                    "id": fname[:-5],
                    "path": fpath,
                    "timestamp": data.get("before", {}).get("timestamp", "unknown"),
                    "has_after": "after" in data,
                })
            except (json.JSONDecodeError, OSError):
                results.append({
                    "id": fname[:-5],
                    "path": fpath,
                    "timestamp": "unknown",
                    "has_after": False,
                })
    return results


def format_benchmark_results(results: Dict[str, Any]) -> str:
    """Format benchmark results as human-readable text."""
    lines = []
    lines.append("=" * 60)
    lines.append("  BENCHMARK RESULTS")
    lines.append("=" * 60)

    for phase in ("before", "after"):
        data = results.get(phase)
        if not data:
            continue
        lines.append(f"\n  [{phase.upper()}] — {data.get('timestamp', '?')}")
        lines.append("-" * 50)

        tests = data.get("tests", {})
        ping = tests.get("ping", {})
        if ping.get("success"):
            lines.append(f"  Ping to {ping.get('target', '?')}:")
            lines.append(f"    Min: {ping.get('min_ms', '?')} ms")
            lines.append(f"    Avg: {ping.get('avg_ms', '?')} ms")
            lines.append(f"    Max: {ping.get('max_ms', '?')} ms")
            lines.append(f"    Jitter (mdev): {ping.get('jitter_ms', '?')} ms")
            lines.append(f"    Packet loss: {ping.get('packet_loss_pct', '?')}%")
        elif "error" in ping:
            lines.append(f"  Ping: {ping['error']}")

        iperf = tests.get("iperf3_tcp", {})
        if iperf.get("success"):
            lines.append(f"  iperf3 TCP to {iperf.get('server', '?')}:")
            lines.append(f"    Send: {iperf.get('sent_mbps', 0):.2f} Mbps")
            lines.append(f"    Receive: {iperf.get('received_mbps', 0):.2f} Mbps")
            lines.append(f"    Retransmits: {iperf.get('retransmits', '?')}")
        elif "error" in iperf:
            lines.append(f"  iperf3: {iperf['error']}")

    # Comparison
    comp = results.get("comparison", {})
    if comp:
        lines.append(f"\n  [COMPARISON]")
        lines.append("-" * 50)
        pc = comp.get("ping", {})
        if pc:
            change = pc.get("avg_ms_change", 0)
            direction = "↑ worse" if change > 0 else "↓ better" if change < 0 else "unchanged"
            lines.append(f"  Ping avg: {pc.get('avg_ms_before', '?')} → "
                         f"{pc.get('avg_ms_after', '?')} ms ({change:+.3f} ms, {direction})")
            jc = pc.get("jitter_ms_change", 0)
            jdir = "↑ worse" if jc > 0 else "↓ better" if jc < 0 else "unchanged"
            lines.append(f"  Jitter:   {pc.get('jitter_ms_before', '?')} → "
                         f"{pc.get('jitter_ms_after', '?')} ms ({jc:+.3f} ms, {jdir})")

        ic = comp.get("iperf3_tcp", {})
        if ic:
            sc = ic.get("sent_mbps_change", 0)
            sdir = "↑ better" if sc > 0 else "↓ worse" if sc < 0 else "unchanged"
            lines.append(f"  Send:     {ic.get('sent_mbps_before', 0):.1f} → "
                         f"{ic.get('sent_mbps_after', 0):.1f} Mbps ({sc:+.1f}, {sdir})")
            rc = ic.get("received_mbps_change", 0)
            rdir = "↑ better" if rc > 0 else "↓ worse" if rc < 0 else "unchanged"
            lines.append(f"  Receive:  {ic.get('received_mbps_before', 0):.1f} → "
                         f"{ic.get('received_mbps_after', 0):.1f} Mbps ({rc:+.1f}, {rdir})")

    lines.append("=" * 60)
    return "\n".join(lines)
