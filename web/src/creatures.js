const mediaMotion = matchMedia("(prefers-reduced-motion: reduce)");

export const CREATURE_NAMES = {
  PinkLizard: "粉蜥蜴", Pink: "粉蜥蜴",
  GreenLizard: "绿蜥蜴", Green: "绿蜥蜴",
  BlueLizard: "蓝蜥蜴", Blue: "蓝蜥蜴",
  YellowLizard: "黄蜥蜴", Yellow: "黄蜥蜴",
  WhiteLizard: "白蜥蜴", White: "白蜥蜴",
  BlackLizard: "黑蜥蜴", Black: "黑蜥蜴",
  RedLizard: "红蜥蜴", Red: "红蜥蜴",
  CyanLizard: "青蜥蜴", Cyan: "青蜥蜴",
  Salamander: "蝾螈",
  CaramelLizard: "焦糖蜥蜴", Caramel: "焦糖蜥蜴", SpitLizard: "焦糖蜥蜴",
  StrawberryLizard: "草莓蜥蜴", Strawberry: "草莓蜥蜴",
  EelLizard: "鳗鱼蜥蜴", Eel: "鳗鱼蜥蜴",
  TrainLizard: "列车蜥蜴", Train: "列车蜥蜴",
  ZoopLizard: "舌蜥蜴",
  BasiliskLizard: "蛇怪蜥蜴",
  BlizzardLizard: "暴雪蜥蜴",
  IndigoLizard: "靛蓝蜥蜴",
  PeachLizard: "桃色蜥蜴",
  Fly: "蝠蝇", Batfly: "蝠蝇", WormGrass: "舌草",
  CicadaA: "白蝉乌贼", CicadaB: "黑蝉乌贼",
  Snail: "爆破蜗牛",
  Leech: "红水蛭", SeaLeech: "蓝水蛭", JungleLeech: "丛林水蛭",
  Vulture: "秃鹫", KingVulture: "魔王秃鹫", MirosVulture: "钢鸟秃鹫",
  GarbageWorm: "垃圾虫",
  LanternMouse: "灯笼鼠",
  Spider: "小蜘蛛", BigSpider: "大蜘蛛", SpitterSpider: "喷吐蜘蛛", MotherSpider: "母蜘蛛",
  JetFish: "喷射鱼",
  BigEel: "利维坦", Leviathan: "利维坦",
  Deer: "雨鹿",
  TubeWorm: "钩虫",
  DaddyLongLegs: "长腿菌", BrotherLongLegs: "棕长腿菌", HunterDaddy: "猎手长腿菌",
  TentaclePlant: "海带怪", PoleMimic: "拟态草",
  MirosBird: "钢鸟",
  TempleGuard: "守卫者",
  Centipede: "蜈蚣", SmallCentipede: "小蜈蚣", RedCentipede: "红蜈蚣", Centiwing: "飞蜈蚣", AquaCenti: "水蜈蚣",
  Scavenger: "拾荒者", ScavengerElite: "精英拾荒者", EliteScavenger: "精英拾荒者", ScavengerKing: "拾荒者首领",
  ScavengerDisciple: "拾荒者门徒", ScavengerTemplar: "拾荒者圣殿卫",
  Overseer: "监视者",
  VultureGrub: "秃鹫幼虫", Hazer: "墨鱼",
  EggBug: "蛋虫", FireBug: "火虫",
  SmallNeedleWorm: "小针虫", BigNeedleWorm: "大针虫",
  DropBug: "伏击虫",
  Inspector: "监察者",
  Yeek: "跃蛙",
  SlugNPC: "蛞蝓猫幼崽",
  SmallMoth: "小蛾", BigMoth: "大蛾",
  MothGrub: "蛾幼虫", Frog: "青蛙", Rat: "鼠", Rattler: "响尾蛇", DrillCrab: "钻蟹",
};

const SYMBOL_ALIASES = {
  Templar: "ScavengerTemplar", Disciple: "ScavengerDisciple",
  Basilisk: "BasiliskLizard", Blizzard: "BlizzardLizard", Indigo: "IndigoLizard", Peach: "PeachLizard",
  RotBehemoth: "RotLoach", RBehemoth: "RotLoach", BigRot: "RotLoach",
  Cicada: "CicadaA",
  Fly: "batfly", Batfly: "batfly", WormGrass: "wormgrass",
  FireBug: "Firebug",
  AquaCenti: "Aquapede",
  HunterDaddy: "HunterDaddy",
  CaramelLizard: "Caramel",
  StrawberryLizard: "Strawberry",
  EelLizard: "Eel",
  TrainLizard: "Train",
  SpitLizard: "SpitLizard",
  EliteScavenger: "ScavengerElite",
};

