import {resolveCreatureSymbol} from "./creatures.js";
import {mapIcon, roomBounds} from "./chart.js";

const NODES = {
  normal: ["普通快捷管道", "Normal"], exit: ["跨房间管道", "RoomExit"],
  gate_crossing: ["跨区交通管道", "RegionTransportation"], den: ["生物巢穴入口", "CreatureHole"],
  sealed: ["封闭管道", "DeadEnd"], dead: ["死路管道", "DeadEnd"],
  npc: ["NPC 通行点", "NPCTransportation"], transport: ["区域交通入口", "RegionTransportation"],
  hive: ["蝠蝇巢", "hivetile"], waterfall: ["落水点", "waterfall"],
  garbagehole: ["垃圾虫巢", "garbagehole"], wormgrass: ["舌草", "wormgrass"]
};
const NODE_TOGGLES = {normal: "pipes", exit: "exits", gate_crossing: "gate-crossings", den: "dens",
  sealed: "sealed", dead: "dead", npc: "npc", transport: "transports"};
const TRACE_TOGGLES = {normal: "room-traces", exit: "connections", gate_crossing: "connections",
  den: "creature-traces", npc: "creature-traces", transport: "creature-traces",
  sealed: "blocked-traces", dead: "blocked-traces"};
const ENTITY_NAMES = {
  Green: "绿蜥蜴", Pink: "粉蜥蜴", Blue: "蓝蜥蜴", Yellow: "黄蜥蜴", Cyan: "青蜥蜴",
  Red: "红蜥蜴", White: "白蜥蜴", Black: "黑蜥蜴", Scavenger: "拾荒者",
  EggBug: "蛋虫", DropBug: "伏击虫", SpitterSpider: "喷吐蜘蛛", BigSpider: "大蜘蛛",
  SmallNeedleWorm: "小针虫", BigNeedleWorm: "大针虫", NONE: "空巢"
};
const OBJECT_NAMES = {
  DangleFruit: "蓝果", SeedCob: "爆米花植株", KarmaFlower: "业力花", DataPearl: "珍珠",
  UniqueDataPearl: "区域珍珠", BlueToken: "蓝色解锁物", GreenToken: "角色解锁", GoldToken: "金色解锁物",
  RedToken: "红色解锁物", WhiteToken: "广播解锁物", DevToken: "开发者解锁物",
  UnlockToken: "解锁物", CollectToken: "收集解锁物",
  ScavengerOutpost: "拾荒者收费站", ScavengerTreasury: "拾荒者藏品 / 商人"
};
const LEVEL_NAMES = {overview: "区域总览", browse: "房间浏览", detail: "房间细节"};
const ROOM_TAGS = {SHELTER: "庇护所", ANCIENTSHELTER: "远古庇护所", GATE: "业力门",
  SWARMROOM: "蝙蝠群房间", SCAVOUTPOST: "拾荒者收费站", SCAVTRADER: "拾荒者商人",
  PERF_HEAVY: "高负荷房间", NOTRACKERS: "无物品追踪", ARENA: "竞技房间"};
const SVG = "http://www.w3.org/2000/svg";

function element(tag, value, className) {
  const node = document.createElement(tag);
  if (value) node.textContent = value;
  if (className) node.className = className;
  return node;
}

function localStyleOptions() {
  const ids = ["geometry", ...new Set(Object.values(TRACE_TOGGLES)), ...Object.values(NODE_TOGGLES), "creatures", "tags", "food",
    "pearl", "unlock", "items", "other", "hide-reveals"];
  const settings = Object.fromEntries(ids.map(id => [id, document.getElementById("show-" + id).checked]));
  settings.mode = document.getElementById("static-mode").value;
  if (settings.mode !== "custom") {
    settings.creatures = settings.dens = false;
    settings.food = settings.mode !== "none";
  }
  settings.poi = document.getElementById("poi").checked;
  return settings;
}

function mapLabel(room, tags, showTag) {
  const name = element("span", room.id, "detail-room-name");
  if (showTag && tags?.length) {
    const text = tags.map(tag => ROOM_TAGS[tag] ?? tag).join("　");
    name.append(element("small", text));
  }
  return L.divIcon({className: "detail-room-label", html: name, iconSize: [120, 20], iconAnchor: [60, 23]});
}

