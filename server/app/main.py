import argparse
import asyncio
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from uuid import uuid4
import hmac
import ipaddress
import json
import logging
import os
from pathlib import Path
import re
import socket
from sqlite3 import Error as SQLiteError
import subprocess
import sys
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
import uvicorn

from tools.discovery import locate_game
from .details import InstalledDetails, SAFE_SYMBOL, preview_den
from .live import Receiver, Sessions
from .world import overview
from .maps import InstalledMapProvider, map_choice
from .route_worker import Engine, LegacyRoute, ExperimentalRoute, RouteWorker
from concurrent.futures.process import BrokenProcessPool
from .route_planner import CostWeights, Goal, Location, Options, RoomId

ROOT = Path(__file__).resolve().parents[2]
PRIVATE = tuple(ipaddress.ip_network(network) for network in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
TOKEN = re.compile(r"^[A-Za-z0-9_-]{12,128}$")
LOG = logging.getLogger("uvicorn.error")


@dataclass(frozen=True)
class Settings:
    udp_port: int = 8766
    token: str | None = None
    stale: float = 1.5
    disconnect: float = 6.0
    prewarm: bool = False
    watch_ui: bool = False
    advertise: tuple[str, int] | None = None


def same_origin(headers, scheme):
    origin = headers.get("origin")
    if not origin:
        return True
    try:
        url = urlsplit(origin)
        http_scheme = {"ws": "http", "wss": "https"}.get(scheme, scheme)
        return url.scheme == http_scheme and url.netloc.lower() == headers.get("host", "").lower()
    except ValueError:
        return False


def equal_token(expected, supplied):
    return expected is None or (
        supplied is not None and TOKEN.fullmatch(supplied) and hmac.compare_digest(expected, supplied)
    )


def create_app(provider, settings=Settings(), *, route_planner=None):
    sessions = Sessions(settings.stale, settings.disconnect)
    details = InstalledDetails(provider)
    worker = route_planner if isinstance(route_planner, RouteWorker) else None
    engine = worker or Engine(provider, details, route_planner)

    def plan(request):
        try:
            return engine.plan(request)
        except (BrokenProcessPool, TimeoutError) as error:
            raise HTTPException(503, "route_worker_unavailable") from error

    lag = {"latest_ms": 0, "peak_ms": 0}

    async def monitor():
        loop = asyncio.get_running_loop()
        while True:
            target = loop.time() + 0.25
            await asyncio.sleep(0.25)
            lag["latest_ms"] = max(0, round((loop.time() - target) * 1000))
            lag["peak_ms"] = max(lag.values())

    async def prewarm():
        previous = None
        while True:
            await asyncio.sleep(1)
            received = sessions.active_received()
            if not received or sessions.state()["connection"] != "live":
                continue
            packet = received.packet
            if not packet.region or packet.status != "playing":
                continue
            map_id, code = map_choice(packet.campaign, packet.map_variant), packet.region.upper()
            if previous == (map_id, code):
                continue
            previous = map_id, code
            try:
                region = await asyncio.to_thread(provider.region, map_id, code)
                if not region or not region.get("flat"):
                    continue
                neighbors = {partner for room in region["rooms"] if room.startswith("GATE_")
                             if (partner := provider.resolve_gate_partner(map_id, code, room))
                             and provider.files(map_id, partner)}
                for target in [code, *sorted(neighbors)]:
                    await asyncio.sleep(1)
                    latest = sessions.active_received()
                    if not latest or latest.packet.region != packet.region or latest.packet.campaign != packet.campaign:
                        break
                    await asyncio.to_thread(details.flat_image, map_id, target, "light-walls")
            except (OSError, ValueError, KeyError):
                LOG.exception("Map prewarm failed for %s/%s", map_id, code)

    @asynccontextmanager
    async def lifespan(app):
        transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
            lambda: Receiver(sessions), local_addr=("127.0.0.1", settings.udp_port)
        )
        app.state.udp_port = transport.get_extra_info("sockname")[1]
        LOG.info("SlugGPS UDP listening on 127.0.0.1:%s", app.state.udp_port)
        registration = None
        if settings.advertise and sys.platform == "win32":
            from .lan_discovery import advertise
            registration = advertise(*settings.advertise)
        watchers = [asyncio.create_task(monitor())]
        if worker:
            watchers.append(asyncio.create_task(worker.watch(ROOT / "runtime/route-reload.json")))
        if settings.prewarm:
            watchers.append(asyncio.create_task(prewarm()))
        try:
            yield
        finally:
            transport.close()
            if registration:
                await asyncio.to_thread(registration.close)
            for watcher in watchers:
                watcher.cancel()
            await asyncio.gather(*watchers, return_exceptions=True)

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.sessions = sessions
    app.state.clients = 0

    @app.middleware("http")
    async def verify_http(request: Request, call_next):
        if request.url.path.startswith("/api/"):
            if not same_origin(request.headers, request.url.scheme):
                return JSONResponse({"detail": "invalid_origin"}, status_code=403)
            auth = request.headers.get("authorization", "").removeprefix("Bearer ")
            if not equal_token(settings.token, auth):
                return JSONResponse({"detail": "token_required"}, status_code=401,
                                    headers={"Cache-Control": "no-store"})
        loop = asyncio.get_running_loop()
        start = loop.time()
        response = await call_next(request)
        if request.url.path.startswith("/api/maps"):
            elapsed = (loop.time() - start) * 1000
            response.headers["Server-Timing"] = f"app;dur={elapsed:.1f}"
            if elapsed >= 500:
                LOG.warning("Slow map response %s %.0f ms", request.url.path, elapsed)
        # Revalidate the UI together, without invalidating cached map images.
        if request.url.path in ("/", "/web/index.html") or request.url.path.startswith(("/web/styles/", "/web/src/")):
            response.headers["Cache-Control"] = "no-cache"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    def current():
        state = sessions.state()
        sample = state["telemetry"]
        if sample is None:
            state["creatures_state"] = sessions.creatures_state()
            return state
        map_id = map_choice(sample["campaign"], sample["map_variant"])
        state["map_id"] = map_id
        model = sessions.active[sample["source"]].packet
        for player, original in zip(sample["players"], model.players):
            code = (original.region or sample["region"] or "").upper()
            try:
                player["mapping"] = provider.resolve(map_id, code, original, sample["game_version"])
                if sample["status"] == "hibernating" and player["mapping"]["precision"] in ("position", "shortcut"):
                    player["mapping"]["precision"] = "held"
            except (OSError, ValueError) as exc:
                LOG.debug("Map lookup failed for %s/%s: %s", map_id, code, exc)
                player["mapping"] = {"precision": "unavailable"}
        creatures_state = sessions.creatures_state()
        sample_region = (sample["region"] or "").upper()
        for creature in creatures_state["creatures"]:
            code = (creature.get("region") or sample_region or "").upper()
            if not sample_region or code != sample_region:
                creature["mapping"] = {"precision": "unavailable", "reason": "region_mismatch"}
                continue
            try:
                creature["mapping"] = provider.resolve_creature(map_id, code, creature, sample["game_version"])
            except (OSError, ValueError) as exc:
                LOG.debug("Creature map lookup failed for %s/%s: %s", map_id, code, exc)
                creature["mapping"] = {"precision": "unavailable"}
        state["creatures_state"] = creatures_state
        return state

    instance = uuid4().hex

    def revision(paths):
        digest = sha256()
        for path in sorted(paths):
            stat = path.stat()
            digest.update(f"{path.name}:{stat.st_mtime_ns}:{stat.st_size}".encode())
        return digest.hexdigest()[:16]

    @app.get("/api/versions")
    def versions():
        web = ROOT / "web"
        return JSONResponse({"instance": instance, "watch": settings.watch_ui,
                             "script": revision([web / "index.html", *(web / "src").rglob("*.js")]),
                             "style": revision((web / "styles").rglob("*.css")),
                             "planner": getattr(route_planner, "revision", instance)},
                            headers={"Cache-Control": "no-store"})

    @app.get("/api/health")
    async def health():
        received = sessions.active_received()
        source = received.packet.source if received else None
        session_id = received.packet.session_id if received else None
        return {"ok": True, "udp_bind": "127.0.0.1", "udp_port": app.state.udp_port, "map_version": provider.version,
                "map_count": sum(item["region_count"] > 0 for item in provider.maps()),
                "event_loop": lag.copy(), "flat_cache": {**details.cached_flat.cache_info()._asdict(), "disk_hits": details.disk_hits},
                "accepted": sessions.accepted, "rejected": sessions.rejected,
                "ignored": sessions.ignored, "connection": sessions.state()["connection"],
                "creatures": sessions.creatures.diagnostics(source, session_id)}

    @app.get("/api/state")
    async def state():
        return JSONResponse(current(), headers={"Cache-Control": "no-store"})

    @app.get("/api/maps")
    def maps():
        return provider.maps()

    @app.get("/api/maps/{map_id}/world")
    @lru_cache(maxsize=4)
    def world(map_id: str):
        items = provider.regions(map_id)
        if not items:
            raise HTTPException(404, "unknown_map")
        return overview(provider, map_id, items)

    @app.get("/api/maps/{map_id}/regions")
    def regions(map_id: str):
        items = provider.regions(map_id)
        if items is None:
            raise HTTPException(404, "unknown_map")
        return items

    @app.get("/api/maps/{map_id}/search")
    def search(map_id: str, q: str, region: str = ""):
        items = provider.regions(map_id)
        if items is None:
            raise HTTPException(404, "unknown_map")
        needle = q.strip().casefold()[:96]
        if not needle:
            return []
        matches = [{"region": item["id"], "name": item["name"]}
                   for item in items if any(needle in item[key].casefold() for key in ("id", "name", "english"))]
        # Room IDs usually start with their region. Always search the current region and gate names too.
        for item in sorted(items, key=lambda entry: entry["id"] != region.upper()):
            if len(matches) >= 15:
                break
            data = get_region(map_id, item["id"])
            matches.extend({"region": item["id"], "room": name} for name in data["rooms"] if needle in name.casefold())
        return matches[:15]

    def get_region(map_id, code):
        try:
            result = provider.region(map_id, code.upper())
        except (OSError, ValueError) as exc:
            LOG.warning("Map load failed for %s/%s: %s", map_id, code, exc)
            raise HTTPException(503, "map_data_invalid") from exc
        if result is None:
            raise HTTPException(404, "unknown_region")
        return result

    @app.get("/api/maps/{map_id}/regions/{code}")
    def region(map_id: str, code: str):
        data = get_region(map_id, code)
        return {**data, "echoes": details.echoes(map_id, code.upper())}

    @app.get("/api/maps/{map_id}/regions/{code}/details")
    def room_details(map_id: str, code: str, rooms: str, view: str = "detail"):
        code = code.upper()
        region = get_region(map_id, code)
        names = list(dict.fromkeys(part.strip().upper() for part in rooms.split(",") if part.strip()))
        if view not in {"browse", "detail"} or not names or len(names) > 20 or len(rooms) > 1500:
            raise HTTPException(400, "invalid_room_detail_selection")
        result = {}
        for name in names:
            if name not in region["rooms"]:
                continue
            value = details.room_detail(map_id, code, name)
            if view == "browse" and value["available"]:
                value = {"available": True, "tags": value["tags"], "anchor": value["anchor"],
                         "markers": [{key: marker[key] for key in ("id", "kind", "tile", "point", "target")}
                                     for marker in value["markers"]
                                     if marker["kind"] in {"exit", "gate_crossing", "sealed"}],
                         "objects": [obj for obj in value["objects"] if obj["group"] in {"toll", "merchant"}]}
            result[name] = value
        payload = {"region": code, "map_id": map_id, "view": view, "rooms": result}
        if view == "detail":
            if region["source"] == "community_preview":
                payload["offscreen"] = [preview_den(den) for den in region["preview_offscreen"]]
            else:
                _, _, spawns = details.world(map_id, code)
                payload["offscreen"] = [{"den": index, "entries": entries}
                                         for index, entries in spawns.get("OFFSCREEN", {}).items()]
        return payload

    @app.get("/api/map-symbols")
    def symbol_catalog():
        catalog = details.symbols()
        return {key: value for key, value in catalog.items() if key not in {"files", "source_metadata_sha256"}}

    @app.get("/map-symbols/{name}.png")
    def map_symbol(name: str):
        if not SAFE_SYMBOL.fullmatch(name) or name not in details.symbols().get("files", {}):
            raise HTTPException(404, "unknown_map_symbol")
        path = details.symbol_root / f"{name}.png"
        if not path.is_file():
            raise HTTPException(404, "unknown_map_symbol")
        display = details.symbol_root / "display" / path.name
        return FileResponse(display if display.is_file() else path, media_type="image/png",
                            headers={"Cache-Control": "public, max-age=3600"})

    @app.get("/api/maps/{map_id}/regions/{code}/layers/{layer}.png")
    def layer_image(map_id: str, code: str, layer: int, palette: Literal["light-walls", "dark-walls"] = "light-walls"):
        try:
            file = provider.layer_image(map_id, code.upper(), layer, palette)
        except (OSError, ValueError) as exc:
            LOG.warning("Map image failed for %s/%s/%d: %s", map_id, code, layer, exc)
            raise HTTPException(503, "map_image_failed") from exc
        if file is None:
            raise HTTPException(404, "unknown_layer")
        return FileResponse(file, media_type="image/png",
                            headers={"Cache-Control": "private, max-age=3600", "X-SlugGPS-Wall-Palette": palette})

    @app.get("/api/maps/{map_id}/regions/{code}/layers/flat.svg")
    def flat_image(map_id: str, code: str, palette: Literal["light-walls", "dark-walls"] = "light-walls"):
        get_region(map_id, code)
        svg = details.flat_image(map_id, code.upper(), palette)
        if svg is None:
            raise HTTPException(404, "unknown_layer")
        return Response(svg, media_type="image/svg+xml",
                        headers={"Cache-Control": "private, no-cache", "X-SlugGPS-Wall-Palette": palette})

    @app.get("/api/route")
    def route(map_id: str, region: str, start: str, target: str, target_region: str | None = None,
              start_tile_x: int | None = Query(default=None, ge=0), start_tile_y: int | None = Query(default=None, ge=0),
              mode: Literal["legacy", "experimental"] = "legacy",
              start_slot: int | None = Query(default=None, ge=0), target_slot: int | None = Query(default=None, ge=0),
              target_tile_x: int | None = Query(default=None, ge=0), target_tile_y: int | None = Query(default=None, ge=0),
              start_pose: str | None = Query(default=None, min_length=1, max_length=32),
              target_pose: str | None = Query(default=None, min_length=1, max_length=32),
              allow_unknown: bool = False, condition: list[str] = Query(default=[]),
              throwables: int = Query(default=0, ge=0, le=2),
              per_game_unit: float = Query(default=0.05, ge=0, le=1e6),
              per_second: float = Query(default=1.0, ge=0, le=1e6),
              per_risk_point: float = Query(default=4.0, ge=0, le=1e6),
              crossing_cost: float = Query(default=1.0, ge=0, le=1e6),
              missing_metrics_cost: float = Query(default=2.0, ge=0, le=1e6),
              estimated_cost: float = Query(default=1.0, ge=0, le=1e6),
              unknown_cost: float = Query(default=25.0, ge=0, le=1e6)):
        start_region = region.upper()
        target_region = (target_region or start_region).upper()
        if mode == "experimental":
            if route_planner is None:
                raise HTTPException(503, "experimental_route_snapshot_not_configured")
            origin = route_location(RoomId(map_id, start_region, start.upper()),
                                    start_slot, start_tile_x, start_tile_y, start_pose)
            destination = route_location(RoomId(map_id, target_region, target.upper()),
                                         target_slot, target_tile_x, target_tile_y, target_pose)
            if target == "@shelter" and destination.kind != "room":
                raise HTTPException(422, "shelter_goal_requires_room_scope")
            weights = CostWeights(per_game_unit, per_second, per_risk_point, crossing_cost,
                                  missing_metrics_cost, estimated_cost, unknown_cost)
            options = Options(allow_unknown, frozenset(condition), throwables, weights)
            try:
                return plan(ExperimentalRoute(origin, Goal(destination, target == "@shelter"), options))
            except ValueError as error:
                code = str(error)
                if code == "experimental_route_snapshot_not_configured":
                    raise HTTPException(503, code) from error
                if code in ("unknown_room", "unknown_portal_slot"):
                    raise HTTPException(404, code) from error
                if code in ("invalid_route_position", "cross_campaign_route", "invalid_route_cost"):
                    raise HTTPException(422, code) from error
                LOG.warning("Experimental route data failed: %s", error)
                raise HTTPException(503, "experimental_route_data_failed") from error
            except (OSError, SQLiteError) as error:
                LOG.warning("Experimental route data failed: %s", error)
                raise HTTPException(503, "experimental_route_data_failed") from error
        if target == "@shelter":
            target_region = start_region
        start_data = get_region(map_id, start_region)
        target_data = get_region(map_id, target_region)
        if any(data["source"] == "community_preview" for data in (start_data, target_data)):
            raise HTTPException(409, "community_preview_no_route")
        try:
            start_tile = (start_tile_x, start_tile_y) if start_tile_x is not None and start_tile_y is not None else None
            return plan(LegacyRoute(map_id, start_region, start.upper(), target_region,
                                    target if target == "@shelter" else target.upper(), start_tile))
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.websocket("/ws/live")
    async def live(ws: WebSocket, hz: int | None = Query(default=None, ge=2, le=30)):
        protocols = ws.scope["subprotocols"]
        candidate = next((item[6:] for item in protocols if item.startswith("token.")), None)
        if not same_origin(ws.headers, ws.url.scheme) or not equal_token(settings.token, candidate):
            await ws.close(code=1008)
            return
        await ws.accept(subprotocol="sluggps.v1" if "sluggps.v1" in protocols else None)

        async def read_disconnect():
            while (await ws.receive())["type"] != "websocket.disconnect":
                pass

        app.state.clients += 1
        reader = asyncio.create_task(read_disconnect())
        previous = previous_transition = None
        next_frame = 0.0
        loop = asyncio.get_running_loop()
        try:
            while not reader.done():
                event = sessions.changed
                snapshot = current()
                sample = snapshot["telemetry"] or {}
                creatures = snapshot.get("creatures_state") or {}
                key = (sample.get("session_id"), sample.get("sequence"), snapshot["connection"],
                       creatures.get("available"), creatures.get("connection"), creatures.get("sequence"))
                timeout = 0.25
                if key != previous:
                    transition = (key[0], key[2], sample.get("source"), sample.get("status"), sample.get("region"),
                                  creatures.get("available"), creatures.get("connection"),
                                  tuple((player["id"], player["room"], player["in_shortcut"], player["alive"],
                                         player.get("mapping", {}).get("precision")) for player in sample.get("players", ())))
                    remaining = next_frame - loop.time()
                    if hz is None or transition != previous_transition or remaining <= 0:
                        await asyncio.wait_for(ws.send_json(snapshot), timeout=3)
                        previous, previous_transition = key, transition
                        if hz is not None:
                            next_frame = loop.time() + 1 / hz
                    else:
                        timeout = min(timeout, remaining)
                with suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(event.wait(), timeout=timeout)
        except (WebSocketDisconnect, OSError, asyncio.TimeoutError):
            pass
        finally:
            app.state.clients -= 1
            reader.cancel()
            with suppress(asyncio.CancelledError, WebSocketDisconnect):
                await reader

    @app.get("/", include_in_schema=False)
    async def index():
        return FileResponse(ROOT / "web/index.html", headers={"X-SlugGPS": f"1/{settings.udp_port}"})

    app.mount("/web", StaticFiles(directory=ROOT / "web"), name="web")
    return app