const aliasesByName = new Map(Object.entries(SYMBOL_ALIASES).map(([name, id]) => [name.toLowerCase(), id]));

const PRECISION_LABELS = {
  precise: "精确物理位置",
  tile: "地形格定位",
  room: "仅房间级",
  unavailable: "位置不可用",
};

const THREAT_LABELS = {
  potential_danger: "潜在危险",
  food: "常见食物",
  neutral: "中立 / 视关系而定",
  friendly: "友好 / 驯服",
  unknown: "关系未知",
};

const VARIANT_LABELS = {
  small: "幼体", medium: "中型", large: "大型",
  rot: "腐化", proto: "原生腐化",
  elite: "精英", king: "首领", pup: "幼崽",
};

export function localizedSpecies(species) {
  const cn = CREATURE_NAMES[species] || (species?.endsWith("Lizard") ? CREATURE_NAMES[species.slice(0, -6)] : null);
  return cn ? `${cn} · ${species}` : species || "未知生物";
}

export function resolveCreatureSymbol(symbols, species, variant) {
  const map = symbols?.symbols;
  if (!map || !species) return null;
  if (species === "Centipede") {
    if (variant === "small" && map.SmallCentipede) return map.SmallCentipede;
    if (variant === "large" && map.BigCentipede) return map.BigCentipede;
  }
  if (species === "Scavenger") {
    if (variant === "king" && map.ScavengerKing) return map.ScavengerKing;
    if (variant === "elite" && map.ScavengerElite) return map.ScavengerElite;
  }
  if (map[species]) return map[species];
  const lower = species.toLowerCase();
  const alias = aliasesByName.get(lower);
  if (alias && map[alias]) return map[alias];
  if (species.endsWith("Lizard")) {
    const shortName = species.slice(0, -6);
    if (map[shortName]) return map[shortName];
  }
  const match = Object.keys(map).find(k => k.toLowerCase() === lower);
  return match ? map[match] : null;
}

const SMALL_SWARM_SPECIES = new Set(["Fly", "Batfly", "WormGrass", "Spider", "Leech", "SeaLeech", "JungleLeech"]);

function clusterKey(creature, room) {
  return `${room}|${creature.species}|${creature.realized ? 1 : 0}|${creature.alive === false ? 0 : 1}`;
}

