import json
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

MAX_PACKET = 8192
MAX_CREATURE_PARTS = 32
Identifier = Annotated[str, StringConstraints(min_length=1, max_length=96, pattern=r"^[A-Za-z0-9_. -]+$")]
SpeciesIdentifier = Annotated[str, StringConstraints(min_length=1, max_length=96, pattern=r"^[A-Za-z0-9_. :-]+$")]
Number = Annotated[float, Field(allow_inf_nan=False)]
Size = Annotated[int, Field(ge=1, le=10000)]
Tile = Annotated[int, Field(ge=0, lt=10000)]
SeqInt = Annotated[int, Field(ge=0, le=9007199254740991)]


class Message(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore")


class Player(Message):
    id: Identifier
    is_local: bool | None
    room: Identifier | None = None
    region: Identifier | None = None
    x: Number | None = None
    y: Number | None = None
    width_tiles: Size | None = None
    height_tiles: Size | None = None
    alive: bool | None = None
    in_shortcut: bool | None = None
    shortcut_tile_x: Tile | None = None
    shortcut_tile_y: Tile | None = None
    realized: bool | None = None
    food: int | None = None
    food_required: int | None = None
    food_max: int | None = None


class Creature(Message):
    id: Identifier
    species: SpeciesIdentifier
    room: Identifier | None = None
    region: Identifier | None = None
    x: Number | None = None
    y: Number | None = None
    vx: Number | None = None
    vy: Number | None = None
    width_tiles: Size | None = None
    height_tiles: Size | None = None
    tile_x: Tile | None = None
    tile_y: Tile | None = None
    shortcut_tile_x: Tile | None = None
    shortcut_tile_y: Tile | None = None
    node: Tile | None = None
    alive: bool | None = None
    realized: bool | None = None
    in_shortcut: bool | None = None
    in_den: bool | None = None
    precision: Literal["precise", "tile", "room", "unavailable"] = "unavailable"
    body_size: Number | None = None
    variant: Identifier | None = None
    relation: Literal["friendly", "neutral", "hostile", "fearful", "unknown"] | None = None


class Telemetry(Message):
    protocol_version: Literal[1]
    type: Literal["hello", "snapshot", "session_end"]
    source: Literal["game", "simulator"]
    session_id: Identifier
    sequence: SeqInt
    session_started_ms: SeqInt | None = None
    game_version: Identifier | None = None
    game_mode: Identifier | None = None
    campaign: Identifier | None = None
    map_variant: Literal["base", "downpour"] | None = None
    status: Literal["loading", "playing", "paused", "hibernating", "menu", "ended"]
    region: Identifier | None = None
    cycle: int | None = None
    rain_remaining_seconds: Number | None = None
    rain_state: Identifier | None = None
    karma: int | None = None
    karma_cap: int | None = None
    shelter: Identifier | None = None
    players: Annotated[list[Player], Field(max_length=8)] = Field(default_factory=list)


class CreatureSnapshot(Message):
    protocol_version: Literal[1]
    type: Literal["creatures_snapshot"]
    source: Literal["game", "simulator"]
    session_id: Identifier
    sequence: SeqInt
    session_started_ms: SeqInt | None = None
    frame_id: SeqInt
    scope: Literal["realized", "abstract", "all"] = "realized"
    game_version: Identifier | None = None
    campaign: Identifier | None = None
    map_variant: Literal["base", "downpour"] | None = None
    status: Literal["loading", "playing", "paused", "menu", "ended"] | None = None
    region: Identifier | None = None
    part_index: Annotated[int, Field(ge=0, lt=MAX_CREATURE_PARTS)] = 0
    part_count: Annotated[int, Field(ge=1, le=MAX_CREATURE_PARTS)] = 1
    complete: bool = True
    truncated: bool = False
    total_count: Annotated[int, Field(ge=0, le=5000)] | None = None
    sampled_at_ms: SeqInt | None = None
    creatures: Annotated[list[Creature], Field(max_length=128)] = Field(default_factory=list)


Packet = Union[Telemetry, CreatureSnapshot]


def decode(data: bytes) -> Packet:
    if len(data) > MAX_PACKET:
        raise ValueError("Telemetry packet exceeds 8 KiB")
    raw = json.loads(data)
    if not isinstance(raw, dict) or type(raw.get("protocol_version")) is not int:
        raise ValueError("Invalid protocol version type")
    if raw.get("type") == "creatures_snapshot":
        packet = CreatureSnapshot.model_validate_json(data)
        if packet.part_index >= packet.part_count:
            raise ValueError("Invalid creature snapshot part index")
        if len({creature.id for creature in packet.creatures}) != len(packet.creatures):
            raise ValueError("Duplicate creature IDs")
        return packet
    packet = Telemetry.model_validate_json(data)
    if len({player.id for player in packet.players}) != len(packet.players):
        raise ValueError("Duplicate player IDs")
    return packet
