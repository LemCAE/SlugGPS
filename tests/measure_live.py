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

from tools.simulator import packet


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
    parser.add_argument("--launch", action="store_true")
    args = parser.parse_args()
    if args.count < 2:
        parser.error("Count must be at least 2.")
    output = launched_benchmark(args) if args.launch else asyncio.run(measure(args.host, args.port, args.udp_port, args.count))
    print(json.dumps(output, indent=2))
