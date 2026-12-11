"""Stage 1 & Stage 2: Ordinary terrain topology compression and simplified portal anchoring."""

from collections import defaultdict, deque
from dataclasses import dataclass

from server.app.room_geometry import AIR, ENTRANCE, FLOOR, SLOPE, SOLID

from .geometry import Feature

# Parameterized ordinary traversal assumptions (Rain World v1.11.8 White baseline).
HYBRID_TOPOLOGY_VERSION = 2


@dataclass(frozen=True)
class TopologyRules:
    """Explicit assumptions governing ordinary geometric connectivity & basic action abstractions."""

    max_safe_drop_tiles: int = 36  # Below White fall_stun_speed=35 u/tick (~36.39 tiles in free-fall).
    max_portal_bfs_radius: int = 3  # Bounded local search radius around each portal mouth.
    allow_one_tile_step_up: bool = True  # Stand auto-step / LedgeCrawl 1-tile step with headroom.
    allow_drop_through_oneway: bool = True  # Down+drop through FLOOR tiles.
    allow_corridor_v_climb: bool = True  # 1-tile wide vertical shaft CorridorClimb.
    allow_beam_adjacent_grab: bool = True  # Grabbing vertical beam from adjacent 1-tile footing.
    strict_corridor_v: bool = True  # Filter 1-tile floating pit bridges; bridge 1-tile side T-junctions.
    enable_chimney_wall_jump: bool = True  # Abstract 2-4 tile opposing-wall shafts into chimney channels.
    enable_single_wall_jump: bool = True  # Single WallJump arcs from reachable wall anchors.
    enable_ledge_grab: bool = True  # StandJump 3-tile high wall LedgeGrab onto SOLID top edge.
    enable_pole_leap: bool = True  # Horizontal leap off vertical BEAM_V poles.
    chimney_min_width: int = 2
    chimney_max_width: int = 4  # White net climb > 0 for W=2..4; W=5 is -0.13 t/jump.
    chimney_min_height: int = 3


DEFAULT_RULES = TopologyRules()
BASELINE_RULES = TopologyRules(
    strict_corridor_v=False,
    enable_chimney_wall_jump=False,
    enable_single_wall_jump=False,
    enable_ledge_grab=False,
    enable_pole_leap=False,
)


@dataclass(frozen=True)
class ChimneyShaft:
    """Contiguous opposing-wall shaft climbable via alternating White WallJumps (W=2..4)."""

    shaft_id: int
    left_wall_x: int
    right_wall_x: int
    width_tiles: int
    y_bot: int
    y_top: int  # inclusive
    interior_region_cells: tuple[tuple[int, int, int], ...]  # (x, y, region_id)
    entry_cells: tuple[tuple[int, int, int], ...]  # (x, y, region_id) inside or <=2t below y_bot
    top_exits: tuple[tuple[int, int, int, str], ...]  # (x, y, region_id, side: left|right|center)


@dataclass(frozen=True)
class TopologyEdge:
    source: tuple[int, int]
    target: tuple[int, int]
    kind: str  # walk_crawl | step_slope | beam | corridor_v | shortcut_transit | directed_drop
    direction: str  # left | right | up | down | pipe
    drop_tiles: int = 0


@dataclass(frozen=True)
class OrdinaryRegion:
    region_id: int
    cells: frozenset[tuple[int, int]]
    stand_anchors: tuple[tuple[int, int], ...]
    crawl_anchors: tuple[tuple[int, int], ...]
    beam_anchors: tuple[tuple[int, int], ...]
    corridor_anchors: tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class PortalAttachment:
    slot: int | None
    mouth: tuple[int, int]
    pipe_kind: str  # exit | normal
    direction: tuple[int, int]  # (dx, dy) pointing into the pipe
    exit_regions: dict  # region_id -> tuple[anchor_cell, path_cells, drop_tiles]
    entry_regions: dict  # region_id -> tuple[anchor_cell, path_cells, drop_tiles]
    exit_reason: str | None = None
    entry_reason: str | None = None