function roomVector(room, geometry) {
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("viewBox", `0 0 ${room.width} ${room.height}`);
  svg.setAttribute("preserveAspectRatio", "none");
  svg.classList.add("room-vector");
  svg.dataset.room = room.id;
  for (const name of ["edge", "beams"]) {
    if (!geometry[name]) continue;
    const path = document.createElementNS(SVG, "path");
    path.setAttribute("d", geometry[name]);
    path.setAttribute("vector-effect", "non-scaling-stroke");
    path.classList.add("vector-" + name);
    svg.append(path);
  }
  return svg;
}

function displaySpecies(creature) {
  const localized = ENTITY_NAMES[creature];
  return localized && creature !== "NONE" ? `${localized} · ${creature}` : (localized || creature);
}

function matches(entry, group) {
  return group === "all" || (entry.lineage ? entry.lineage.some(step => step.group === group) : entry.group === group);
}

function conditions(entry) {
  return [entry.night && "夜间", entry.precycle && "周期前降雨", entry.attributes && `条件 ${entry.attributes}`]
    .filter(Boolean).join(" · ");
}

export class DetailLayer {
  constructor(chart, request, jump, targetAllowed) {
    this.chart = chart;
    this.map = chart.map;
    this.request = request;
    this.jump = jump;
    this.targetAllowed = targetAllowed;
    this.symbols = {};
    this.cache = new Map();
    this.unplaced = new Map();
    this.generation = 0;
    this.hash = "";
    const terrainPane = this.map.createPane("room-vectors");
    terrainPane.style.zIndex = 360;
    terrainPane.style.pointerEvents = "none";
    const labelPane = this.map.createPane("room-labels");
    labelPane.style.zIndex = 590;
    labelPane.style.pointerEvents = "none";
    this.terrain = L.layerGroup().addTo(this.map);
    this.lines = L.layerGroup().addTo(this.map);
    this.markers = L.layerGroup().addTo(this.map);
    this.labels = L.layerGroup().addTo(this.map);
  }

  setSymbols(symbols) {
    this.symbols = symbols;
    const labels = {shelter: "庇护所", gate: "业力门", Normal: "快捷管道",
      RoomExit: "房间出口", CreatureHole: "生物巢穴"};
    for (const [id, label] of Object.entries(labels)) {
      const item = document.querySelector(`[data-symbol="${id}"]`);
      const icon = symbols.symbols?.[id] || symbols.room_tags?.[id];
      item.replaceChildren();
      if (icon) {
        const image = document.createElement("img");
        image.alt = "";
        image.src = `/map-symbols/${icon}.png?v=trim1`;
        item.append(image);
      }
      item.append(document.createTextNode(label));
    }
    this.hash = "";
    this.schedule();
  }

  schedule() {
    if (this.timer) return;
    this.timer = setTimeout(() => {
      this.timer = null;
      this.update();
    }, 70);
  }

  clear() {
    this.chart.setPipeDetails([]);
    this.controller?.abort();
    this.generation += 1;
    this.hash = "";
    this.map.closePopup();
    this.clearLayers();
    this.chart.showShelterOverview(new Set());
  }

  clearLayers() {
    this.terrain.clearLayers();
    this.lines.clearLayers();
    this.markers.clearLayers();
    this.labels.clearLayers();
    document.getElementById("spawn-unplaced").hidden = true;
  }

  level() {
    const manual = document.getElementById("detail-level").value;
    if (manual !== "auto") return manual;
    const zoom = this.map.getZoom();
    if (zoom >= 2.5 || (zoom >= 1 && this.chart.focusedRoom)) return "detail";
    return zoom >= 0.75 ? "browse" : "overview";
  }

  visibleRooms(data, level) {
    const area = this.map.getBounds().pad(.06);
    const center = this.map.getCenter();
    const rooms = Object.values(data.rooms).filter(room => this.chart.painted?.has(room.id)
      && Number.isFinite(room.x) && Number.isFinite(room.y) && room.width > 0 && room.height > 0
      && area.intersects(L.latLngBounds(roomBounds(room))));
    const distance = (room) => Math.hypot(center.lat - room.y - room.height / 2, center.lng - room.x - room.width / 2);
    rooms.sort((a, b) => distance(a) - distance(b));
    return level === "detail" ? rooms : rooms.slice(0, 18);
  }

