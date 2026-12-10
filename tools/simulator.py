import argparse
import itertools
import json
import math
from pathlib import Path
import socket
import time
from uuid import uuid4

from server.app.maps import InstalledMapProvider
from server.app.protocol import MAX_CREATURE_PARTS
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
MAX_CREATURE_DATAGRAM_BYTES = 6400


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


def chunk_creatures(template, items, max_bytes=MAX_CREATURE_DATAGRAM_BYTES, max_parts=MAX_CREATURE_PARTS):
    if not items:
        return [{**template, "sequence": template["sequence"], "part_index": 0, "part_count": 1,
                 "complete": True, "total_count": 0, "creatures": []}]
    header_bytes = len(json.dumps({**template, "part_index": max_parts - 1, "part_count": max_parts,
                                   "complete": True, "truncated": True, "total_count": len(items),
                                   "creatures": []}, separators=(",", ":")).encode()) + 16
    budget = max(512, max_bytes - header_bytes)
    chunks = []
    current = []
    used = 0
    truncated = bool(template.get("truncated", False))
    for item in items:
        size = len(json.dumps(item, separators=(",", ":")).encode()) + 1
        if current and used + size > budget:
            if len(chunks) + 1 >= max_parts:
                truncated = True
                break
            chunks.append(current)
            current = []
            used = 0
        if size > budget and not current:
            continue
        current.append(item)
        used += size
    if current and len(chunks) < max_parts:
        chunks.append(current)
    if not chunks:
        chunks.append([])
    total_emitted = sum(len(part) for part in chunks)
    truncated = truncated or total_emitted < len(items)
    part_count = len(chunks)
    return [{**template, "sequence": template["sequence"] + index, "part_index": index,
             "part_count": part_count, "complete": True, "truncated": truncated,
             "total_count": len(items), "creatures": part}
            for index, part in enumerate(chunks)]