@dataclass
class OrdinaryTopology:
    width: int
    height: int
    water: int
    allow_hazard: bool
    rules: TopologyRules
    cell_region: dict[tuple[int, int], int]
    regions: dict[int, OrdinaryRegion]
    undirected_adj: dict[tuple[int, int], list[TopologyEdge]]
    directed_drops: list[tuple[int, int, tuple[int, int], tuple[int, int], int]]
    # (src_region, dst_region, src_cell, dst_cell, drop_tiles)
    passable_cells: frozenset[tuple[int, int]]
    hazard_zone: frozenset[tuple[int, int]]
    slope_cells: dict[tuple[int, int], str]
    standable_cells: frozenset[tuple[int, int]]
    crawlable_cells: frozenset[tuple[int, int]]
    beam_v_cells: frozenset[tuple[int, int]]
    beam_h_cells: frozenset[tuple[int, int]]
    corridor_v_cells: frozenset[tuple[int, int]]
    reciprocal_pipes: dict[tuple[int, int], tuple[int, int]]
    chimneys: tuple[ChimneyShaft, ...] = ()


def _direction_label(a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    if abs(dx) >= abs(dy):
        return "right" if dx > 0 else "left" if dx < 0 else "pipe"
    return "up" if dy > 0 else "down"


def _is_floor_slope(slope_name):
    return slope_name in ("lower_left", "lower_right")


def extract_topology(geometry, *, water=-1, allow_hazard=False, rules=DEFAULT_RULES):
    """Build ordinary traversable regions, bidirectional edges, and one-way drop edges."""
    w, h = geometry.width, geometry.height
    hazard_zone = set()
    if geometry.hazard_cells:
        for hx, hy in geometry.hazard_cells:
            for dy in (0, 1, 2):
                if 0 <= hy + dy < h:
                    hazard_zone.add((hx, hy + dy))

    slope_cells = {}
    passable = set()
    for x in range(w):
        for y in range(h):
            if not allow_hazard and (x, y) in hazard_zone:
                continue
            if water != -1 and y <= water:
                continue
            raw = geometry.raw(x, y)
            if not raw:
                continue
            kind = raw[0]
            if kind in (AIR, FLOOR, ENTRANCE):
                passable.add((x, y))
            elif kind == SLOPE:
                ori = geometry.slopes.get(geometry.index(x, y))
                if _is_floor_slope(ori):
                    slope_cells[x, y] = ori
                    passable.add((x, y))

    def has_solid_or_floor(x, y):
        raw = geometry.raw(x, y)
        return bool(raw and raw[0] in (SOLID, FLOOR))

    def supports_footing(x, y):
        if (x, y) not in passable:
            return False
        if (x, y) in slope_cells:
            return True
        return has_solid_or_floor(x, y - 1)

    crawlable = set()
    standable = set()
    flat_crawl_anchors = set()
    flat_stand_anchors = set()
    beam_v = set()
    beam_h = set()
    corridor_v_raw = set()
    for x, y in passable:
        mask = geometry.at(x, y)
        if mask & Feature.BEAM_V:
            beam_v.add((x, y))
        if mask & Feature.BEAM_H:
            beam_h.add((x, y))
        if rules.allow_corridor_v_climb and (mask & Feature.CORRIDOR_V):
            corridor_v_raw.add((x, y))
        if supports_footing(x, y):
            crawlable.add((x, y))
            if (x, y + 1) in passable:
                standable.add((x, y))
            # Strict flat anchors (for calibrated Stage 3 jumps: SOLID/FLOOR below, not slope).
            if (x, y) not in slope_cells and has_solid_or_floor(x, y - 1):
                flat_crawl_anchors.add((x, y))
                if (x, y + 1) in passable:
                    flat_stand_anchors.add((x, y))

    if rules.strict_corridor_v and rules.allow_corridor_v_climb:
        corridor_v = set()
        for cx, cy in corridor_v_raw:
            raw_c = geometry.raw(cx, cy)
            has_vert_neighbor = (cx, cy + 1) in corridor_v_raw or (cx, cy - 1) in corridor_v_raw
            has_beam_link = (cx, cy) in beam_v or (cx, cy + 1) in beam_v or (cx, cy - 1) in beam_v
            has_floor_or_support = (
                (cx, cy) in crawlable
                or (cx, cy - 1) in crawlable
                or bool(raw_c and raw_c[0] == FLOOR)
            )
            if has_vert_neighbor or has_beam_link or has_floor_or_support:
                corridor_v.add((cx, cy))
        # Bridge 1-tile side T-junction splits inside vertical shafts that retain >=1 solid side wall.
        for x, y in passable:
            if (x, y) in corridor_v:
                continue
            if (x, y - 1) in corridor_v and (x, y + 1) in corridor_v:
                if geometry.at(x, y) & (Feature.WALL_LEFT | Feature.WALL_RIGHT):
                    corridor_v.add((x, y))
    else:
        corridor_v = corridor_v_raw

    # Verified reciprocal in-room player shortcuts.
    unresolved = set(geometry.anomalies.get("unresolved_internal_shortcut", ()))
    reciprocal_pipes = {}
    for pipe in geometry.terrain["shortcuts"]:
        if pipe["kind"] == "normal":
            start = tuple(pipe["start"])
            end = tuple(pipe["end"])
            if start not in unresolved and end not in unresolved and start in passable and end in passable:
                reciprocal_pipes[start] = end

    # Build symmetric (bidirectional) ordinary edges.
    undirected = defaultdict(list)

    def add_bidir(a, b, kind):
        if a == b or a not in passable or b not in passable:
            return
        undirected[a].append(TopologyEdge(a, b, kind, _direction_label(a, b)))
        undirected[b].append(TopologyEdge(b, a, kind, _direction_label(b, a)))

    def horizontal_slope_blocked(a, b):
        """Prevent walking directly into the solid vertical face of a lower_* slope."""
        dx = b[0] - a[0]
        ori_a = slope_cells.get(a)
        ori_b = slope_cells.get(b)
        if ori_a == "lower_left" and dx == -1:
            return True
        if ori_a == "lower_right" and dx == 1:
            return True
        if ori_b == "lower_left" and dx == 1:
            return True
        if ori_b == "lower_right" and dx == -1:
            return True
        return False

    traversable = crawlable | beam_v | beam_h | corridor_v

    for x, y in sorted(traversable):
        # 1. Horizontal walk / crawl on contiguous support.
        if (x, y) in crawlable:
            nxt = (x + 1, y)
            if nxt in crawlable and not horizontal_slope_blocked((x, y), nxt):
                add_bidir((x, y), nxt, "walk_crawl")

        # 2. 1-tile step-up or 45-degree slope diagonal traversal.
        if rules.allow_one_tile_step_up and (x, y) in crawlable:
            for dx in (-1, 1):
                hi = (x + dx, y + 1)
                if hi not in crawlable:
                    continue
                ori_lo = slope_cells.get((x, y))
                ori_hi = slope_cells.get(hi)
                # Slope-consistent direction check.
                if ori_lo == "lower_left" and dx != -1:
                    continue
                if ori_lo == "lower_right" and dx != 1:
                    continue
                if ori_hi == "lower_left" and dx != -1:
                    continue
                if ori_hi == "lower_right" and dx != 1:
                    continue
                # Headroom above lower tile (x, y + 1) must be passable so slugcat doesn't clip ceiling.
                if (x, y + 1) not in passable:
                    continue
                # Also require either lower tile is standable (or slope) and upper tile has headroom if flat step.
                if ori_lo is None and ori_hi is None and (x, y) not in standable:
                    continue
                add_bidir((x, y), hi, "step_slope")

        # 3. Vertical & horizontal beams.
        if (x, y) in beam_v:
            if (x, y + 1) in beam_v:
                add_bidir((x, y), (x, y + 1), "beam")
            if (x, y) in crawlable:
                add_bidir((x, y), (x, y), "beam")  # Same cell; already connected.
            if rules.allow_beam_adjacent_grab:
                for dx in (-1, 1):
                    if (x + dx, y) in crawlable and not horizontal_slope_blocked((x, y), (x + dx, y)):
                        add_bidir((x, y), (x + dx, y), "beam")
            # Standable below beam at (x, y - 1) can reach up to (x, y).
            if (x, y - 1) in standable:
                add_bidir((x, y - 1), (x, y), "beam")
            # Climb off top of vertical beam onto adjacent supported ledge (x +- 1, y + 1) or (x, y + 1).
            if (x, y + 1) in crawlable:
                add_bidir((x, y), (x, y + 1), "beam")
            if (x, y + 1) in passable:
                for dx in (-1, 1):
                    if (x + dx, y + 1) in crawlable:
                        add_bidir((x, y), (x + dx, y + 1), "beam")

        if (x, y) in beam_h:
            if (x + 1, y) in beam_h:
                add_bidir((x, y), (x + 1, y), "beam")
            # Hang from horizontal beam requires space or adjacent footing.
            if (x, y - 1) in standable:
                add_bidir((x, y - 1), (x, y), "beam")
            for dx in (-1, 1):
                if (x + dx, y) in crawlable and not horizontal_slope_blocked((x, y), (x + dx, y)):
                    add_bidir((x, y), (x + dx, y), "beam")
            if (x, y + 1) in crawlable:
                add_bidir((x, y), (x, y + 1), "beam")

        # 4. Vertical narrow corridors (1-tile shaft with solid walls on both sides, plus 1-tile T-junction).
        if (x, y) in corridor_v:
            if (x, y + 1) in corridor_v:
                add_bidir((x, y), (x, y + 1), "corridor_v")
            if (x, y + 1) in crawlable or (x, y + 1) in beam_v:
                add_bidir((x, y), (x, y + 1), "corridor_v")
            if (x, y - 1) in crawlable or (x, y - 1) in beam_v:
                add_bidir((x, y), (x, y - 1), "corridor_v")
            if rules.strict_corridor_v and not (geometry.at(x, y) & Feature.CORRIDOR_V):
                for dx in (-1, 1):
                    if (x + dx, y) in crawlable and not horizontal_slope_blocked((x, y), (x + dx, y)):
                        add_bidir((x, y), (x + dx, y), "corridor_v")
            # Corridor exit onto adjacent platform at top.
            if (x, y + 1) in passable:
                for dx in (-1, 1):
                    if (x + dx, y + 1) in crawlable:
                        add_bidir((x, y), (x + dx, y + 1), "corridor_v")

    # 5. Verified reciprocal in-room shortcuts.
    for start, end in sorted(reciprocal_pipes.items()):
        if start < end and reciprocal_pipes.get(end) == start:
            # Attach mouth to adjacent traversable cells if mouth itself isn't in traversable.
            add_bidir(start, end, "shortcut_transit")

    # Also ensure reciprocal shortcut mouths connect locally to their immediate crawl/beam neighborhood.
    all_nodes = traversable | set(reciprocal_pipes)
    for mx, my in sorted(reciprocal_pipes):
        # Find pipe direction from terrain shortcuts.
        pipe = next(
            (p for p in geometry.terrain["shortcuts"] if p["kind"] == "normal" and tuple(p["start"]) == (mx, my)),
            None,
        )
        if not pipe or len(pipe["path"]) < 2:
            continue
        dx, dy = pipe["path"][1][0] - mx, pipe["path"][1][1] - my
        out_cell = (mx - dx, my - dy)
        if out_cell in traversable:
            add_bidir((mx, my), out_cell, "shortcut_mouth")
        elif dy == -1 and rules.allow_drop_through_oneway:
            raw_above = geometry.raw(mx, my + 1)
            if raw_above and raw_above[0] == FLOOR and (mx, my + 2) in traversable:
                add_bidir((mx, my), (mx, my + 2), "shortcut_mouth")

    # Compress bidirectional edges into OrdinaryRegions via BFS.
    cell_region = {}
    regions = {}
    region_id = 0
    for seed in sorted(all_nodes):
        if seed in cell_region:
            continue
        region_id += 1
        comp = set()
        queue = deque([seed])
        cell_region[seed] = region_id
        while queue:
            cur = queue.popleft()
            comp.add(cur)
            for edge in undirected.get(cur, ()):
                if edge.target not in cell_region:
                    cell_region[edge.target] = region_id
                    queue.append(edge.target)
        fcomp = frozenset(comp)
        regions[region_id] = OrdinaryRegion(
            region_id=region_id,
            cells=fcomp,
            stand_anchors=tuple(sorted(c for c in fcomp if c in flat_stand_anchors)),
            crawl_anchors=tuple(sorted(c for c in fcomp if c in flat_crawl_anchors)),
            beam_anchors=tuple(sorted(c for c in fcomp if c in (beam_v | beam_h))),
            corridor_anchors=tuple(sorted(c for c in fcomp if c in corridor_v)),
        )

    # Directed one-way drops between distinct regions (never merged into bidirectional regions).
    best_drop = {}  # (src_region, dst_region) -> (drop_tiles, src_cell, dst_cell)

    def trace_drop(start_x, start_y, src_cell, src_reg, initial_drop=0):
        y = start_y
        dropped = initial_drop
        while y >= 0 and dropped <= rules.max_safe_drop_tiles:
            cur = (start_x, y)
            if cur not in passable:
                break
            dst_reg = cell_region.get(cur)
            if dst_reg is not None and dst_reg != src_reg and cur in (crawlable | beam_v | beam_h | corridor_v):
                key = (src_reg, dst_reg)
                prev = best_drop.get(key)
                if prev is None or dropped < prev[0]:
                    best_drop[key] = (dropped, src_cell, cur)
                # Landing on SOLID/crawlable stops free-fall unless dropping through FLOOR/beam voluntarily.
                if cur in crawlable and not (geometry.raw(*cur) and geometry.raw(*cur)[0] == FLOOR):
                    break
            y -= 1
            dropped += 1

    for src_cell in sorted(traversable):
        src_reg = cell_region[src_cell]
        x, y = src_cell
        # 1) Step off horizontal ledge and fall.
        if src_cell in crawlable:
            for dx in (-1, 1):
                side = (x + dx, y)
                if side in passable and side not in crawlable and not horizontal_slope_blocked(src_cell, side):
                    trace_drop(x + dx, y - 1, src_cell, src_reg, initial_drop=1)
        # 2) Drop straight down from beam or through one-way FLOOR below.
        if src_cell in (beam_v | beam_h):
            trace_drop(x, y - 1, src_cell, src_reg, initial_drop=1)
        elif rules.allow_drop_through_oneway:
            raw_below = geometry.raw(x, y - 1)
            if raw_below and raw_below[0] == FLOOR:
                trace_drop(x, y - 1, src_cell, src_reg, initial_drop=1)

    directed_drops = [
        (src_reg, dst_reg, src_cell, dst_cell, drop_tiles)
        for (src_reg, dst_reg), (drop_tiles, src_cell, dst_cell) in sorted(best_drop.items())
    ]

    chimneys = []
    if rules.enable_chimney_wall_jump and rules.chimney_min_height >= 2:
        shaft_id = 0
        # Exclude slopes from interior passable slices so 45-deg corners do not masquerade as clear wall shafts.
        open_interior = passable - set(slope_cells)
        solid_grid = {(x, y) for x in range(w) for y in range(h) if geometry.raw(x, y) and geometry.raw(x, y)[0] == SOLID}
        for width_w in range(rules.chimney_min_width, rules.chimney_max_width + 1):
            for lx in range(0, w - width_w - 1):
                rx = lx + width_w + 1
                y = 0
                while y < h:
                    if (
                        (lx, y) in solid_grid
                        and (rx, y) in solid_grid
                        and all((ix, y) in open_interior for ix in range(lx + 1, rx))
                    ):
                        y_bot = y
                        while (
                            y + 1 < h
                            and (lx, y + 1) in solid_grid
                            and (rx, y + 1) in solid_grid
                            and all((ix, y + 1) in open_interior for ix in range(lx + 1, rx))
                        ):
                            y += 1
                        y_top = y
                        if y_top - y_bot + 1 >= rules.chimney_min_height:
                            interior_regs = []
                            entry_regs = []
                            for cy in range(y_bot, y_top + 1):
                                for cx in range(lx + 1, rx):
                                    reg = cell_region.get((cx, cy))
                                    if reg is not None:
                                        interior_regs.append((cx, cy, reg))
                                        entry_regs.append((cx, cy, reg))
                            # Floor/stand/beam anchors 1-2 tiles below y_bot with clear vertical reach to y_bot.
                            for cx in range(lx + 1, rx):
                                for sy in range(max(0, y_bot - 2), y_bot):
                                    reg = cell_region.get((cx, sy))
                                    if reg is None:
                                        continue
                                    if (cx, sy) not in (standable | beam_v | beam_h | corridor_v):
                                        continue
                                    if all((cx, yy) in passable for yy in range(sy, y_bot + 1)):
                                        entry_regs.append((cx, sy, reg))
                            # Also top exits at y_top + 1 (left wall top, right wall top, or top interior overhang/beam).
                            top_exits = []
                            if y_top + 1 < h:
                                if (lx + 1, y_top + 1) in passable and (reg := cell_region.get((lx, y_top + 1))) is not None:
                                    top_exits.append((lx, y_top + 1, reg, "left"))
                                if (rx - 1, y_top + 1) in passable and (reg := cell_region.get((rx, y_top + 1))) is not None:
                                    top_exits.append((rx, y_top + 1, reg, "right"))
                                for cx in range(lx + 1, rx):
                                    if (reg := cell_region.get((cx, y_top + 1))) is not None:
                                        top_exits.append((cx, y_top + 1, reg, "center"))
                                    elif (
                                        y_top + 2 < h
                                        and (cx, y_top + 1) in passable
                                        and (cx, y_top + 2) in (beam_v | beam_h | corridor_v)
                                        and (reg := cell_region.get((cx, y_top + 2))) is not None
                                    ):
                                        top_exits.append((cx, y_top + 2, reg, "center"))
                            if entry_regs or top_exits or any(
                                (m[0] in (lx, rx) and y_bot <= m[1] <= y_top + 1)
                                or (lx < m[0] < rx and m[1] == y_top + 1)
                                for m in geometry.points(Feature.PORTAL)
                            ):
                                shaft_id += 1
                                chimneys.append(
                                    ChimneyShaft(
                                        shaft_id=shaft_id,
                                        left_wall_x=lx,
                                        right_wall_x=rx,
                                        width_tiles=width_w,
                                        y_bot=y_bot,
                                        y_top=y_top,
                                        interior_region_cells=tuple(interior_regs),
                                        entry_cells=tuple(entry_regs),
                                        top_exits=tuple(top_exits),
                                    )
                                )
                    y += 1

    return OrdinaryTopology(
        width=w,
        height=h,
        water=water,
        allow_hazard=allow_hazard,
        rules=rules,
        cell_region=cell_region,
        regions=regions,
        undirected_adj=dict(undirected),
        directed_drops=directed_drops,
        passable_cells=frozenset(passable),
        hazard_zone=frozenset(hazard_zone),
        slope_cells=slope_cells,
        standable_cells=frozenset(standable),
        crawlable_cells=frozenset(crawlable),
        beam_v_cells=frozenset(beam_v),
        beam_h_cells=frozenset(beam_h),
        corridor_v_cells=frozenset(corridor_v),
        reciprocal_pipes=reciprocal_pipes,
        chimneys=tuple(chimneys),
    )


def _trace_local_drop(geometry, topology, start_x, start_y):
    """Trace a bounded gravity drop from outside a portal mouth to the first valid region."""
    y = start_y
    path = []
    dropped = 0
    while y >= 0 and dropped <= topology.rules.max_safe_drop_tiles:
        cur = (start_x, y)
        if cur not in topology.passable_cells:
            break
        path.append(cur)
        reg = topology.cell_region.get(cur)
        if reg is not None:
            return reg, cur, tuple(path), dropped
        y -= 1
        dropped += 1
    return None


def attach_portals(geometry, topology, exits):
    """Stage 2: Independently attach each exported portal's exit and entry to ordinary regions."""
    pipes_by_start = {
        tuple(p["start"]): p for p in geometry.terrain["shortcuts"] if p["kind"] == "exit"
    }
    attachments = {}
    for ex in exits:
        if ex.status != "exported" or not ex.portal:
            continue
        mouth = ex.portal.cell
        pipe = pipes_by_start.get(mouth)
        if not pipe or len(pipe["path"]) < 2:
            attachments[ex.slot] = PortalAttachment(
                ex.slot, mouth, "exit", (0, 0), {}, {},
                exit_reason="invalid_shortcut_path", entry_reason="invalid_shortcut_path",
            )
            continue
        mx, my = mouth
        dx = pipe["path"][1][0] - mx
        dy = pipe["path"][1][1] - my
        if mouth not in topology.passable_cells:
            reason = _unattached_reason(geometry, topology, mouth, (dx, dy))
            attachments[ex.slot] = PortalAttachment(
                ex.slot, mouth, "exit", (dx, dy), {}, {},
                exit_reason=reason, entry_reason=reason,
            )
            continue
        out_x, out_y = mx - dx, my - dy
        exit_regs = {}
        entry_regs = {}

        def record_exit(reg, anchor, cells, drop_tiles):
            prev = exit_regs.get(reg)
            if prev is None or (drop_tiles, len(cells)) < (prev[2], len(prev[1])):
                exit_regs[reg] = (anchor, tuple(cells), drop_tiles)

        def record_entry(reg, anchor, cells, drop_tiles):
            prev = entry_regs.get(reg)
            if prev is None or (drop_tiles, len(cells)) < (prev[2], len(prev[1])):
                entry_regs[reg] = (anchor, tuple(cells), drop_tiles)

        if dy == 0 and dx != 0:
            # Horizontal portal: emerges to (mx - dx, my) / (mx, my).
            for seed in ((out_x, my), (mx, my)):
                if seed not in topology.passable_cells:
                    continue
                if seed in topology.cell_region:
                    reg = topology.cell_region[seed]
                    record_exit(reg, seed, [mouth, seed], 0)
                    record_entry(reg, seed, [seed, mouth], 0)
            # Bounded local crawl / 1-tile lip step-out / drop when immediate cell lacks support.
            if (out_x, my) in topology.passable_cells:
                # 1-tile lip outside mouth: step off to (mx - 2*dx, my) or drop down (out_x, my - 1).
                if (out_x, my) in topology.cell_region:
                    reg_lip = topology.cell_region[out_x, my]
                    # Also allow exiting directly off a 1-tile lip if step-off drops cleanly.
                    step_x = mx - 2 * dx
                    if (step_x, my) in topology.passable_cells and (step_x, my) not in topology.crawlable_cells:
                        drop = _trace_local_drop(geometry, topology, step_x, my - 1)
                        if drop is not None:
                            d_reg, d_anchor, d_path, d_tiles = drop
                            record_exit(d_reg, d_anchor, [mouth, (out_x, my), (step_x, my), *d_path], d_tiles + 1)
                else:
                    drop = _trace_local_drop(geometry, topology, out_x, my - 1)
                    if drop is not None:
                        d_reg, d_anchor, d_path, d_tiles = drop
                        record_exit(d_reg, d_anchor, [mouth, (out_x, my), *d_path], d_tiles + 1)
                # Local 1-tile step up/down onto slope adjacent to (out_x, my) e.g. SU_A02.
                for side_x in (out_x - dx, out_x + dx):
                    for side_y in (my - 1, my, my + 1):
                        cand = (side_x, side_y)
                        if cand in topology.cell_region and (out_x, my) in topology.crawlable_cells:
                            reg = topology.cell_region[cand]
                            record_exit(reg, cand, [mouth, (out_x, my), cand], max(0, my - side_y))
                            if side_y <= my + 1:
                                record_entry(reg, cand, [cand, (out_x, my), mouth], max(0, side_y - my))
                # Entry from adjacent vertical/horizontal beam at (out_x, my) or (mx - 2*dx, my).
                for bx in (out_x, mx - 2 * dx):
                    if (bx, my) in topology.cell_region and (bx, my) in (topology.beam_v_cells | topology.beam_h_cells):
                        reg = topology.cell_region[bx, my]
                        record_entry(reg, (bx, my), [(bx, my), (out_x, my), mouth], 0)
                        record_exit(reg, (bx, my), [mouth, (out_x, my), (bx, my)], 0)

        elif dx == 0 and dy == -1:
            # Downward floor mouth opening upward to (mx, my + 1).
            above = (mx, my + 1)
            raw_above = geometry.raw(*above)
            if raw_above and raw_above[0] == FLOOR and topology.rules.allow_drop_through_oneway:
                # Floor pipe capped with one-way FLOOR: player stands at (mx, my + 2) and passes through FLOOR.
                top = (mx, my + 2)
                if top in topology.cell_region:
                    reg = topology.cell_region[top]
                    record_exit(reg, top, [mouth, above, top], 0)
                    record_entry(reg, top, [top, above, mouth], 0)
                # Or adjacent cells beside the one-way cap.
                for side_x in (mx - 1, mx + 1):
                    if (side_x, my + 2) in topology.cell_region and top in topology.passable_cells:
                        reg = topology.cell_region[side_x, my + 2]
                        record_exit(reg, (side_x, my + 2), [mouth, above, top, (side_x, my + 2)], 0)
                        record_entry(reg, (side_x, my + 2), [(side_x, my + 2), top, above, mouth], 1)
            elif above in topology.passable_cells:
                if above in topology.cell_region:
                    reg = topology.cell_region[above]
                    record_exit(reg, above, [mouth, above], 0)
                    record_entry(reg, above, [above, mouth], 0)
                else:
                    # Mouth is at bottom of a shaft or opens beside ledges (mx +- 1, my + 1).
                    for side_x in (mx - 1, mx + 1):
                        if (side_x, my + 1) in topology.cell_region:
                            reg = topology.cell_region[side_x, my + 1]
                            record_exit(reg, (side_x, my + 1), [mouth, above, (side_x, my + 1)], 0)
                            record_entry(reg, (side_x, my + 1), [(side_x, my + 1), above, mouth], 1)
                        elif (side_x, my + 1) in topology.passable_cells:
                            drop = _trace_local_drop(geometry, topology, side_x, my)
                            if drop is not None:
                                d_reg, d_anchor, d_path, d_tiles = drop
                                record_exit(d_reg, d_anchor, [mouth, above, (side_x, my + 1), *d_path], d_tiles + 1)
                # Can also enter from higher up in the same shaft via drop into (mx, my).
                y_scan = my + 1
                while y_scan < topology.height and y_scan - my <= topology.rules.max_safe_drop_tiles:
                    cur = (mx, y_scan)
                    if cur not in topology.passable_cells:
                        break
                    if cur in topology.cell_region:
                        reg = topology.cell_region[cur]
                        record_entry(reg, cur, [cur, mouth], y_scan - my)
                        break
                    y_scan += 1

        elif dx == 0 and dy == 1:
            # Upward ceiling mouth opening downward to (mx, my - 1).
            below = (mx, my - 1)
            if below in topology.passable_cells:
                # Exit downward: connect to beam/crawl at below or free-fall drop to floor below.
                drop = _trace_local_drop(geometry, topology, mx, my - 1)
                if drop is not None:
                    d_reg, d_anchor, d_path, d_tiles = drop
                    record_exit(d_reg, d_anchor, [mouth, *d_path], d_tiles)
                # Entry upward: ONLY via climbable beam/corridor or direct supported tile at below.
                if below in topology.cell_region and below in (
                    topology.beam_v_cells | topology.beam_h_cells | topology.corridor_v_cells | topology.crawlable_cells
                ):
                    reg = topology.cell_region[below]
                    record_entry(reg, below, [below, mouth], 0)
                elif (mx, my - 2) in topology.cell_region and (mx, my - 2) in topology.standable_cells:
                    # 1.7-tile standing reach can directly enter ceiling mouth 2 tiles above standing floor.
                    reg = topology.cell_region[mx, my - 2]
                    record_entry(reg, (mx, my - 2), [(mx, my - 2), below, mouth], 0)

        exit_reason = None if exit_regs else _unattached_reason(geometry, topology, mouth, (dx, dy))
        entry_reason = None if entry_regs else _unattached_reason(geometry, topology, mouth, (dx, dy), is_entry=True)
        attachments[ex.slot] = PortalAttachment(
            slot=ex.slot,
            mouth=mouth,
            pipe_kind="exit",
            direction=(dx, dy),
            exit_regions=exit_regs,
            entry_regions=entry_regs,
            exit_reason=exit_reason,
            entry_reason=entry_reason,
        )
    return attachments


def _unattached_reason(geometry, topology, mouth, direction, *, is_entry=False):
    mx, my = mouth
    dx, dy = direction
    out = (mx - dx, my - dy)
    if topology.water != -1 and (mouth[1] <= topology.water or out[1] <= topology.water):
        return "portal_submerged_in_water"
    if not topology.allow_hazard and (mouth in topology.hazard_zone or out in topology.hazard_zone):
        return "portal_blocked_by_hazard"
    if out not in topology.passable_cells:
        return "portal_mouth_obstructed"
    if is_entry and dx == 0 and dy == 1:
        return "ceiling_portal_requires_jump_or_beam"
    return "no_local_ordinary_attachment"