  detailRooms(rooms) {
    if (this.chart.layout === "flat") return rooms.slice(0, 10);
    const selected = rooms.find(room => room.id === this.chart.focusedRoom)
      || rooms.find(room => room.id === this.chart.activeRoom) || rooms[0];
    return selected ? rooms.filter(room => room.layer === selected.layer).slice(0, 10) : [];
  }

  async update() {
    const data = this.chart.data;
    const level = this.level();
    const scope = this.map.getContainer();
    scope.dataset.detailLevel = level;
    if (this.chart.focusedRoom) scope.dataset.focusedRoom = this.chart.focusedRoom;
    else delete scope.dataset.focusedRoom;
    document.getElementById("detail-indicator").textContent = LEVEL_NAMES[level];
    document.getElementById("legend-detail").hidden = level === "overview";
    if (!data || level === "overview") {
      this.clear();
      return;
    }
    const settings = localStyleOptions();
    const selected = document.getElementById("static-group").value;
    const group = selected === "linked" ? document.getElementById("creature-group").value : selected;
    const visible = this.visibleRooms(data, level);
    const rooms = level === "detail" ? this.detailRooms(visible) : visible;
    // A visible connection can end on another depth. Load both pipe paths
    // without adding labels, objects or terrain from the other depth.
    const requested = [...rooms];
    if (level === "detail" && visible.length > rooms.length) {
      const neighbors = new Set(rooms.flatMap(room => (data.connections[room.id] ?? []).map(edge => edge.target)));
      for (const room of visible) {
        if (requested.length === 20) break;
        if (!rooms.includes(room) && neighbors.has(room.id)) requested.push(room);
      }
    }
    rooms.sort((a, b) => a.id.localeCompare(b.id));
    const prefix = `${data.map_id}/${data.id}/${level}/`;
    const hideUnvisited = document.getElementById("spoilers").checked;
    const hash = JSON.stringify([prefix, rooms.map(room => room.id), requested.map(room => room.id).sort(),
      group, settings, hideUnvisited]);
    if (hash === this.hash) return;
    this.hash = hash;
    this.controller?.abort();
    const controller = new AbortController();
    this.controller = controller;
    const generation = ++this.generation;
    const missing = requested.filter(room => !this.cache.has(prefix + room.id));
    try {
      if (missing.length) {
        const query = new URLSearchParams({rooms: missing.map(room => room.id).join(","), view: level});
        const response = await this.request(`/api/maps/${data.map_id}/regions/${data.id}/details?${query}`, controller.signal);
        for (const [id, value] of Object.entries(response.rooms)) this.cache.set(prefix + id, value);
        if (response.offscreen) this.unplaced.set(prefix, response.offscreen);
        while (this.cache.size > 100) this.cache.delete(this.cache.keys().next().value);
      }
      if (generation !== this.generation || data !== this.chart.data) return;
      const entry = room => [room, this.cache.get(prefix + room.id)];
      this.chart.setPipeDetails(level === "detail" ? requested.map(entry) : []);
      const entries = rooms.map(entry);
      const focused = entries.find(([room]) => room.id === this.chart.focusedRoom);
      if (focused && !focused[1]?.available)
        document.getElementById("detail-indicator").textContent = "房间细节暂缺";
      this.render(entries, data.id, level, settings, group);
      if (level === "detail" && settings.creatures) {
        const offscreen = hideUnvisited ? [] : this.unplaced.get(prefix) || [];
        this.renderUnplaced(entries, offscreen, group);
      }
    } catch (error) {
      if (!controller.signal.aborted && data === this.chart.data) {
        document.getElementById("detail-indicator").textContent = "房间细节暂不可用";
        this.chart.setPipeDetails([]);
        this.clearLayers();
      }
    }
  }

  renderUnplaced(rooms, offscreen, group) {
    const list = document.getElementById("spawn-unplaced-list");
    list.replaceChildren();
    const summaries = [["区域外刷新", offscreen], ...rooms.map(([room, detail]) => [room.id, detail?.unmapped_spawns || []])];
    for (const [label, spawns] of summaries) {
      for (const spawn of spawns) for (const entry of spawn.entries.filter(value => matches(value, group))) {
        const names = entry.lineage
          ? entry.lineage.map(stage => displaySpecies(stage.creature)).join(" → ")
          : `${displaySpecies(entry.creature)} × ${entry.count}`;
        const condition = conditions(entry);
        list.append(element("li", `${label} · 节点 ${spawn.den} · ${names}${condition ? " · " + condition : ""}`));
      }
    }
    document.getElementById("spawn-unplaced").hidden = !list.childElementCount;
  }

