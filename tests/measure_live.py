"""Measure round-trip observation delay from local UDP send to two WS clients."""
import argparse
import asyncio
import json
import platform
import socket
import statistics
import subprocess
import sys
import time
from uuid import uuid4

from websockets.asyncio.client import connect

from tools.simulator import chunk_creatures, packet


async def measure_creatures(host, port, udp_port, creature_count, frame_count):
    url = f"ws://{host}:{port}/ws/live"
    session = "bench-creatures-" + uuid4().hex
    timings = []
    packet_counts = []
    max_bytes = 0
    async with connect(url, open_timeout=3, max_size=2**20) as left, connect(url, open_timeout=3, max_size=2**20) as right:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
            udp.sendto(json.dumps(packet(session, 1, "snapshot", "v1.11.8", status="playing",
                                         region="SU", campaign="White", map_variant="base",
                                         players=[{"id": "benchmark", "is_local": True, "room": "SU_A20",
                                                   "x": 300, "y": 200, "width_tiles": 55, "height_tiles": 35,
                                                   "in_shortcut": False, "realized": True}])).encode(),
                       ("127.0.0.1", udp_port))
            for client in (left, right):
                while True:
                    msg = json.loads(await client.recv())
                    if (msg.get("telemetry") or {}).get("session_id") == session:
                        break

            seq = 1
            p_seq = 1
            deadline = time.perf_counter()
            for frame_id in range(1, frame_count + 1):
                if frame_id % 10 == 0:
                    p_seq += 1
                    udp.sendto(json.dumps(packet(session, p_seq, "snapshot", "v1.11.8", status="playing",
                                                 region="SU", campaign="White", map_variant="base",
                                                 players=[{"id": "benchmark", "is_local": True, "room": "SU_A20",
                                                           "x": 300, "y": 200, "width_tiles": 55, "height_tiles": 35,
                                                           "in_shortcut": False, "realized": True}])).encode(),
                               ("127.0.0.1", udp_port))
                items = [
                    {"id": f"bench-{i}", "species": "PinkLizard" if i % 2 == 0 else "Fly",
                     "room": "SU_A20", "region": "SU",
                     "x": round(100 + (i * 17 + frame_id * 5) % 800, 1),
                     "y": round(100 + (i * 23) % 500, 1),
                     "vx": 25.0, "vy": -8.0, "width_tiles": 55, "height_tiles": 35,
                     "alive": True, "realized": True, "in_shortcut": False, "in_den": False,
                     "precision": "precise"}
                    for i in range(creature_count)
                ]
                template = {
                    "protocol_version": 1, "type": "creatures_snapshot", "source": "simulator",
                    "game_version": "v1.11.8", "session_id": session, "sequence": seq,
                    "frame_id": frame_id, "scope": "realized", "campaign": "White",
                    "map_variant": "base", "status": "playing", "region": "SU", "truncated": False,
                }
                parts = chunk_creatures(template, items)
                seq += len(parts)
                packet_counts.append(len(parts))
                sent = time.perf_counter()
                for part in parts:
                    raw = json.dumps(part, separators=(",", ":")).encode()
                    max_bytes = max(max_bytes, len(raw))
                    udp.sendto(raw, ("127.0.0.1", udp_port))

                async def wait_frame(client):
                    while True:
                        state = json.loads(await client.recv())
                        cs = state.get("creatures_state") or {}
                        if cs.get("available") and cs.get("sequence", 0) >= seq - 1:
                            return (time.perf_counter() - sent) * 1000

                arrivals = await asyncio.wait_for(asyncio.gather(wait_frame(left), wait_frame(right)), timeout=4)
                timings.append(max(arrivals))
                deadline += 0.1
                await asyncio.sleep(max(0, deadline - time.perf_counter()))
    return {
        "creature_count": creature_count,
        "frames": frame_count,
        "udp_packets_per_frame": packet_counts[0] if packet_counts else 0,
        "max_udp_bytes": max_bytes,
        "p50_ms": round(statistics.median(timings), 2),
        "p95_ms": round(statistics.quantiles(timings, n=20)[18], 2) if len(timings) >= 2 else round(max(timings), 2),
        "max_ms": round(max(timings), 2),
    }


