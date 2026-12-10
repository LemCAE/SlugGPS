import asyncio
import time
from collections import OrderedDict
from dataclasses import dataclass

from .creatures import CreatureStore
from .protocol import CreatureSnapshot, Telemetry, decode


@dataclass
class Received:
    packet: Telemetry
    at: float


class Sessions:
    def __init__(self, stale=1.5, disconnect=6.0, clock=time.monotonic):
        self.stale = stale
        self.disconnect = disconnect
        self.clock = clock
        self.active: dict[str, Received] = {}
        self.retired: OrderedDict[tuple[str, str], None] = OrderedDict()
        self.creatures = CreatureStore(clock=clock, realized_disconnect=disconnect)
        self.accepted = 0
        self.rejected = 0
        self.ignored = 0
        self.changed = asyncio.Event()

    def _wake(self):
        event = self.changed
        self.changed = asyncio.Event()
        event.set()

    def receive(self, data: bytes):
        try:
            packet = decode(data)
        except (ValueError, RecursionError):
            self.rejected += 1
            return
        if isinstance(packet, CreatureSnapshot):
            if self.creatures.receive(packet, self):
                self._wake()
            return
        now = self.clock()
        key = packet.source, packet.session_id
        old = self.active.get(packet.source)
        if key in self.retired or (
            old and old.packet.session_id == packet.session_id
            and (packet.sequence <= old.packet.sequence or old.packet.type == "session_end")
        ) or (
            old and old.packet.session_id != packet.session_id and packet.type == "session_end"
        ) or (
            old and old.packet.session_id != packet.session_id and packet.session_started_ms is not None
            and old.packet.session_started_ms is not None and packet.session_started_ms <= old.packet.session_started_ms
        ):
            self.ignored += 1
            return
        if old and old.packet.session_id != packet.session_id:
            self.retired[(packet.source, old.packet.session_id)] = None
            if len(self.retired) > 128:
                self.retired.popitem(last=False)
        self.active[packet.source] = Received(packet, now)
        self.creatures.on_session_update(packet.source, packet.session_id, packet.status, packet.region, self.retired)
        self.accepted += 1
        self._wake()

    def active_received(self):
        received = self.active.get("game")
        demo = self.active.get("simulator")
        if demo and (
            not received
            or (self.clock() - received.at >= self.disconnect and self.clock() - demo.at < self.disconnect)
        ):
            received = demo
        return received

    def state(self):
        received = self.active_received()
        if not received:
            return {"connection": "disconnected", "age_seconds": None, "telemetry": None}
        age = self.clock() - received.at
        connection = (
            "disconnected" if age >= self.disconnect else "stale" if age >= self.stale else "live"
        )
        return {
            "connection": connection,
            "age_seconds": round(age, 3),
            "telemetry": received.packet.model_dump(mode="json"),
        }

    def creatures_state(self):
        received = self.active_received()
        if not received:
            return self.creatures.snapshot(None, None)
        age = self.clock() - received.at
        if age >= self.disconnect or received.packet.status in ("menu", "ended", "hibernating"):
            return self.creatures.snapshot(None, None)
        return self.creatures.snapshot(received.packet.source, received.packet.session_id, received.packet.region)


class Receiver(asyncio.DatagramProtocol):
    def __init__(self, sessions):
        self.sessions = sessions

    def datagram_received(self, data, address):
        self.sessions.receive(data)
