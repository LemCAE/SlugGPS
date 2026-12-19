"""One navigation engine per process. Only local configuration can replace it."""
import asyncio
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
import json
import logging
from multiprocessing import get_context
from pathlib import Path
from threading import Lock
from uuid import uuid4

from .details import InstalledDetails
from .maps import InstalledMapProvider, find_region_route
from .route_planner import Goal, Location, Options


@dataclass(frozen=True)
class LegacyRoute:
    map_id: str
    region: str
    room: str
    target_region: str
    target: str
    tile: tuple | None


@dataclass(frozen=True)
class ExperimentalRoute:
    origin: Location
    goal: Goal
    options: Options


class Engine:
    def __init__(self, provider, details, planner):
        self.provider = provider
        self.details = details
        self.planner = planner

    def plan(self, request):
        if isinstance(request, ExperimentalRoute):
            if self.planner is None:
                raise ValueError("experimental_route_snapshot_not_configured")
            return self.planner.plan(request.origin, request.goal, request.options)
        return find_region_route(self.provider, request.map_id, request.region, request.room,
                                 request.target_region, request.target, details=self.details, start_tile=request.tile)


def _initialize(game, cache, snapshot, database):
    global _engine
    provider = InstalledMapProvider(game, cache)
    planner = None
    if database and not snapshot:
        raise ValueError("route_database requires route_snapshot")
    if snapshot:
        from .route_data import load_planner
        planner = load_planner(Path(snapshot), Path(database) if database else None)
    _engine = Engine(provider, InstalledDetails(provider), planner)
    return len(provider.maps())


def _plan(request):
    return _engine.plan(request)


class RouteWorker:
    def __init__(self, provider, snapshot=None, database=None):
        self.settings = provider.game, provider.cache, snapshot, database
        self.lock = Lock()
        self.closed = False
        self.pool = None
        self.revision = ""
        self.replace(snapshot, database)

    def replace(self, snapshot, database):
        candidate = ProcessPoolExecutor(max_workers=1, mp_context=get_context("spawn"))
        try:
            candidate.submit(_initialize, *self.settings[:2], snapshot, database).result(timeout=60)
        except Exception:
            candidate.shutdown(wait=False, cancel_futures=True)
            raise
        with self.lock:
            if self.closed:
                candidate.shutdown(wait=False)
                return
            old, self.pool = self.pool, candidate
            self.revision = uuid4().hex
        if old:
            old.shutdown(wait=False)

    def plan(self, request):
        with self.lock:
            future = self.pool.submit(_plan, request)
        return future.result(timeout=60)

    def close(self):
        with self.lock:
            self.closed = True
        self.pool.shutdown(cancel_futures=True)

    async def watch(self, path):
        previous = None
        while True:
            await asyncio.sleep(2)
            try:
                if not path.is_file():
                    continue
                stamp = path.stat().st_mtime_ns
                if stamp == previous:
                    continue
                previous = stamp
                config = json.loads(path.read_text(encoding="utf-8-sig"))
                await asyncio.to_thread(self.replace, config.get("snapshot", self.settings[2]),
                                        config.get("database", self.settings[3]))
            except Exception:
                logging.exception("Rejected route update, retaining current worker")
