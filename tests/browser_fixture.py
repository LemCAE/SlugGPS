"""Start a loopback-only browser test fixture. All telemetry still goes through UDP."""
import argparse
import asyncio
from contextlib import asynccontextmanager, suppress
import json
import math
from pathlib import Path
import socket
from tempfile import TemporaryDirectory

from fastapi import HTTPException
from fastapi.responses import HTMLResponse
import uvicorn

from server.app.main import Settings, create_app
from server.app.details import InstalledDetails
from server.app.maps import InstalledMapProvider
from tools.discovery import locate_game
from tools.simulator import creature_packets, snapshot

POSITIONS = {
    "initial": ("SU", "SU_A22", "playing"),
    "room": ("SU", "SU_A23", "playing"),
    "detail": ("SU", "SU_A20", "playing"),
    "detail-neighbor": ("SU", "SU_A35", "playing"),
    "region": ("HI", "HI_B04", "playing"),
    "industrial-route": ("HI", "HI_C04", "playing"),
    "industrial-wake": ("HI", "HI_C04", "playing"),
    "pause": ("HI", "HI_B04", "paused"),
    "shortcut": ("HI", "HI_B04", "shortcut"),
    "shortcut-moving": ("SU", "SU_A20", "shortcut"),
    "shortcut-waiting": ("SU", "SU_A35", "shortcut"),
    "shortcut-no-flag": ("SU", "SU_A35", "shortcut"),
    "shortcut-arrival": ("SU", "SU_A35", "shortcut"),
    "shortcut-emerged": ("SU", "SU_A35", "playing"),
    "follow-idle": ("SU", "SU_A20", "playing"),
    "follow-small": ("SU", "SU_A20", "playing"),
    "follow-edge": ("SU", "SU_A20", "playing"),
    "hibernate": ("SU", "SU_A35", "playing"),
    "save-menu": (None, None, "menu"),
    "unknown-room": ("HI", "HI_UNKNOWN", "playing"),
    "unknown-region": ("XX", "XX_UNKNOWN", "playing"),
    "creatures-su": ("SU", "SU_A20", "playing"),
    "creatures-su-abstract": ("SU", "SU_A20", "playing"),
    "creatures-su-dead": ("SU", "SU_A20", "playing"),
    "creatures-su-pipe": ("SU", "SU_A20", "playing"),
    "creatures-hi": ("HI", "HI_B04", "playing"),
    "creatures-legacy": ("SU", "SU_A20", "playing"),
    "stop": None,
}


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--port", type=int, default=18770)
    args.add_argument("--game")
    args.add_argument("--snapshot", type=Path, help="build a test atlas from the offline snapshot")
    args = args.parse_args()
    if args.snapshot:
        from tests.browser_snapshot import build_snapshot_fixture

        fixture = TemporaryDirectory()
        fixture_root = Path(fixture.name)
        build_snapshot_fixture(args.snapshot, fixture_root)
        provider = InstalledMapProvider(fixture_root, fixture_root / "cache")
    else:
        provider = InstalledMapProvider(locate_game(args.game), Path("runtime/map-cache"))
    if not provider.version or not provider.region("white", "SU"):
        raise SystemExit("Browser evidence requires an installed Rain World map")
    shortcut_room = provider.region("white", "SU")["rooms"]["SU_A20"]
    exit_node = next(node for node in InstalledDetails(provider).room_detail("white", "SU", "SU_A20")["markers"]
                     if node["id"] == "3:2")
    app = create_app(provider, Settings(udp_port=0))
    base = app.router.lifespan_context
    stage = "initial"
    session_number = 0
    sequence = 0
    creature_seq = 0
    creature_frame = 0

    def emit_creatures(udp, target, session_id, region_code, room_name, active_stage, tick):
        nonlocal creature_seq, creature_frame
        if active_stage == "creatures-legacy":
            return
        creature_frame += 1
        r_pkts = creature_packets(provider, session_id, creature_seq + 1, creature_frame,
                                  region_code, room_name, "playing", tick, scope="realized")
        a_pkts = creature_packets(provider, session_id, creature_seq + 10, creature_frame,
                                  region_code, room_name, "playing", tick, scope="abstract")
        if active_stage == "creatures-su":
            # Put an abstract GreenLizard in SU_A20 too (and one in SU_A35) so single-room comparison shows both.
            su_a20 = provider.region("white", "SU")["rooms"]["SU_A20"]
            a_pkts[0]["creatures"].append({
                "id": "sim-creature-blue-abs", "species": "BlueLizard", "room": "SU_A20", "region": "SU",
                "width_tiles": su_a20["width"], "height_tiles": su_a20["height"],
                "tile_x": 14, "tile_y": 14, "alive": True, "realized": False,
                "in_shortcut": False, "in_den": False, "precision": "tile", "body_size": 1.0,
            })
        elif active_stage == "creatures-su-abstract":
            # PinkLizard becomes abstract in SU_A20, GreenLizard becomes realized in SU_A35
            r_pkts[0]["creatures"] = [c for c in r_pkts[0]["creatures"] if c["id"] != "sim-creature-pink-1"]
            su_a20 = provider.region("white", "SU")["rooms"]["SU_A20"]
            su_a35 = provider.region("white", "SU")["rooms"]["SU_A35"]
            a_pkts[0]["creatures"] = [
                {"id": "sim-creature-pink-1", "species": "PinkLizard", "room": "SU_A20", "region": "SU",
                 "width_tiles": su_a20["width"], "height_tiles": su_a20["height"],
                 "tile_x": 20, "tile_y": 12, "alive": True, "realized": False,
                 "in_shortcut": False, "in_den": False, "precision": "tile", "body_size": 1.1},
                {"id": "sim-creature-vulture-abs", "species": "Vulture", "room": "SU_A22", "region": "SU",
                 "alive": True, "realized": False, "in_shortcut": False, "in_den": True,
                 "precision": "room", "body_size": 2.2},
            ]
            r_pkts[0]["creatures"].append({
                "id": "sim-creature-green-abs", "species": "GreenLizard", "room": "SU_A35", "region": "SU",
                "x": 240.0, "y": 180.0, "vx": 35.0, "vy": 0.0,
                "width_tiles": su_a35["width"], "height_tiles": su_a35["height"],
                "alive": True, "realized": True, "in_shortcut": False, "in_den": False,
                "precision": "precise", "body_size": 1.3,
            })
        elif active_stage == "creatures-su-dead":
            for c in r_pkts[0]["creatures"]:
                if c["id"] == "sim-creature-pink-1":
                    c["alive"] = False
                    c["vx"] = 0.0
                    c["vy"] = 0.0
            r_pkts[0]["creatures"] = [c for c in r_pkts[0]["creatures"] if c["id"] != "sim-creature-unknown-1"]
        elif active_stage == "creatures-su-pipe":
            su_a20 = provider.region("white", "SU")["rooms"]["SU_A20"]
            for c in r_pkts[0]["creatures"]:
                if c["id"] == "sim-creature-pink-1":
                    c.update(in_shortcut=True, precision="tile", x=None, y=None, vx=None, vy=None,
                             shortcut_tile_x=41, shortcut_tile_y=20,
                             width_tiles=su_a20["width"], height_tiles=su_a20["height"])

        for pkt in (*r_pkts, *a_pkts):
            creature_seq = max(creature_seq, pkt["sequence"])
            udp.sendto(json.dumps(pkt).encode(), target)

    @asynccontextmanager
    async def lifespan(application):
        async with base(application):
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
                target = ("127.0.0.1", application.state.udp_port)

                async def emit():
                    nonlocal sequence
                    last_playing = None
                    while True:
                        sequence += 1
                        active = POSITIONS[stage]
                        if active:
                            session_id = f"browser-test-{session_number}"
                            packet = snapshot(provider, session_id, sequence, *active, sequence, False)
                            if stage in ("industrial-route", "industrial-wake"):
                                room = provider.region("downpour-white", "HI")["rooms"]["HI_C04"]
                                packet["map_variant"] = "downpour"
                                packet["players"][0].update(width_tiles=room["width"], height_tiles=room["height"])
                            elif stage == "shortcut-moving":
                                y, x = exit_node["path"][sequence % len(exit_node["path"])]
                                packet["players"][0].update(realized=True, width_tiles=shortcut_room["width"],
                                                           height_tiles=shortcut_room["height"],
                                                           shortcut_tile_x=int(x - shortcut_room["x"]),
                                                           shortcut_tile_y=int(y - shortcut_room["y"]))
                            elif stage == "shortcut-no-flag":
                                packet["players"][0]["in_shortcut"] = None
                            elif stage == "shortcut-arrival":
                                x, y = exit_node["target"]["tile"]
                                packet["players"][0].update(realized=True, shortcut_tile_x=x, shortcut_tile_y=y)
                            elif stage.startswith("follow-"):
                                player = packet["players"][0]
                                center_x = player["width_tiles"] * 10
                                player["x"] = {"follow-idle": center_x,
                                               "follow-small": center_x + 50 * math.sin(sequence / 2),
                                               "follow-edge": player["width_tiles"] * 19}[stage]
                                player["y"] = player["height_tiles"] * 7
                            if stage == "hibernate":
                                packet = dict(last_playing or packet, session_id=session_id, sequence=sequence,
                                              status="hibernating", rain_remaining_seconds=None, rain_state=None)
                            elif stage == "save-menu":
                                packet.update(rain_remaining_seconds=None, rain_state=None)
                            elif packet["status"] == "playing":
                                last_playing = packet
                            udp.sendto(json.dumps(packet).encode(), target)
                            if stage.startswith("creatures-"):
                                emit_creatures(udp, target, session_id, active[0], active[1], stage, sequence)
                        await asyncio.sleep(0.1)

                sender = asyncio.create_task(emit())
                try:
                    yield
                finally:
                    sender.cancel()
                    with suppress(asyncio.CancelledError):
                        await sender

    app.router.lifespan_context = lifespan

    @app.get("/__test/preferences", response_class=HTMLResponse)
    async def preferences_page():
        return '<!doctype html><title>Test setup</title><link rel="icon" href="data:,">'

    @app.post("/__test/stage/{name}")
    async def select_stage(name: str):
        nonlocal stage, session_number
        if name not in POSITIONS:
            raise HTTPException(404)
        if name != stage and ("save-menu" in (stage, name) or stage == "hibernate"):
            session_number += 1
        stage = name
        return {"stage": stage}

    uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False, timeout_graceful_shutdown=2)


if __name__ == "__main__":
    main()