async def measure(host, port, udp_port, count):
    url = f"ws://{host}:{port}/ws/live"
    session = "benchmark-" + uuid4().hex
    timings = []
    async with connect(url, open_timeout=3) as left, connect(url, open_timeout=3) as right:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
            deadline = time.perf_counter()
            for sequence in range(1, count + 1):
                sample = packet(session, sequence, "snapshot", "benchmark", status="playing",
                                region="SU", campaign="White", map_variant="base",
                                players=[{"id": "benchmark", "is_local": True, "room": "SU_A22", "x": 381, "y": 250}])
                sent = time.perf_counter()
                udp.sendto(json.dumps(sample).encode(), ("127.0.0.1", udp_port))

                async def wait(client):
                    while True:
                        state = json.loads(await client.recv())
                        data = state["telemetry"]
                        if data and data["sequence"] == sequence and data["session_id"] == session:
                            return (time.perf_counter() - sent) * 1000

                arrivals = await asyncio.wait_for(asyncio.gather(wait(left), wait(right)), timeout=2)
                timings.append(max(arrivals))
                deadline += 0.1
                await asyncio.sleep(max(0, deadline - time.perf_counter()))
    output = {"host": host, "clients": 2, "sample_count": count, "freq_hz": 10, "cpu": platform.processor(),
              "p50_ms": round(statistics.median(timings), 2),
              "p95_ms": round(statistics.quantiles(timings, n=20)[18], 2), "max_ms": round(max(timings), 2)}
    return output


def memory(process):
    if sys.platform != "win32":
        return {}
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("page_faults", wintypes.DWORD)] + [
            (name, ctypes.c_size_t) for name in ("peak_working_set", "working_set", "quota_peak_paged", "quota_paged",
                                               "quota_peak_nonpaged", "quota_nonpaged", "pagefile", "peak_pagefile")
        ]

    counters = Counters()
    counters.size = ctypes.sizeof(counters)
    handle = wintypes.HANDLE(int(process._handle))
    if not ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.size):
        raise OSError("Could not read benchmark child memory counters")
    return {"working_set_mib": round(counters.working_set / 1024**2, 2),
            "peak_working_set_mib": round(counters.peak_working_set / 1024**2, 2)}


def launched_benchmark(args):
    cmd = [sys.executable, "-m", "server.app.main", "--port", str(args.port), "--udp-port", str(args.udp_port)]
    if args.host != "127.0.0.1":
        cmd += ["--lan", args.host]
    with subprocess.Popen(cmd, stdout=subprocess.DEVNULL) as process:
        try:
            for _ in range(30):
                if process.poll() is not None:
                    raise RuntimeError("Benchmark server did not start")
                try:
                    with socket.create_connection((args.host, args.port), timeout=0.15):
                        break
                except OSError:
                    time.sleep(0.1)
            output = asyncio.run(measure(args.host, args.port, args.udp_port, args.count))
            if args.creature_counts:
                counts = [int(x.strip()) for x in args.creature_counts.split(",") if x.strip()]
                output["creature_benchmarks"] = [
                    asyncio.run(measure_creatures(args.host, args.port, args.udp_port, n, max(20, min(50, args.count))))
                    for n in counts
                ]
            output.update(memory(process))
            return output
        finally:
            if process.poll() is None:
                process.terminate()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--udp-port", type=int, default=8766)
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--creature-counts", default="")
    parser.add_argument("--launch", action="store_true")
    args = parser.parse_args()
    if args.count < 2:
        parser.error("Count must be at least 2.")
    output = launched_benchmark(args) if args.launch else asyncio.run(measure(args.host, args.port, args.udp_port, args.count))
    print(json.dumps(output, indent=2))