  render(rooms, region, level, settings, group) {
    this.clearLayers();
    const detailed = level === "detail";
    const shelterEntrances = new Set();
    for (const [room, detail] of rooms) {
      const tags = settings.poi && this.chart.sheltersWithEntrances.has(room.id)
        ? detail?.tags?.filter(tag => tag !== "SHELTER" && tag !== "ANCIENTSHELTER") : detail?.tags;
      L.marker([room.y + room.height, room.x + room.width / 2], {
        pane: "room-labels", icon: mapLabel(room, tags, settings.tags), interactive: false, keyboard: false,
      }).addTo(this.labels);
      if (!detail?.available) continue;
      if (detailed && settings.geometry && detail.geometry) {
        L.svgOverlay(roomVector(room, detail.geometry), roomBounds(room), {pane: "room-vectors"}).addTo(this.terrain);
      }
      this.renderNodes(room, detail, region, detailed, settings, shelterEntrances);
      this.renderObjects(room, detail, settings, detailed);
      if (detailed && settings.creatures) {
        for (const den of detail.spawns) this.renderDen(room, den, group);
      }
    }
    this.chart.showShelterOverview(shelterEntrances);
  }

  renderNodes(room, detail, region, detailed, settings, shelterEntrances) {
    const traces = new Set();
    for (const node of detail.markers) {
      if (settings.mode !== "custom" && ["hive", "wormgrass", "garbagehole"].includes(node.kind)) continue;
      const exit = ["exit", "gate_crossing", "sealed"].includes(node.kind);
      if (!detailed && !exit) continue;
      const trace = TRACE_TOGGLES[node.kind];
      // An atlas mismatch keeps the schematic link, never a second, offset stroke.
      const joined = node.kind === "exit" && this.chart.connectedPairs.has(room.id + ":" + node.target?.room);
      if (detailed && settings[trace] && !joined && node.path?.length >= 2) {
        const key = [node.point.join("/"), node.end.join("/")].sort().join(":");
        if (!traces.has(key)) {
          traces.add(key);
          L.polyline(node.path.map(point => this.chart.point(room.id, point)),
            {color: "#8bbdb8", weight: 1.5, opacity: .62, renderer: this.chart.endpointRenderer,
              className: "pipe-trace trace-" + node.kind, smoothFactor: 0,
              dashArray: "3 3", interactive: false}).addTo(this.lines);
        }
      }
      const target = node.target;
      const allowed = target && this.targetAllowed(target);
      const shelter = settings.poi && node.kind === "exit" && room.poi !== "shelter" && allowed && target.region === region
        && this.chart.data.rooms[target.room]?.poi === "shelter";
      if (settings.poi && node.kind === "exit" && this.chart.sheltersWithEntrances.has(room.id)) continue;
      if (!shelter && !settings[NODE_TOGGLES[node.kind] ?? "tags"]) continue;
      const [typeLabel, icon] = NODES[node.kind];
      const facility = shelter ? "shelter" : settings.poi && node.kind === "exit" &&
        detail.anchor?.join(",") === node.point.join(",") && room.poi;
      const label = shelter ? `庇护所入口 · ${target.room}` : facility ? (facility === "shelter" ? "庇护所入口" : "业力门入口") : typeLabel;
      const sprite = (facility ? this.symbols.room_tags?.[facility] : null) ?? this.symbols.symbols?.[icon];
      const popup = element("section", null, "detail-popup");
      popup.append(element("strong", label), element("p", `${room.id} · 地形格 (${node.tile.join(", ")})`));
      if (node.tile_count > 1) popup.append(element("p", `这一处覆盖 ${node.tile_count} 个地形格。`));
      if (allowed) {
        const text = node.kind === "normal" ? "查看另一端"
          : `前往 ${target.room}${target.region !== region ? ` · ${target.region}` : ""}`;
        popup.append(element("p", `目标 ${target.room}${target.tile ? ` · 地形格 (${target.tile.join(", ")})` : " · 出口坐标缺失"}`));
        const button = element("button", text);
        button.type = "button";
        button.addEventListener("click", () => {
          this.map.closePopup();
          this.jump(target);
        });
        if (target.next_room) popup.append(element("p", `出门后连接 ${target.next_room}`));
        popup.append(button);
      } else if (target) popup.append(element("p", "探索筛选已隐藏目标房间"));
      else if (node.kind === "transport" || node.kind === "npc") {
        popup.append(element("p", "目的地受游戏状态影响"));
      }
      this.marker(room, node.point, node.kind, label, sprite, popup, node.id);
      if (shelter) shelterEntrances.add(`${room.id}/${target.room}`);
    }
  }