export function renderRoomCreatureStats(panelEl, summaryEl, listEl, state, targetRoom, options) {
  if (!panelEl || !summaryEl || !listEl) return;
  const cstate = state?.creatures_state;
  const roomId = targetRoom?.toUpperCase() || null;
  if (!options.enabled) {
    summaryEl.textContent = "实时生物 · 已关闭";
    listEl.replaceChildren();
    return;
  }
  if (!state?.telemetry || state.connection === "disconnected" || state.telemetry.status === "menu" || state.telemetry.status === "ended") {
    summaryEl.textContent = "实时生物 · 等待游戏";
    listEl.replaceChildren();
    return;
  }
  if (!cstate?.available) {
    summaryEl.textContent = "实时生物 · 当前数据源不可用";
    listEl.replaceChildren();
    return;
  }
  if (!roomId) {
    summaryEl.textContent = "实时生物 · 无当前房间";
    listEl.replaceChildren();
    return;
  }

  const all = (cstate.creatures || []).filter((c) => {
    const r = (c.mapping?.room || c.room || "").toUpperCase();
    if (r !== roomId) return false;
    if (c.realized && !options.showRealized) return false;
    if (!c.realized && !options.showAbstract) return false;
    if (c.alive === false && !options.showDead) return false;
    if (options.group !== "all" && c.group !== options.group) return false;
    return true;
  });

  const realized = all.filter(c => c.realized).length;
  const abstracted = all.length - realized;
  const staleNote = cstate.connection === "stale" ? " · 过期" : "";
  summaryEl.textContent = `${roomId} 生物 · ${realized} 实体 / ${abstracted} 抽象${staleNote}`;

  listEl.replaceChildren();
  if (!all.length) {
    const empty = document.createElement("li");
    empty.className = "room-creatures-empty";
    empty.textContent = "当前筛选下该房间暂无可观测生物";
    listEl.append(empty);
    return;
  }

  const grouped = new Map();
  for (const c of all) {
    const k = `${c.species}|${c.realized ? 1 : 0}|${c.alive === false ? 0 : 1}|${c.in_den ? 1 : 0}|${c.in_shortcut ? 1 : 0}`;
    const entry = grouped.get(k) || {sample: c, count: 0};
    entry.count += 1;
    grouped.set(k, entry);
  }
  for (const {sample, count} of grouped.values()) {
    const li = document.createElement("li");
    const flags = [];
    flags.push(sample.alive === false ? "死亡" : "存活");
    flags.push(sample.realized ? "实体化" : "抽象");
    if (sample.in_shortcut) flags.push("管道中");
    if (sample.in_den) flags.push("巢穴内");
    if (!sample.mapping?.point) flags.push("仅房间级");
    li.textContent = `${localizedSpecies(sample.species)}${count > 1 ? ` × ${count}` : ""}（${flags.join(" · ")}）`;
    listEl.append(li);
  }
}
function escapeHtml(text) {
  return String(text ?? "").replace(/[&<>"']/g, ch => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[ch]));
}

export class LiveCreatureLayer {
  constructor(chart) {
    this.chart = chart;
    this.map = chart.map;
    const pane = this.map.createPane("live-creatures");
    pane.style.zIndex = 620;
    this.markerLayer = L.layerGroup().addTo(this.map);
    this.badgeLayer = L.layerGroup().addTo(this.map);
    this.trailLayer = L.layerGroup().addTo(this.map);
    this.trailRenderer = L.svg({pane: "live-creatures"});
    this.markers = new Map();
    this.badges = new Map();
    this.trails = new Map();
    this.trailLines = new Map();
    this.symbols = {};
    this.selectedId = null;
    this.frame = 0;
    this.lastSessionKey = null;
    this.lastDataKey = null;
    this.lastDrawCount = 0;
  }

  setSymbols(symbols) {
    this.symbols = symbols || {};
    this.markers.forEach((entry) => {
      entry.styleKey = "";
    });
  }

  clear() {
    this.stop();
    this.markers.forEach(({marker}) => marker.remove());
    this.markers.clear();
    this.badges.forEach(({marker}) => marker.remove());
    this.badges.clear();
    this.trailLines.forEach((line) => line.remove());
    this.trailLines.clear();
    this.trails.clear();
    this.markerLayer.clearLayers();
    this.badgeLayer.clearLayers();
    this.trailLayer.clearLayers();
  }

  stop() {
    if (this.frame) cancelAnimationFrame(this.frame);
    this.frame = 0;
    this.markers.forEach((entry) => {
      entry.from = null;
    });
  }

  update(state, options) {
    const data = this.chart.data;
    const cstate = state?.creatures_state;
    const sessionKey = state?.telemetry?.session_id ?? null;
    const dataKey = data ? `${data.map_id}/${data.id}` : null;

    if (sessionKey !== this.lastSessionKey || dataKey !== this.lastDataKey) {
      this.clear();
      this.lastSessionKey = sessionKey;
      this.lastDataKey = dataKey;
    }

    if (!options.enabled || !data || !cstate?.available || state?.connection === "disconnected"
        || state?.telemetry?.status === "menu" || state?.telemetry?.status === "ended"
        || data.map_id !== state?.map_id) {
      this.clear();
      this.lastDrawCount = 0;
      return;
    }

    const level = options.detailLevel;
    const moving = options.live && state?.telemetry?.status === "playing" && cstate.connection === "live";
    const stale = !options.live || cstate.connection !== "live";
    const visibleCreatures = this._filterCreatures(cstate.creatures || [], options, data);
    const now = performance.now();

    if (!options.showTrails) {
      this.trailLines.forEach((line) => line.remove());
      this.trailLines.clear();
      this.trails.clear();
    } else {
      this._updateTrails(visibleCreatures, data, moving, now);
    }

    if (level === "overview") {
      this.stop();
      this.markers.forEach(({marker}) => marker.remove());
      this.markers.clear();
      this._renderRoomBadges(visibleCreatures, data);
      this.lastDrawCount = visibleCreatures.length;
      return;
    }

    this.badges.forEach(({marker}) => marker.remove());
    this.badges.clear();

    const mapped = visibleCreatures.filter((creature) => {
      const m = creature.mapping;
      if (!m?.point || !this.chart.painted?.has(m.room)) return false;
      if (creature.in_shortcut && m.source_kind !== "shortcut") return false;
      return true;
    });

    this._renderMarkers(mapped, options, moving, stale, now);
    this.lastDrawCount = mapped.length;
  }

  _filterCreatures(list, options, data) {
    const regionCode = data.id;
    const currentRoom = options.currentRoom?.toUpperCase() || null;
    return list.filter((c) => {
      const cRegion = (c.region || "").toUpperCase();
      if (cRegion && cRegion !== regionCode) return false;
      if (c.realized && !options.showRealized) return false;
      if (!c.realized && !options.showAbstract) return false;
      if (c.alive === false && !options.showDead) return false;
      if (options.group !== "all" && c.group !== options.group) return false;
      const roomName = (c.mapping?.room || c.room || "").toUpperCase();
      if (options.onlyCurrentRoom && (!currentRoom || roomName !== currentRoom)) return false;
      if (options.visibleRooms && roomName && !options.visibleRooms.has(roomName)) return false;
      return true;
    });
  }

  _renderRoomBadges(creatures, data) {
    const byRoom = new Map();
    for (const c of creatures) {
      const roomId = (c.mapping?.room || c.room || "").toUpperCase();
      const room = data.rooms?.[roomId];
      if (!room || !this.chart.painted?.has(roomId)) continue;
      let bucket = byRoom.get(roomId);
      if (!bucket) {
        bucket = {room, realized: 0, abstract: 0, dead: 0, items: []};
        byRoom.set(roomId, bucket);
      }
      if (c.realized) bucket.realized += 1;
      else bucket.abstract += 1;
      if (c.alive === false) bucket.dead += 1;
      bucket.items.push(c);
    }

    const activeRooms = new Set();
    for (const [roomId, bucket] of byRoom.entries()) {
      activeRooms.add(roomId);
      const point = [bucket.room.y + bucket.room.height / 2, bucket.room.x + bucket.room.width / 2];
      const total = bucket.items.length;
      const text = bucket.realized > 0 ? `${total}` : `~${total}`;
      const className = `live-room-badge${bucket.realized > 0 ? " has-realized" : " abstract-only"}`;
      let entry = this.badges.get(roomId);
      if (!entry) {
        const marker = L.marker(point, {
          pane: "live-creatures",
          zIndexOffset: 20,
          icon: this._badgeIcon(className, text),
        });
        marker.bindPopup(() => this._roomPopup(roomId, this.badges.get(roomId)?.items || bucket.items), {maxWidth: 300});
        marker.addTo(this.badgeLayer);
        entry = {marker, key: `${className}|${text}`, items: bucket.items};
        this.badges.set(roomId, entry);
      } else {
        entry.items = bucket.items;
        entry.marker.setLatLng(point);
        const key = `${className}|${text}`;
        if (entry.key !== key) {
          entry.marker.setIcon(this._badgeIcon(className, text));
          entry.key = key;
        }
      }
    }

    this.badges.forEach((entry, roomId) => {
      if (!activeRooms.has(roomId)) {
        entry.marker.remove();
        this.badges.delete(roomId);
      }
    });
  }

  _badgeIcon(className, text) {
    return L.divIcon({
      className: "live-room-badge-wrap",
      html: `<span class="${className}">${escapeHtml(text)}</span>`,
      iconSize: [24, 24],
      iconAnchor: [12, 12],
    });
  }

  _roomPopup(roomId, items) {
    const counts = new Map();
    for (const c of items) {
      const key = `${c.species}|${c.realized ? 1 : 0}|${c.alive === false ? 0 : 1}`;
      const prev = counts.get(key) || {species: c.species, realized: c.realized, alive: c.alive, count: 0};
      prev.count += 1;
      counts.set(key, prev);
    }
    const section = document.createElement("section");
    section.className = "detail-popup live-creature-popup";
    const title = document.createElement("strong");
    title.textContent = `${roomId} · 实时生物 (${items.length})`;
    section.append(title);
    const list = document.createElement("ul");
    list.className = "live-room-popup-list";
    for (const item of counts.values()) {
      const li = document.createElement("li");
      const status = item.alive === false ? "死亡" : item.realized ? "实体化" : "抽象";
      li.textContent = `${localizedSpecies(item.species)} × ${item.count}（${status}）`;
      list.append(li);
    }
    section.append(list);
    return section;
  }

  _collapseSwarms(creatures) {
    const buckets = new Map();
    const others = [];
    for (const c of creatures) {
      if (SMALL_SWARM_SPECIES.has(c.species) && c.mapping?.room) {
        const key = clusterKey(c, c.mapping.room);
        let group = buckets.get(key);
        if (!group) {
          group = [];
          buckets.set(key, group);
        }
        group.push(c);
      } else {
        others.push(c);
      }
    }
    for (const [key, group] of buckets.entries()) {
      if (group.length < 2) {
        others.push(...group);
      } else {
        const avgLat = group.reduce((sum, item) => sum + item.mapping.point[0], 0) / group.length;
        const avgLng = group.reduce((sum, item) => sum + item.mapping.point[1], 0) / group.length;
        const distance = ({mapping}) => Math.hypot(mapping.point[0] - avgLat, mapping.point[1] - avgLng);
        const lead = group.reduce((nearest, candidate) => distance(candidate) < distance(nearest) ? candidate : nearest);
        others.push({
          ...lead,
          id: "swarm:" + key,
          _swarmCount: group.length,
          vx: null,
          vy: null,
        });
      }
    }
    return others;
  }

  _renderMarkers(creatures, options, moving, stale, now) {
    const items = this._collapseSwarms(creatures);
    const visible = new Set();
    for (const creature of items) {
      const mapping = creature.mapping;
      const point = this.chart.point(mapping.room, mapping.point);
      const symbolName = resolveCreatureSymbol(this.symbols, creature.species, creature.variant);
      const speed = (creature.vx != null && creature.vy != null) ? Math.hypot(creature.vx, creature.vy) : 0;
      const showArrow = options.showVelocity && mapping.precision === "precise"
        && !creature.in_shortcut && creature.alive !== false && speed >= 15;
      const angle = showArrow ? Math.round(Math.atan2(-creature.vy, creature.vx) * 180 / Math.PI) : null;
      const isSelected = this.selectedId === creature.id;
      const styleKey = [
        symbolName || creature.species.slice(0, 2),
        creature.realized ? "r" : "a",
        creature.alive === false ? "d" : "l",
        creature.in_shortcut ? "s" : "",
        mapping.precision,
        stale || creature.stale ? "st" : "",
        creature.threat || "u",
        options.showNames ? creature.species : "",
        angle ?? "",
        creature._swarmCount || "",
        isSelected ? "sel" : "",
      ].join("|");

      let entry = this.markers.get(creature.id);
      const canInterpolate = moving && !stale && !creature.stale && !mediaMotion.matches
        && entry && entry.room === mapping.room
        && entry.precision === "precise" && mapping.precision === "precise"
        && !entry.inShortcut && !creature.in_shortcut && !creature._swarmCount;

      if (!entry) {
        const marker = L.marker(point, {
          pane: "live-creatures",
          zIndexOffset: creature.realized ? 100 : 40,
          icon: this._creatureIcon(creature, symbolName, angle, options.showNames, stale || creature.stale, isSelected),
          title: `${localizedSpecies(creature.species)} (${creature.id})`,
        });
        marker.on("click", () => {
          this.selectedId = creature.id;
        });
        marker.bindPopup(() => this._creaturePopup(this.markers.get(creature.id)?.data || creature), {maxWidth: 310});
        marker.addTo(this.markerLayer);
        entry = {
          marker,
          data: creature,
          styleKey,
          target: point,
          from: null,
          since: now,
          duration: 100,
          sampledAt: now,
          room: mapping.room,
          precision: mapping.precision,
          inShortcut: Boolean(creature.in_shortcut),
        };
        this.markers.set(creature.id, entry);
      } else {
        entry.data = creature;
        if (entry.styleKey !== styleKey) {
          entry.marker.setIcon(this._creatureIcon(creature, symbolName, angle, options.showNames, stale || creature.stale, isSelected));
          entry.styleKey = styleKey;
        }
        const unchanged = entry.target && entry.target[0] === point[0] && entry.target[1] === point[1];
        if (!unchanged) {
          entry.duration = entry.sampledAt === undefined ? 100 : Math.min(450, Math.max(40, now - entry.sampledAt));
          entry.sampledAt = now;
        }
        if (canInterpolate && !unchanged) {
          const dist = Math.hypot(entry.target[0] - point[0], entry.target[1] - point[1]);
          if (dist <= 18) {
            const currentPos = entry.marker.getLatLng();
            entry.from = [currentPos.lat, currentPos.lng];
            entry.since = now;
          } else {
            entry.marker.setLatLng(point);
            entry.from = null;
          }
        } else if (!unchanged || !canInterpolate) {
          entry.marker.setLatLng(point);
          entry.from = null;
        }
        entry.target = point;
        entry.room = mapping.room;
        entry.precision = mapping.precision;
        entry.inShortcut = Boolean(creature.in_shortcut);
      }
      const el = entry.marker.getElement();
      if (el) {
        el.dataset.creatureId = creature.id;
        el.dataset.species = creature.species;
        el.dataset.room = mapping.room;
        el.dataset.realized = String(Boolean(creature.realized));
        el.dataset.precision = mapping.precision;
      }
      visible.add(creature.id);
    }

    this.markers.forEach((entry, id) => {
      if (!visible.has(id)) {
        entry.marker.remove();
        this.markers.delete(id);
      }
    });

    if (!moving) this.stop();
    else if (!this.frame && [...this.markers.values()].some((entry) => entry.from)) this._animate();
  }

  _animate() {
    this.frame = requestAnimationFrame((now) => {
      this.frame = 0;
      let more = false;
      for (const entry of this.markers.values()) {
        if (!entry.from) continue;
        const fraction = Math.min(1, (now - entry.since) / entry.duration);
        entry.marker.setLatLng([
          entry.from[0] + (entry.target[0] - entry.from[0]) * fraction,
          entry.from[1] + (entry.target[1] - entry.from[1]) * fraction,
        ]);
        if (fraction >= 1) entry.from = null;
        else more = true;
      }
      if (more) this._animate();
    });
  }

  _creatureIcon(creature, symbolName, angle, showName, stale, selected) {
    const classes = [
      "live-creature-face",
      creature.realized ? "is-realized" : "is-abstract",
      creature.alive === false ? "is-dead" : "is-alive",
      creature.in_shortcut ? "is-shortcut" : "",
      stale ? "is-stale" : "",
      creature.threat ? `threat-${creature.threat}` : "",
      selected ? "is-selected" : "",
    ].filter(Boolean).join(" ");

    const media = symbolName
      ? `<img src="/map-symbols/${encodeURIComponent(symbolName)}.png?v=trim1" alt="" draggable="false">`
      : `<span class="live-creature-fallback">${escapeHtml(creature.species.slice(0, 2))}</span>`;
    const deadBadge = creature.alive === false ? `<i class="live-dead-mark" aria-hidden="true">×</i>` : "";
    const countBadge = creature._swarmCount ? `<small class="live-swarm-count">×${creature._swarmCount}</small>` : "";
    const arrow = angle !== null
      ? `<span class="live-vel-arrow" style="transform: rotate(${angle}deg)"><svg viewBox="0 0 12 12" width="12" height="12"><path d="M2 6h7M6 3l3 3-3 3" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg></span>`
      : "";
    const name = showName
      ? `<span class="live-creature-name">${escapeHtml(CREATURE_NAMES[creature.species] || creature.species)}</span>`
      : "";

    return L.divIcon({
      className: "live-creature-marker",
      html: `<div class="${classes}">${media}${deadBadge}${countBadge}${arrow}${name}</div>`,
      iconSize: [24, 24],
      iconAnchor: [12, 12],
    });
  }

  _creaturePopup(creature) {
    const section = document.createElement("section");
    section.className = "detail-popup live-creature-popup";
    const m = creature.mapping || {};
    const title = document.createElement("strong");
    const variant = creature.variant ? `（${VARIANT_LABELS[creature.variant] || creature.variant}）` : "";
    title.textContent = `${localizedSpecies(creature.species)}${variant}`;
    section.append(title);

    const rows = creature._swarmCount
      ? [
          `聚集数量：${creature._swarmCount}`,
          `所在房间：${m.room || creature.room || "未知"}`,
          `生存状态：${creature.alive === false ? "已死亡" : "存活"} · ${creature.realized ? "已实体化" : "抽象模拟"}`,
        ]
      : [
          `实体 ID：${creature.id}`,
          `所在房间：${m.room || creature.room || "未知"}`,
          `位置精度：${PRECISION_LABELS[m.precision] || "未知"}`,
          `生存状态：${creature.alive === false ? "已死亡" : creature.alive === true ? "存活" : "未知"} · ${creature.realized ? "已实体化" : "抽象模拟"}`,
        ];
    if (creature.in_shortcut) rows.push("当前状态：正在通过快捷管道");
    if (creature.in_den) rows.push("当前状态：位于生物巢穴中");
    if (creature.threat && creature.threat !== "unknown") {
      rows.push(`风险参考：${THREAT_LABELS[creature.threat] || "未知"}（非必然敌意）`);
    }
    if (creature.vx != null && creature.vy != null && m.precision === "precise") {
      const speedUnits = Math.hypot(creature.vx, creature.vy);
      const speedTiles = speedUnits / 20;
      rows.push(`速度：${speedTiles.toFixed(1)} 格/秒 (${creature.vx.toFixed(0)}, ${creature.vy.toFixed(0)} 单位/秒)`);
    } else {
      rows.push("速度：未知");
    }
    const ageText = creature.age_seconds == null ? "未知"
      : creature.age_seconds < 0.8 ? "刚刚更新" : `${creature.age_seconds.toFixed(1)} 秒前`;
    rows.push(`最近更新：${ageText}`);

    for (const line of rows) {
      const p = document.createElement("p");
      p.textContent = line;
      section.append(p);
    }
    return section;
  }

  _updateTrails(creatures, data, moving, now) {
    const activeIds = new Set();
    const regionKey = `${data.map_id}/${data.id}`;
    const maxPoints = 32;
    const maxAgeMs = 20000;
    const maxTracked = 60;

    for (const creature of creatures) {
      const m = creature.mapping;
      if (SMALL_SWARM_SPECIES.has(creature.species)) continue;
      if (m?.precision !== "precise" || creature.in_shortcut || !m.point || !this.chart.painted?.has(m.room)) continue;
      if (this.trails.size >= maxTracked && !this.trails.has(creature.id) && this.selectedId !== creature.id) continue;
      activeIds.add(creature.id);
      let items = this.trails.get(creature.id);
      if (!items) {
        items = [];
        this.trails.set(creature.id, items);
      }
      if (moving) {
        const last = items.at(-1);
        const point = m.point;
        if (!last || last.region !== regionKey || last.room !== m.room
            || Math.hypot(last.point[0] - point[0], last.point[1] - point[1]) >= 0.35) {
          items.push({region: regionKey, room: m.room, point, at: now});
          if (items.length > maxPoints) items.shift();
        }
      }
      while (items.length && now - items[0].at > maxAgeMs) items.shift();
    }

    for (const [id, items] of this.trails.entries()) {
      if (!activeIds.has(id)) {
        const line = this.trailLines.get(id);
        if (line) {
          line.remove();
          this.trailLines.delete(id);
        }
        this.trails.delete(id);
        continue;
      }
      const segments = [];
      let prevRoom = null;
      for (const item of items) {
        if (item.region !== regionKey || !this.chart.painted?.has(item.room)) {
          prevRoom = null;
          continue;
        }
        if (item.room !== prevRoom) segments.push([]);
        segments.at(-1).push(this.chart.point(item.room, item.point));
        prevRoom = item.room;
      }
      const valid = segments.filter(seg => seg.length > 1);
      if (!valid.length) {
        const line = this.trailLines.get(id);
        if (line) line.remove();
        continue;
      }
      let line = this.trailLines.get(id);
      if (!line) {
        line = L.polyline([], {
          pane: "live-creatures",
          renderer: this.trailRenderer,
          weight: 1.5,
          opacity: 0.55,
          dashArray: "2 3",
          color: "#efd093",
          interactive: false,
          className: "live-creature-trail",
        });
        this.trailLines.set(id, line);
      }
      line.setLatLngs(valid).addTo(this.trailLayer);
    }
  }
}