def route_location(room, slot, x, y, pose):
    if (x is None) != (y is None) or (slot is not None and x is not None):
        raise HTTPException(422, "route_location_requires_slot_or_tile_pair")
    if slot is not None:
        return Location.portal(room, slot, pose or "portal")
    if x is not None:
        return Location(room, "position", tile=(x, y), pose=pose)
    if pose is not None:
        raise HTTPException(422, "route_pose_requires_slot_or_tile")
    return Location(room)


def default_lan_ip():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.connect(("192.0.2.1", 9))
        return sock.getsockname()[0]


def main():
    parser = argparse.ArgumentParser(description="SlugGPS map service")
    parser.add_argument("--managed", action="store_true")
    parser.add_argument("--config", type=Path, default=ROOT / "runtime/config.json")
    parser.add_argument("--game")
    parser.add_argument("--lan", nargs="?", const="auto")
    parser.add_argument("--port", type=int)
    parser.add_argument("--udp-port", type=int)
    parser.add_argument("--route-snapshot", type=Path)
    parser.add_argument("--route-database", type=Path)
    parser.add_argument("--demo", choices=("room", "tour"))
    args = parser.parse_args()
    try:
        if args.route_database and not args.route_snapshot:
            raise ValueError("--route-database requires --route-snapshot")
        config = json.loads(args.config.read_text(encoding="utf-8-sig")) if args.config.is_file() else {}
        game = locate_game(args.game or config.get("game_directory"))
        provider = InstalledMapProvider(game, ROOT / "runtime/map-cache")
        token = os.getenv("SLUGGPS_TOKEN") or config.get("access_token")
        if token is not None and (not isinstance(token, str) or not TOKEN.fullmatch(token)):
            raise ValueError("Access token needs 12–128 characters: A-Z, a-z, 0-9, _, -")
        port = args.port if args.port is not None else config.get("http_port", 8765)
        udp_port = args.udp_port if args.udp_port is not None else config.get("udp_port", 8766)
        for number in (port, udp_port):
            if type(number) is not int or not 1 <= number <= 65535:
                raise ValueError("Ports must be integers from 1 to 65535")
        bind = "127.0.0.1"
        if args.lan:
            bind = default_lan_ip() if args.lan == "auto" else args.lan
            if not any(ipaddress.ip_address(bind) in network for network in PRIVATE):
                raise ValueError("LAN binding requires a private IPv4 address on this PC")
    except (OSError, ValueError, AttributeError, SQLiteError) as exc:
        parser.error(str(exc))
    print(f"SlugGPS  http://{bind}:{port}", flush=True)
    if not any(profile["region_count"] for profile in provider.maps()):
        print("Rain World maps unavailable. Set game_directory in runtime/config.json.", flush=True)
    route_planner = RouteWorker(provider, args.route_snapshot, args.route_database)
    simulator = None
    try:
        if args.demo:
            command = [sys.executable, "-m", "tools.simulator", "--port", str(udp_port), "--scenario", args.demo]
            if game:
                command.extend(["--game", str(game)])
            simulator = subprocess.Popen(command, cwd=ROOT)
        settings = Settings(udp_port=udp_port, token=token, prewarm=True,
                            watch_ui=config.get("watch_ui") is True,
                            advertise=(bind, port) if args.lan and config.get("discovery", True) else None)
        app = create_app(provider, settings, route_planner=route_planner)
        server = uvicorn.Server(uvicorn.Config(app, host=bind, port=port, ws_max_size=4096,
                                ws_max_queue=4, timeout_graceful_shutdown=2, proxy_headers=False, access_log=False))
        if args.managed:
            from .managed import run
            run(server, bind, port, udp_port)
        else:
            server.run()
    finally:
        route_planner.close()
        if simulator and simulator.poll() is None:
            simulator.terminate()
            simulator.wait(timeout=5)


if __name__ == "__main__":
    main()
