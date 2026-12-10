import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

MAX_PACKET = 8192
Identifier = Annotated[str, StringConstraints(min_length=1, max_length=96, pattern=r"^[A-Za-z0-9_. -]+$")]
Number = Annotated[float, Field(allow_inf_nan=False)]
Size = Annotated[int, Field(ge=1, le=10000)]
Tile = Annotated[int, Field(ge=0, lt=10000)]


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


class Telemetry(Message):
    protocol_version: Literal[1]
    type: Literal["hello", "snapshot", "session_end"]
    source: Literal["game", "simulator"]
    session_id: Identifier
    sequence: Annotated[int, Field(ge=0, le=9007199254740991)]
    session_started_ms: Annotated[int, Field(ge=0, le=9007199254740991)] | None = None
    game_version: Identifier | None = None
    game_mode: Identifier | None = None
    campaign: Identifier | None = None
    map_variant: Literal["base", "downpour"] | None = None
    status: Literal["loading", "playing", "paused", "menu", "ended"]
    region: Identifier | None = None
    cycle: int | None = None
    rain_remaining_seconds: Number | None = None
    rain_state: Identifier | None = None
    karma: int | None = None
    karma_cap: int | None = None
    shelter: Identifier | None = None
    players: Annotated[list[Player], Field(max_length=8)] = Field(default_factory=list)


def decode(data: bytes) -> Telemetry:
    if len(data) > MAX_PACKET:
        raise ValueError("Telemetry packet exceeds 8 KiB")
    raw = json.loads(data)
    if not isinstance(raw, dict) or type(raw.get("protocol_version")) is not int:
        raise ValueError("Invalid protocol version type")
    packet = Telemetry.model_validate_json(data)
    if len({player.id for player in packet.players}) != len(packet.players):
        raise ValueError("Duplicate player IDs")
    return packet
