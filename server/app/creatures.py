from collections import OrderedDict
from dataclasses import dataclass, field
import time

from .details import group_species
from .protocol import CreatureSnapshot, MAX_CREATURE_PARTS

THREAT_POTENTIAL_DANGER = {
    "vulture", "kingvulture", "mirosvulture", "mirosbird", "daddylonglegs", "brotherlonglegs",
    "hunterdaddy", "terror", "terrorlonglegs", "motherlonglegs", "bigspider", "spitterspider",
    "motherspider", "dropbug", "centipede", "redcentipede", "centiwing", "aquapede", "aquacenti",
    "red", "green", "pink", "blue", "white", "black", "yellow", "cyan", "salamander",
    "polemimic", "tentacleplant", "bigeel", "leviathan", "leech", "sealeech", "jungleleech",
    "firebug", "stowaway", "templeguard", "inspector", "rattler", "loach", "rotloach",
}
THREAT_FOOD = {
    "fly", "batfly", "lanternmouse", "eggbug", "hazer", "vulturegrub", "smallcentipede",
    "smallneedleworm", "mothgrub", "frog",
}
THREAT_NEUTRAL = {
    "scavenger", "scavengerelite", "elitescavenger", "scavengerking", "kingscavenger",
    "scavengerdisciple", "scavengertemplar", "cicadaa", "cicadab", "snail", "jetfish",
    "deer", "tubeworm", "overseer", "garbageworm", "yeek", "slugnpc", "smallmoth", "bigmoth",
}


def threat_hint(species: str, relation: str | None) -> str:
    if relation == "friendly":
        return "friendly"
    if relation == "hostile":
        return "potential_danger"
    if relation == "fearful":
        return "neutral"
    key = "".join(ch for ch in species.lower() if ch.isalnum())
    if key.endswith("lizard") or key in THREAT_POTENTIAL_DANGER:
        return "potential_danger"
    if key in THREAT_FOOD:
        return "food"
    if key in THREAT_NEUTRAL:
        return "neutral"
    return "unknown"


@dataclass
class _InflightFrame:
    frame_id: int
    part_count: int
    created_at: float
    packet_meta: CreatureSnapshot
    parts: dict[int, list[dict]] = field(default_factory=dict)


@dataclass
class _ScopeState:
    last_frame_id: int = -1
    committed_at: float = 0.0
    truncated: bool = False
    region: str | None = None
    game_version: str | None = None
    campaign: str | None = None
    map_variant: str | None = None
    sequence: int = 0
    creatures: dict[str, dict] = field(default_factory=dict)
    inflight: OrderedDict[int, _InflightFrame] = field(default_factory=OrderedDict)


@dataclass
class _SourceState:
    session_id: str | None = None
    scopes: dict[str, _ScopeState] = field(default_factory=dict)
    lifecycle: dict[str, dict] = field(default_factory=dict)
    max_sequence: int = -1


