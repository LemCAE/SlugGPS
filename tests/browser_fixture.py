"""Start a loopback-only browser test fixture. All telemetry still goes through UDP."""
import argparse
import asyncio
from contextlib import asynccontextmanager, suppress
import json
from pathlib import Path
import socket

from fastapi import HTTPException
from fastapi.responses import HTMLResponse
import uvicorn

from server.app.main import Settings, create_app
from server.app.details import InstalledDetails
from server.app.maps import InstalledMapProvider
from tools.discovery import locate_game
from tools.simulator import snapshot

POSITIONS = {
    "initial": ("SU", "SU_A22", "playing"),
    "room": ("SU", "SU_A23", "playing"),
    "detail": ("SU", "SU_A20", "playing"),
    "detail-neighbor": ("SU", "SU_A35", "playing"),
    "region": ("HI", "HI_B04", "playing"),
    "industrial-route": ("HI", "HI_C04", "playing"),
    "pause": ("HI", "HI_B04", "paused"),
    "shortcut": ("HI", "HI_B04", "shortcut"),
    "shortcut-moving": ("SU", "SU_A20", "shortcut"),
    "shortcut-waiting": ("SU", "SU_A35", "shortcut"),
    "shortcut-emerged": ("SU", "SU_A35", "playing"),
    "unknown-room": ("HI", "HI_UNKNOWN", "playing"),
    "unknown-region": ("XX", "XX_UNKNOWN", "playing"),
    "stop": None,
}


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--port", type=int, default=18770)
    args.add_argument("--game")
    args = args.parse_args()
    provider = InstalledMapProvider(locate_game(args.game), Path("runtime/map-cache"))
    if not provider.version or not provider.region("white", "SU"):
        raise SystemExit("Browser evidence requires an installed Rain World map")
    shortcut_room = provider.region("white", "SU")["rooms"]["SU_A20"]
    exit_node = next(node for node in InstalledDetails(provider).room_detail("white", "SU", "SU_A20")["markers"]
                     if node["id"] == "3:2")
    app = create_app(provider, Settings(udp_port=0))
    base = app.router.lifespan_context
    stage = "initial"
    sequence = 0

    @asynccontextmanager
    async def lifespan(application):
        async with base(application):
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
                target = ("127.0.0.1", application.state.udp_port)

                async def emit():
                    nonlocal sequence
                    while True:
                        sequence += 1
                        active = POSITIONS[stage]
                        if active:
                            packet = snapshot(provider, "browser-test", sequence, *active, sequence, False)
                            if stage == "industrial-route":
                                room = provider.region("downpour-white", "HI")["rooms"]["HI_C04"]
                                packet["map_variant"] = "downpour"
                                packet["players"][0].update(width_tiles=room["width"], height_tiles=room["height"])
                            elif stage == "shortcut-moving":
                                y, x = exit_node["path"][sequence % len(exit_node["path"])]
                                packet["players"][0].update(realized=True, width_tiles=shortcut_room["width"],
                                                           height_tiles=shortcut_room["height"],
                                                           shortcut_tile_x=int(x - shortcut_room["x"]),
                                                           shortcut_tile_y=int(y - shortcut_room["y"]))
                            udp.sendto(json.dumps(packet).encode(), target)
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
        nonlocal stage
        if name not in POSITIONS:
            raise HTTPException(404)
        stage = name
        return {"stage": stage}

    uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False, timeout_graceful_shutdown=2)


if __name__ == "__main__":
    main()