  renderObjects(room, detail, settings, detailed) {
    for (const item of detail.objects) {
      if (item.kind === "GhostSpot") continue;
      if (settings.mode !== "custom" && item.group !== "food") continue;
      if (settings.mode === "blue" && item.kind !== "DangleFruit") continue;
      const poi = ["toll", "merchant"].includes(item.group);
      const revealing = ["pearl", "unlock"].includes(item.group);
      if ((revealing && settings["hide-reveals"]) || (poi ? !settings.tags : !detailed || !settings[item.group])) continue;
      const label = item.placement === "entrance" ? `${ROOM_TAGS[item.kind]}房间入口` : OBJECT_NAMES[item.kind] || item.kind;
      const popup = element("section", null, "detail-popup");
      popup.append(element("strong", label), element("p", `${room.id} · ${item.kind}`),
        element("p", item.placement === "entrance" ? "世界文件标记的房间，以可用入口定位" : "房间设置中的静态放置位置"));
      if (item.condition) popup.append(element("p", item.condition));
      const sprite = (poi ? this.symbols.room_tags?.[item.group] : null) || item.sprite;
      this.marker(room, item.point, item.group, label, sprite, popup);
    }
  }

  renderDen(room, den, group) {
    const entries = den.entries.filter(entry => matches(entry, group));
    if (!entries.length) return;
    const popup = element("section", null, "detail-popup spawn-popup");
    popup.append(element("strong", `${room.id} · 巢穴 ${den.den}`),
      element("p", den.tile ? `剧情静态生成配置 · 地形格 (${den.tile.join(", ")})` : "剧情静态生成配置 · 社区地图"));
    let icon = null;
    let count = 0;
    for (const entry of entries) {
      count += entry.count;
      if (entry.lineage) {
        const active = entry.lineage.find(step => step.creature !== "NONE" && (group === "all" || step.group === group))
          || entry.lineage.find(step => step.creature !== "NONE");
        icon ||= resolveCreatureSymbol(this.symbols, active?.creature);
        const lineage = element("details", null, "spawn-lineage");
        lineage.append(element("summary", `Lineage · ${displaySpecies(entry.creature)}${entry.night ? " · 夜间" : ""}`));
        const stages = element("ol");
        for (const step of entry.lineage) {
          const condition = conditions(step);
          stages.append(element("li", `${displaySpecies(step.creature)} · 晋级概率 ${+(step.chance * 100).toFixed(2)}%${condition ? " · " + condition : ""}`));
        }
        lineage.append(stages);
        popup.append(lineage);
      } else {
        icon ||= resolveCreatureSymbol(this.symbols, entry.creature);
        const condition = conditions(entry);
        popup.append(element("p", `${displaySpecies(entry.creature)} × ${entry.count}${condition ? " · " + condition : ""}`));
      }
    }
    this.marker(room, den.point, "spawn", "静态生物生成", icon, popup, den.den, count);
  }

  marker(room, point, kind, title, sprite, popup, id, count) {
    const marker = L.marker(this.chart.point(room.id, point), {title: `${title} · ${room.id}`, alt: title,
      icon: mapIcon(sprite, title, "symbol-" + kind, count),
      zIndexOffset: kind === "spawn" ? 340 : 200}).addTo(this.markers);
    marker.getElement().dataset.room = room.id;
    marker.getElement().dataset.kind = kind;
    if (id != null) marker.getElement().dataset.id = id;
    marker.bindPopup(popup, {maxWidth: 310});
  }
}