class CreatureStore:
    def __init__(
        self,
        reassembly_timeout: float = 1.2,
        realized_stale: float = 2.0,
        realized_disconnect: float = 6.0,
        abstract_stale: float = 3.0,
        abstract_disconnect: float = 8.0,
        max_inflight: int = 4,
        clock=time.monotonic,
    ):
        self.reassembly_timeout = reassembly_timeout
        self.realized_stale = realized_stale
        self.realized_disconnect = realized_disconnect
        self.abstract_stale = abstract_stale
        self.abstract_disconnect = abstract_disconnect
        self.max_inflight = max_inflight
        self.clock = clock
        self.sources: dict[str, _SourceState] = {}
        self.pending: OrderedDict[tuple[str, str], list[CreatureSnapshot]] = OrderedDict()
        self.accepted = 0
        self.rejected = 0
        self.ignored = 0
        self.parts_lost = 0
        self.frames_timed_out = 0

    def on_session_update(
        self,
        source: str,
        session_id: str,
        status: str,
        region: str | None,
        retired: OrderedDict,
    ) -> None:
        state = self.sources.get(source)
        if state is None or state.session_id != session_id:
            state = _SourceState(session_id=session_id)
            self.sources[source] = state
            pending_key = (source, session_id)
            buffered = self.pending.pop(pending_key, None)
            if buffered and status not in ("menu", "ended", "hibernating"):
                for packet in buffered:
                    self._ingest(state, packet, self.clock())
        if status in ("menu", "ended", "hibernating"):
            self._clear_source(state)
            return
        if region:
            upper_region = region.upper()
            for scope_name, scope_state in list(state.scopes.items()):
                if scope_state.region and scope_state.region.upper() != upper_region:
                    scope_state.creatures.clear()
                    scope_state.inflight.clear()
                    scope_state.region = upper_region

    def _clear_source(self, state: _SourceState) -> None:
        for scope_state in state.scopes.values():
            scope_state.creatures.clear()
            scope_state.inflight.clear()
            scope_state.truncated = False
        state.lifecycle.clear()

    def receive(self, packet: CreatureSnapshot, sessions) -> bool:
        now = self.clock()
        self._expire_inflight(now)
        key = (packet.source, packet.session_id)
        if key in sessions.retired:
            self.ignored += 1
            return False

        active = sessions.active.get(packet.source)
        if active is None or active.packet.session_id != packet.session_id:
            if active is not None and (
                packet.session_started_ms is not None
                and active.packet.session_started_ms is not None
                and packet.session_started_ms <= active.packet.session_started_ms
            ):
                self.ignored += 1
                return False
            # Buffer a small bounded number of early packets in case UDP reordered creatures before hello/snapshot.
            # Never auto-create or switch the player session from creature packets.
            bucket = self.pending.setdefault(key, [])
            if len(bucket) < 8:
                bucket.append(packet)
            while len(self.pending) > 8:
                self.pending.popitem(last=False)
            self.ignored += 1
            return False

        if active.packet.status in ("menu", "ended", "hibernating"):
            self.ignored += 1
            return False

        state = self.sources.get(packet.source)
        if state is None or state.session_id != packet.session_id:
            state = _SourceState(session_id=packet.session_id)
            self.sources[packet.source] = state
        return self._ingest(state, packet, now)

    def _ingest(self, state: _SourceState, packet: CreatureSnapshot, now: float) -> bool:
        scope = self._normalize_scope(packet.scope)
        scope_state = state.scopes.setdefault(scope, _ScopeState())

        if packet.frame_id <= scope_state.last_frame_id:
            self.ignored += 1
            return False

        raw_items = [item.model_dump(mode="json") for item in packet.creatures]
        if packet.part_count == 1:
            self._evict_older_inflight(scope_state, packet.frame_id)
            self._commit_frame(state, scope_state, packet, raw_items, now)
            self.accepted += 1
            return True

        if packet.part_count > MAX_CREATURE_PARTS:
            self.rejected += 1
            return False

        frame = scope_state.inflight.get(packet.frame_id)
        if frame is None:
            while len(scope_state.inflight) >= self.max_inflight:
                _, evicted = scope_state.inflight.popitem(last=False)
                self._record_lost(evicted)
            frame = _InflightFrame(
                frame_id=packet.frame_id,
                part_count=packet.part_count,
                created_at=now,
                packet_meta=packet,
            )
            scope_state.inflight[packet.frame_id] = frame
        elif frame.part_count != packet.part_count:
            self.rejected += 1
            return False
        elif packet.part_index in frame.parts:
            self.ignored += 1
            return False

        frame.parts[packet.part_index] = raw_items
        if packet.sequence > frame.packet_meta.sequence:
            frame.packet_meta.sequence = packet.sequence
        if packet.truncated:
            frame.packet_meta.truncated = True
        self.accepted += 1

        if len(frame.parts) < frame.part_count:
            return False

        ordered = []
        for idx in range(frame.part_count):
            ordered.extend(frame.parts[idx])
        scope_state.inflight.pop(packet.frame_id, None)
        self._evict_older_inflight(scope_state, packet.frame_id)
        self._commit_frame(state, scope_state, frame.packet_meta, ordered, now)
        return True

    def _evict_older_inflight(self, scope_state: _ScopeState, newer_frame_id: int) -> None:
        for fid in list(scope_state.inflight.keys()):
            if fid < newer_frame_id:
                evicted = scope_state.inflight.pop(fid)
                self._record_lost(evicted)

    def _expire_inflight(self, now: float) -> None:
        for state in self.sources.values():
            for scope_state in state.scopes.values():
                for fid in list(scope_state.inflight.keys()):
                    frame = scope_state.inflight[fid]
                    if now - frame.created_at >= self.reassembly_timeout:
                        scope_state.inflight.pop(fid)
                        self._record_lost(frame)

    def _record_lost(self, frame: _InflightFrame) -> None:
        self.frames_timed_out += 1
        self.parts_lost += max(0, frame.part_count - len(frame.parts))

    def _commit_frame(
        self,
        state: _SourceState,
        scope_state: _ScopeState,
        packet: CreatureSnapshot,
        items: list[dict],
        now: float,
    ) -> None:
        scope_state.last_frame_id = packet.frame_id
        scope_state.committed_at = now
        scope_state.truncated = bool(packet.truncated)
        scope_state.region = packet.region
        scope_state.game_version = packet.game_version
        scope_state.campaign = packet.campaign
        scope_state.map_variant = packet.map_variant
        scope_state.sequence = max(scope_state.sequence, packet.sequence)
        state.max_sequence = max(state.max_sequence, packet.sequence)
        scope_state.creatures = {item["id"]: item for item in items}

        for cid, item in scope_state.creatures.items():
            prev = state.lifecycle.get(cid)
            event = "present"
            if prev is None:
                event = "spawned"
            elif prev.get("alive") is True and item.get("alive") is False:
                event = "died"
            elif prev.get("in_den") is not True and item.get("in_den") is True:
                event = "entered_den"
            elif prev.get("in_den") is True and item.get("in_den") is False:
                event = "exited_den"
            elif prev.get("in_shortcut") is not True and item.get("in_shortcut") is True:
                event = "entered_shortcut"
            elif prev.get("in_shortcut") is True and item.get("in_shortcut") is False:
                event = "exited_shortcut"
            elif prev.get("realized") is False and item.get("realized") is True:
                event = "realized"
            elif prev.get("realized") is True and item.get("realized") is False:
                event = "abstracted"
            elif prev.get("room") and item.get("room") and prev.get("room") != item.get("room"):
                event = "changed_room"
            state.lifecycle[cid] = {
                "first_seen_at": prev["first_seen_at"] if prev else now,
                "last_seen_at": now,
                "room": item.get("room"),
                "alive": item.get("alive"),
                "realized": item.get("realized"),
                "in_shortcut": item.get("in_shortcut"),
                "in_den": item.get("in_den"),
                "event": event,
            }

        # Prune lifecycle records no longer present in any active scope to keep memory strictly bounded.
        active_ids = set()
        for sc in state.scopes.values():
            active_ids.update(sc.creatures.keys())
        if len(state.lifecycle) > len(active_ids) + 128:
            for cid in list(state.lifecycle.keys()):
                if cid not in active_ids:
                    state.lifecycle.pop(cid, None)

    @staticmethod
    def _normalize_scope(scope: str) -> str:
        return "abstract" if scope == "abstract" else "realized"

    def snapshot(self, source: str | None, session_id: str | None, fallback_region: str | None = None) -> dict:
        now = self.clock()
        self._expire_inflight(now)
        if not source or not session_id:
            return self._unavailable()
        state = self.sources.get(source)
        if state is None or state.session_id != session_id or not state.scopes:
            return self._unavailable()

        merged: dict[str, dict] = {}
        realized_count = 0
        abstract_count = 0
        realized_age = None
        abstract_age = None
        truncated = False
        newest_age = None

        for scope_name in ("abstract", "realized"):
            scope_state = state.scopes.get(scope_name)
            if scope_state is None or scope_state.committed_at <= 0:
                continue
            age = max(0.0, now - scope_state.committed_at)
            disconnect_limit = self.abstract_disconnect if scope_name == "abstract" else self.realized_disconnect
            stale_limit = self.abstract_stale if scope_name == "abstract" else self.realized_stale
            if age >= disconnect_limit:
                continue
            if newest_age is None or age < newest_age:
                newest_age = age
            if scope_name == "realized":
                realized_age = round(age, 3)
            else:
                abstract_age = round(age, 3)
            truncated = truncated or scope_state.truncated
            scope_stale = age >= stale_limit
            for cid, raw in scope_state.creatures.items():
                entry = dict(raw)
                entry["scope"] = scope_name
                entry["stale"] = scope_stale
                entry["age_seconds"] = round(age, 3)
                entry["group"] = group_species(entry["species"])
                entry["threat"] = threat_hint(entry["species"], entry.get("relation"))
                life = state.lifecycle.get(cid)
                if life:
                    entry["event"] = life["event"]
                merged[cid] = entry

        if newest_age is None:
            return self._unavailable()

        for entry in merged.values():
            if entry.get("realized"):
                realized_count += 1
            else:
                abstract_count += 1

        connection = "stale" if (
            (realized_age is not None and realized_age >= self.realized_stale and (abstract_age is None or abstract_age >= self.abstract_stale))
            or (realized_age is None and abstract_age is not None and abstract_age >= self.abstract_stale)
        ) else "live"

        return {
            "available": True,
            "connection": connection,
            "age_seconds": round(newest_age, 3),
            "realized_age_seconds": realized_age,
            "abstract_age_seconds": abstract_age,
            "realized_count": realized_count,
            "abstract_count": abstract_count,
            "truncated": truncated,
            "region": fallback_region,
            "sequence": state.max_sequence,
            "creatures": list(merged.values()),
        }

    @staticmethod
    def _unavailable() -> dict:
        return {
            "available": False,
            "connection": "unavailable",
            "age_seconds": None,
            "realized_age_seconds": None,
            "abstract_age_seconds": None,
            "realized_count": 0,
            "abstract_count": 0,
            "truncated": False,
            "region": None,
            "sequence": 0,
            "creatures": [],
        }

    def diagnostics(self, source: str | None, session_id: str | None) -> dict:
        snap = self.snapshot(source, session_id)
        return {
            "available": snap["available"],
            "connection": snap["connection"],
            "last_received_age_seconds": snap["age_seconds"],
            "realized_count": snap["realized_count"],
            "abstract_count": snap["abstract_count"],
            "packets_accepted": self.accepted,
            "packets_rejected": self.rejected,
            "packets_ignored": self.ignored,
            "parts_lost": self.parts_lost,
            "frames_timed_out": self.frames_timed_out,
            "truncated": snap["truncated"],
        }