def simulated_creatures(provider, region, room, stage, tick, extra_count=0):
    if not region or stage == "menu":
        return [], []
    data = provider.region("white", region)
    if not data or not data["rooms"]:
        return [], []
    rooms = data["rooms"]
    room_names = list(rooms.keys())
    focus = room if room in rooms else room_names[0]
    geom = rooms[focus]
    w, h = geom["width"], geom["height"]
    t = tick / 10.0
    dt_freeze = stage == "paused"

    def moving_coords(cx, cy, ax, ay, freq, phase=0.0):
        theta = (0.0 if dt_freeze else t * freq) + phase
        px = round(max(10.0, min(w * 20 - 10.0, w * 20 * cx + ax * math.sin(theta))), 1)
        py = round(max(10.0, min(h * 20 - 10.0, h * 20 * cy + ay * math.cos(theta))), 1)
        vx = 0.0 if dt_freeze else round(ax * freq * math.cos(theta), 1)
        vy = 0.0 if dt_freeze else round(-ay * freq * math.sin(theta), 1)
        return px, py, vx, vy

    realized = []
    px, py, vx, vy = moving_coords(0.45, 0.42, min(140.0, w * 5.0), min(50.0, h * 3.0), 0.7)
    realized.append({
        "id": "sim-creature-pink-1", "species": "PinkLizard", "room": focus, "region": region,
        "x": px, "y": py, "vx": vx, "vy": vy, "width_tiles": w, "height_tiles": h,
        "alive": stage != "dead", "realized": True, "in_shortcut": False, "in_den": False,
        "precision": "precise", "body_size": 1.1,
    })

    if w >= 6 and h >= 6:
        in_pipe = (tick // 25) % 4 == 1 and stage == "playing"
        if in_pipe:
            realized.append({
                "id": "sim-creature-scav-1", "species": "Scavenger", "room": focus, "region": region,
                "width_tiles": w, "height_tiles": h,
                "shortcut_tile_x": min(w - 1, max(0, w // 2)), "shortcut_tile_y": min(h - 1, max(0, h // 2)),
                "alive": True, "realized": True, "in_shortcut": True, "in_den": False,
                "precision": "tile", "body_size": 0.9,
            })
        else:
            sx, sy, svx, svy = moving_coords(0.65, 0.55, min(90.0, w * 4.0), min(45.0, h * 2.5), 0.95, 1.4)
            realized.append({
                "id": "sim-creature-scav-1", "species": "Scavenger", "room": focus, "region": region,
                "x": sx, "y": sy, "vx": svx, "vy": svy, "width_tiles": w, "height_tiles": h,
                "alive": True, "realized": True, "in_shortcut": False, "in_den": False,
                "precision": "precise", "body_size": 0.9,
            })

    for idx in range(4):
        fx, fy, fvx, fvy = moving_coords(0.3 + idx * 0.08, 0.65, 35.0, 28.0, 1.5, idx * 1.1)
        realized.append({
            "id": f"sim-creature-fly-{idx + 1}", "species": "Fly", "room": focus, "region": region,
            "x": fx, "y": fy, "vx": fvx, "vy": fvy, "width_tiles": w, "height_tiles": h,
            "alive": True, "realized": True, "in_shortcut": False, "in_den": False,
            "precision": "precise", "body_size": 0.2,
        })

    realized.append({
        "id": "sim-creature-unknown-1", "species": "ModMysteryBeast", "room": focus, "region": region,
        "x": round(w * 10.0, 1), "y": round(h * 10.0, 1), "vx": 15.0, "vy": 0.0,
        "width_tiles": w, "height_tiles": h, "alive": True, "realized": True,
        "in_shortcut": False, "in_den": False, "precision": "precise",
    })

    abstract = []
    other_rooms = [name for name in room_names if name != focus]
    if other_rooms:
        r1 = other_rooms[0]
        g1 = rooms[r1]
        abstract.append({
            "id": "sim-creature-green-abs", "species": "GreenLizard", "room": r1, "region": region,
            "width_tiles": g1["width"], "height_tiles": g1["height"],
            "tile_x": max(0, min(g1["width"] - 1, (tick // 5) % g1["width"])),
            "tile_y": max(0, min(g1["height"] - 1, g1["height"] // 2)),
            "alive": True, "realized": False, "in_shortcut": False, "in_den": False,
            "precision": "tile", "body_size": 1.3,
        })
        r2 = other_rooms[min(1, len(other_rooms) - 1)]
        g2 = rooms[r2]
        abstract.append({
            "id": "sim-creature-vulture-abs", "species": "Vulture", "room": r2, "region": region,
            "width_tiles": g2["width"], "height_tiles": g2["height"],
            "alive": True, "realized": False, "in_shortcut": False, "in_den": True,
            "precision": "room", "body_size": 2.2,
        })

    for idx in range(extra_count):
        target_name = room_names[idx % len(room_names)]
        rg = rooms[target_name]
        if idx % 3 == 0:
            realized.append({
                "id": f"sim-extra-{idx}", "species": "PinkLizard" if idx % 2 == 0 else "Spider",
                "room": target_name, "region": region,
                "x": round((idx * 37 % max(20, rg["width"] * 20 - 20)) + 10, 1),
                "y": round((idx * 53 % max(20, rg["height"] * 20 - 20)) + 10, 1),
                "vx": 22.0, "vy": -8.0, "width_tiles": rg["width"], "height_tiles": rg["height"],
                "alive": True, "realized": True, "in_shortcut": False, "in_den": False,
                "precision": "precise",
            })
        else:
            abstract.append({
                "id": f"sim-extra-{idx}", "species": "Centipede" if idx % 2 == 0 else "Scavenger",
                "room": target_name, "region": region,
                "width_tiles": rg["width"], "height_tiles": rg["height"],
                "tile_x": idx % rg["width"], "tile_y": (idx * 3) % rg["height"],
                "alive": True, "realized": False, "in_shortcut": False, "in_den": False,
                "precision": "tile",
            })
    return realized, abstract


def creature_packets(provider, session, sequence_start, frame_id, region, room, stage, tick,
                     scope="realized", extra_count=0, session_started_ms=None):
    realized, abstract = simulated_creatures(provider, region, room, stage, tick, extra_count=extra_count)
    items = realized if scope == "realized" else abstract
    status = stage if stage in ("paused", "menu") else "playing"
    template = {
        "protocol_version": 1, "type": "creatures_snapshot", "source": "simulator",
        "game_version": provider.version or "simulation", "session_id": session,
        "sequence": sequence_start, "session_started_ms": session_started_ms,
        "frame_id": frame_id, "scope": scope, "campaign": "White" if region else None,
        "map_variant": "base", "status": status, "region": region, "truncated": False,
    }
    return chunk_creatures(template, items)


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
        creature_seq = 0
        realized_frame = 0
        abstract_frame = 0
        started = 0
        try:
            for _ in range(1) if args.once else itertools.count():
                session = uuid4().hex
                sequence = 0
                creature_seq = 0
                realized_frame = 0
                abstract_frame = 0
                started = max(started + 1, time.time_ns() // 1_000_000)
                send(packet(session, sequence, "hello", provider.version, status="loading", session_started_ms=started))
                abstract_period = max(1, round(args.hz / 2))
                for duration, region, room, stage in stages:
                    for tick in range(max(1, int(duration * args.hz))):
                        sequence += 1
                        sample = snapshot(provider, session, sequence, region, room, stage, tick, args.multi, started)
                        if not args.drop_every or sequence % args.drop_every:
                            send(sample)
                            if args.reorder_every and sequence % args.reorder_every == 0 and previous:
                                send(previous)
                        previous = sample
                        if not args.no_creatures and stage != "menu":
                            realized_frame += 1
                            r_packets = creature_packets(
                                provider, session, creature_seq + 1, realized_frame, region, room, stage, tick,
                                scope="realized", extra_count=args.creature_count, session_started_ms=started,
                            )
                            creature_seq += len(r_packets)
                            for part in r_packets:
                                if args.drop_part_every and part["sequence"] % args.drop_part_every == 0:
                                    continue
                                send(part)
                            if tick % abstract_period == 0:
                                abstract_frame += 1
                                a_packets = creature_packets(
                                    provider, session, creature_seq + 1, abstract_frame, region, room, stage, tick,
                                    scope="abstract", extra_count=args.creature_count, session_started_ms=started,
                                )
                                creature_seq += len(a_packets)
                                for part in a_packets:
                                    if args.drop_part_every and part["sequence"] % args.drop_part_every == 0:
                                        continue
                                    send(part)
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
    parser.add_argument("--no-creatures", action="store_true")
    parser.add_argument("--creature-count", type=int, default=0)
    parser.add_argument("--drop-every", type=int, default=0)
    parser.add_argument("--drop-part-every", type=int, default=0)
    parser.add_argument("--reorder-every", type=int, default=0)
    args = parser.parse_args()
    if (not 1 <= args.port <= 65535 or not 1 <= args.hz <= 30
            or min(args.drop_every, args.drop_part_every, args.reorder_every, args.creature_count) < 0):
        parser.error("Invalid port, frequency, count or fault interval")
    provider = InstalledMapProvider(locate_game(args.game), ROOT / "runtime/map-cache")
    print("SlugGPS simulator -> 127.0.0.1:" + str(args.port), flush=True)
    run(args, provider)


if __name__ == "__main__":
    main()
