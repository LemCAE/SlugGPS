import argparse
import itertools
import json
import math
from pathlib import Path
import socket
import time
from uuid import uuid4

from server.app.maps import InstalledMapProvider
from tools.discovery import locate_game

ROOT = Path(__file__).resolve().parents[1]
FIXED_TRACE = (
    (8, "SU", "SU_A22", "playing"),
    (1, "SU", "SU_A22", "shortcut"),
    (6, "SU", "SU_A23", "playing"),
    (6, "HI", "HI_B04", "playing"),
    (3, "HI", "HI_B04", "paused"),
    (2, "HI", "HI_B04", "dead"),
    (4, "HI", "HI_S03", "playing"),
    (4, "HI", "UNKNOWN_ROOM", "playing"),
    (4, "XX", "XX_UNKNOWN", "playing"),
    (2, None, None, "menu"),
)


def packet(session, sequence, kind, version, **values):
    return {"protocol_version": 1, "source": "simulator", "game_version": version,
            "session_id": session, "sequence": sequence, "type": kind, **values}


def snapshot(provider, session, sequence, region, room, stage, tick, multiplayer, session_started_ms=None):
    data = provider.region("white", region) if region else None
    geometry = data["rooms"].get(room) if data else None
    width = geometry["width"] if geometry else None
    height = geometry["height"] if geometry else None
    position = stage not in ("shortcut", "menu")
    step = tick if stage == "playing" else 0
    x = round((width or 50) * 20 * (0.5 + 0.27 * math.sin(step / 12)), 2) if position else None
    y = round((height or 35) * 20 * (0.35 + 0.12 * math.sin(step / 15)), 2) if position else None
    player = {"id": "sim-local", "is_local": True, "region": region, "room": room, "x": x, "y": y,
              "width_tiles": width, "height_tiles": height, "alive": stage != "dead",
              "in_shortcut": stage == "shortcut", "realized": position, "food": 3, "food_required": 4, "food_max": 7}
    players = [player] if room else []
    if multiplayer and x is not None and geometry:
        players.append(dict(player, id="sim-peer", is_local=False, x=round(x * 0.8, 2), food=None))
    status = stage if stage in ("paused", "menu") else "playing"
    return packet(
        session, sequence, "snapshot", provider.version or "simulation", status=status,
        region=region, campaign="White" if region else None, game_mode="story" if region else None, map_variant="base",
        players=players, cycle=12, rain_remaining_seconds=max(0, 251 - tick / 10), rain_state="countdown",
        karma=2, karma_cap=4, shelter="SU_S01", session_started_ms=session_started_ms,
    )


def run(args, provider):
    if args.scenario == "tour":
        stages = FIXED_TRACE
    else:
        stages = ((20, args.region, args.room, "playing"),)
    interval = 1 / args.hz
    deadline = time.monotonic()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
        def send(value):
            udp.sendto(json.dumps(value, separators=(",", ":")).encode(), ("127.0.0.1", args.port))

        previous = None
        session = None
        sequence = 0
        started = 0
        try:
            for _ in range(1) if args.once else itertools.count():
                session = uuid4().hex
                sequence = 0
                started = max(started + 1, time.time_ns() // 1_000_000)
                send(packet(session, sequence, "hello", provider.version, status="loading", session_started_ms=started))
                for duration, region, room, stage in stages:
                    for tick in range(max(1, int(duration * args.hz))):
                        sequence += 1
                        sample = snapshot(provider, session, sequence, region, room, stage, tick, args.multi, started)
                        if not args.drop_every or sequence % args.drop_every:
                            send(sample)
                            if args.reorder_every and sequence % args.reorder_every == 0 and previous:
                                send(previous)
                        previous = sample
                        deadline += interval
                        time.sleep(max(0, deadline - time.monotonic()))
                send(packet(session, sequence + 1, "session_end", provider.version, status="ended", session_started_ms=started))
                session = None
        except KeyboardInterrupt:
            if session:
                send(packet(session, sequence + 1, "session_end", provider.version, status="ended", session_started_ms=started))


def main():
    parser = argparse.ArgumentParser(description="Send a fixed SlugGPS telemetry trace over loopback UDP")
    parser.add_argument("--scenario", choices=("room", "tour"), default="room")
    parser.add_argument("--region", default="SU")
    parser.add_argument("--room", default="SU_A22")
    parser.add_argument("--game")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--hz", type=int, default=10)
    parser.add_argument("--multi", action="store_true")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--drop-every", type=int, default=0)
    parser.add_argument("--reorder-every", type=int, default=0)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535 or not 1 <= args.hz <= 30 or min(args.drop_every, args.reorder_every) < 0:
        parser.error("Invalid port, frequency or fault interval")
    provider = InstalledMapProvider(locate_game(args.game), ROOT / "runtime/map-cache")
    print("SlugGPS simulator -> 127.0.0.1:" + str(args.port), flush=True)
    run(args, provider)


if __name__ == "__main__":
    main()
