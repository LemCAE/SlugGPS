import {Chart} from "./chart.js";
import {LiveCreatureLayer, renderRoomCreatureStats} from "./creatures.js";
import {DetailLayer} from "./details.js";
import {darkWalls} from "./terrain.js";

const $ = (id) => document.getElementById(id);
const setText = (id, value) => {
  const element = $(id);
  value = String(value);
  if (element.textContent !== value) element.textContent = value;
};
const preference = (key, initial) => {
  try { return JSON.parse(localStorage.getItem("sluggps." + key)) ?? initial; }
  catch { return initial; }
};
const save = (key, value) => {
  try { localStorage.setItem("sluggps." + key, JSON.stringify(value)); }
  catch { /* The current view still works when browser storage is disabled. */ }
};
const statusNames = {loading: "载入中", playing: "游戏中", paused: "已暂停", hibernating: "雨眠存档", menu: "主菜单", ended: "已结束"};
const activeStatus = (status) => status === "playing" || status === "paused";
const gameModes = {story: "剧情", meadow: "Rain Meadow", arena: "竞技场", other: "其他模式"};
const precisionNames = {position: "精确定位", shortcut: "管道格定位", held: "最后确认位置", room: "房间级定位", unavailable: "地图不支持"};
const hasRoomPoint = (mapping) => mapping?.precision === "position" || mapping?.precision === "shortcut";
const expansions = {base: "原版", downpour: "倾盆大雨 · Downpour", watcher: "观望者 · The Watcher"};
const regionRoles = {story: "剧情区域", optional: "可选区域", other: "其他可浏览区域"};
const chart = new Chart(setDestination, () => setFollow(false), focusSelected);
let token = "";
try { token = sessionStorage.getItem("sluggps.token") || ""; } catch { /* storage optional */ }
let follow = preference("follow", true);
chart.setFollowMode(follow);
let mapList = [], regions = [];
let selection = {map: null, region: null};
let mapRequest = null, terrainRequest = null;
let lastState = null;
let primary = null;
let lastStoryPosition = null;
let shortcutAnchors = new Map();
let websocket = null, reconnectTimer = null, retryDelay = 400, transport = "connecting";
let receivedAt = null, destination = null, route = null, lastRouteKey = "", routeVersion = 0, routeOrigin = null;
const destinationKey = "sluggps.destination";
try {
  const saved = JSON.parse(sessionStorage.getItem(destinationKey));
  if (saved && [saved.id, saved.map, saved.region].every(value => typeof value === "string" && value)) destination = saved;
} catch { /* Navigation works without browser storage. */ }
let visited = new Map(), track = [], trackedSession = null, lastTrackSeq = null, drawn = "";
let searchVersion = 0;
let followedRoom = null;
let symbols = {};
const savedViews = preference("mapViews", {});
let saveViewTimer = null;
const mapLayout = () => $("layer").value === "flat" ? "flat" : "layered";
const viewKey = (mapId, code, layout) => `${mapId}/${code}${layout === "flat" ? "/flat-v3" : ""}`;

const checkboxes = {poi: true, trail: true, spoilers: false, "show-geometry": true, "show-connections": true,
  "show-room-traces": false, "show-creature-traces": false, "show-blocked-traces": false,
  "show-exits": true, "show-pipes": true, "show-dens": true, "show-creatures": true, "show-tags": true,
  "live-creatures": false, "live-only-current-room": false, "live-show-realized": true,
  "live-show-abstract": true, "live-show-dead": true, "live-show-names": false,
  "live-show-velocity": true, "live-show-trails": false,
  "show-sealed": preference("show-exits", true), "show-gate-crossings": preference("show-exits", true),
  "show-rifts": preference("show-exits", true), "show-dead": preference("show-pipes", true),
  "show-transports": preference("show-pipes", true), "show-npc": preference("show-pipes", true),
  "show-echoes": true, "show-food": true, "show-pearl": false, "show-unlock": false, "show-items": false, "show-other": false,
  "show-hide-reveals": false};
for (const [id, initial] of Object.entries(checkboxes)) {
  $(id).checked = preference(id, initial);
  $(id).addEventListener("change", () => {
    save(id, $(id).checked);
    draw(true);
    updateRoomCreatureStats();
    if (id === "spoilers") search();
  });
}
$("layer").value = preference("layer", "all");
if (!$("layer").value) $("layer").value = "all";
$("follow").setAttribute("aria-pressed", String(follow));
document.documentElement.dataset.theme = preference("theme", "dark");
for (const [id, initial] of Object.entries({"detail-level": "auto", "room-follow": "fit", "creature-group": "all", "static-mode": "custom", "static-group": "linked"})) {
  $(id).value = preference(id, initial);
  if (!$(id).value) $(id).value = initial;
  $(id).addEventListener("change", () => {
    save(id, $(id).value);
    if (id === "static-mode") updateStaticControls();
    if (id === "room-follow" && follow) {
      if ($(id).value === "pan") chart.followFitRoom = null;
      followedRoom = null;
      syncMap();
    }
    detailLayer.schedule();
    updateLiveCreatures();
    updateRoomCreatureStats();
  });
}
for (const [id, initial, onChange] of [["refresh-rate", "10", connect], ["wall-palette", "dark-walls", loadTerrain]]) {
  $(id).value = preference(id, initial);
  if (!$(id).value) $(id).value = initial;
  $(id).addEventListener("change", () => {
    save(id, $(id).value);
    onChange();
  });
}

// Inspect recent loads from a connected tablet with window.slugGPSLoads.
const loads = window.slugGPSLoads = [];
function recordLoad(path, started, stages) {
  loads.push({path: String(path), total: Math.round(performance.now() - started), ...stages});
  if (loads.length > 80) loads.shift();
}

async function fetchLocal(path, signal) {
  const headers = token ? {Authorization: "Bearer " + token} : {};
  const response = await fetch(path, {headers, signal});
  if (!response.ok) {
    const reason = (await response.json().catch(() => null))?.detail;
    const error = new Error(reason || response.statusText);
    error.status = response.status;
    if (response.status === 401) {
      transport = "locked";
      $("access").hidden = false;
      if (!$("token-dialog").open) $("token-dialog").showModal();
      updateStatus();
    }
    throw error;
  }
  return response;
}

$("world-open").addEventListener("click", async () => {
  const map = mapList.find(item => item.id === $("campaign").value);
  if (!map) return;
  if ($("spoilers").checked && !confirm("世界全览会展示未探索的区域和房间，继续查看吗？")) return;
  const {openWorld} = await import("./world.js");
  openWorld(map, fetchLocal, $("wall-palette"));
});

function updateStaticControls() {
  const custom = $("static-mode").value === "custom";
  $("static-custom").hidden = !custom;
  $("static-group").parentElement.hidden = !custom;
}
updateStaticControls();

async function getJson(path, signal) {
  const start = performance.now();
  const response = await fetchLocal(path, signal);
  const headers = performance.now();
  const data = await response.json();
  if (path.startsWith("/api/maps")) recordLoad(path, start, {
    wait: Math.round(headers - start), server: response.headers.get("Server-Timing")
  });
  return data;
}
const detailLayer = new DetailLayer(chart, getJson, jumpTo, targetAllowed);
const liveCreatureLayer = new LiveCreatureLayer(chart);

function liveCreatureOptions(visibleRooms = null) {
  return {
    enabled: $("live-creatures").checked,
    onlyCurrentRoom: $("live-only-current-room").checked,
    showRealized: $("live-show-realized").checked,
    showAbstract: $("live-show-abstract").checked,
    showDead: $("live-show-dead").checked,
    showNames: $("live-show-names").checked,
    showVelocity: $("live-show-velocity").checked,
    showTrails: $("live-show-trails").checked,
    group: $("creature-group").value,
    detailLevel: detailLayer.level(),
    currentRoom: primary?.mapping?.room || primary?.room || chart.focusedRoom || null,
    live: transport === "connected" && lastState?.connection === "live",
    visibleRooms,
  };
}

function updateLiveCreatures() {
  if (!chart.data || chart.data.map_id !== selection.map || chart.data.id !== selection.region) return;
  const visibleRooms = $("spoilers").checked ? roomLog() : null;
  liveCreatureLayer.update(lastState, liveCreatureOptions(visibleRooms));
  $("legend-live-creatures").hidden = !$("live-creatures").checked || !lastState?.creatures_state?.available;
  const note = lastState?.telemetry && lastState.connection !== "disconnected" && !lastState.creatures_state?.available
    ? "当前数据源未发送实时生物数据（可能为旧版 Mod）。"
    : lastState?.creatures_state?.truncated
      ? "已达单帧采集上限，部分远端生物已截断。"
      : "默认关闭；与静态巢穴生成独立显示。";
  setText("live-creatures-note", note);
}

function updateRoomCreatureStats() {
  const targetRoom = primary?.mapping?.room || primary?.room || chart.focusedRoom || null;
  renderRoomCreatureStats($("room-creatures-panel"), $("room-creatures-summary"),
    $("room-creatures-list"), lastState, targetRoom, liveCreatureOptions());
}

$("room-creatures-toggle").addEventListener("click", () => {
  const expanded = $("room-creatures-toggle").getAttribute("aria-expanded") === "true";
  $("room-creatures-toggle").setAttribute("aria-expanded", String(!expanded));
  $("room-creatures-body").hidden = expanded;
});

chart.map.on("moveend zoomend resize", () => {
  detailLayer.schedule();
  updateLiveCreatures();
  if (!chart.data || chart.data.id !== selection.region || chart.data.map_id !== selection.map) return;
  const center = chart.map.getCenter();
  const prefix = viewKey(chart.data.map_id, chart.data.id, chart.layout);
  delete savedViews[prefix];
  savedViews[prefix] = {center: [center.lat, center.lng], zoom: chart.map.getZoom(), focus: chart.focusedRoom,
    flatImage: chart.projected ? chart.region.flat.image : null};
  const keys = Object.keys(savedViews);
  if (keys.length > 32) delete savedViews[keys[0]];
  clearTimeout(saveViewTimer);
  saveViewTimer = setTimeout(() => {
    save("mapViews", savedViews);
    saveViewTimer = null;
  }, 180);
});
window.addEventListener("pagehide", () => { if (saveViewTimer !== null) save("mapViews", savedViews); });

function options(select, list, label, group) {
  const groups = new Map();
  select.replaceChildren();
  for (const item of list) {
    const heading = group?.(item);
    if (heading && !groups.has(heading)) {
      const parent = document.createElement("optgroup");
      parent.label = heading;
      groups.set(heading, parent);
      select.append(parent);
    }
    (groups.get(heading) ?? select).append(new Option(label(item), item.id));
  }
  select.disabled = !list.length;
}

const regionLists = new Map();
async function mapRead(signal, read) {
  for (let attempt = 0; ; attempt++) {
    const controller = new AbortController();
    const cancel = () => controller.abort();
    if (signal.aborted) cancel();
    signal.addEventListener("abort", cancel);
    const timer = setTimeout(cancel, 12000);
    try {
      return await read(controller.signal);
    } catch (error) {
      if (signal.aborted || attempt || (error.status && error.status < 500)) throw error;
    } finally {
      clearTimeout(timer);
      signal.removeEventListener("abort", cancel);
    }
  }
}

function showMessage(message, retry) {
  setText("map-message", message);
  $("map-message").hidden = !message;
  if (retry) {
    const button = document.createElement("button");
    button.textContent = "重新加载";
    button.style.pointerEvents = "auto";
    button.onclick = retry;
    $("map-message").append(button);
  }
}

function setFollow(value, center = false) {
  follow = value;
  chart.setFollowMode(follow);
  save("follow", follow);
  $("follow").setAttribute("aria-pressed", String(follow));
  if (!value) followedRoom = null;
  if (value) syncMap(center);
}

function roomLog() {
  const key = selection.map + "/" + selection.region;
  return visited.get(key) || new Set();
}

function targetAllowed(target) {
  return !$("spoilers").checked || visited.get(`${selection.map}/${target.region}`)?.has(target.room);
}

function focusSelected(room) {
  setFollow(false);
  chart.fitRoom(room);
  draw(true);
  detailLayer.schedule();
}

function jumpTo(target) {
  if (!targetAllowed(target)) return;
  setFollow(false);
  loadRegion(selection.map, target.region, false, target);
}

async function loadRegion(mapId, code, preserveZoom = false, focusRoom = null) {
  if (typeof focusRoom === "string") focusRoom = {room: focusRoom};
  const layout = mapLayout();
  if (mapRequest?.layout === layout && selection.map === mapId && selection.region === code) {
    if (focusRoom) mapRequest.focus = focusRoom;
    return;
  }
  if (selection.map === mapId && selection.region === code && chart.data?.id === code && chart.data.map_id === mapId && chart.layout === layout) {
    if (focusRoom) {
      chart.fitRoom(focusRoom.room, focusRoom.point);
      draw(true);
    }
    return;
  }
  const keepZoom = preserveZoom && Boolean(chart.data);
  mapRequest?.controller.abort();
  terrainRequest?.abort();
  chart.setFollowTarget(null);
  detailLayer.clear();
  liveCreatureLayer.clear();
  const request = {controller: new AbortController(), focus: focusRoom, layout};
  mapRequest = request;
  const signal = request.controller.signal;
  selection = {map: mapId, region: code};
  drawn = "";
  // Alternate character IDs may still arrive through telemetry or saved sessions.
  for (const option of $("campaign").querySelectorAll("option[data-alternate]")) {
    option.hidden = option.value !== mapId;
  }
  $("campaign").value = mapId ?? "";
  const portrait = symbols.symbols?.[mapList.find(item => item.id === mapId)?.icon];
  if (portrait) $("campaign-icon").src = `/map-symbols/${portrait}.png?v=trim1`;
  $("campaign-icon").hidden = !portrait;
  setText("region-code", code || "—");
  setText("region-name", "地图");
  setText("region-en", "");
  $("map-source").hidden = true;
  showMessage(mapId && code ? "正在读取区域地图…" : "此剧情暂时没有可用的地图");
  try {
    if (!mapId) {
      chart.clear();
      options($("region"), [], () => "");
      return;
    }
    const list = regionLists.get(mapId) ?? await mapRead(signal,
      s => getJson("/api/maps/" + mapId + "/regions", s));
    if (signal.aborted) return;
    regionLists.set(mapId, list);
    regions = list;
    options($("region"), regions, (item) => `${item.id}  ${item.name}`, (item) => regionRoles[item.role]);
    if (!code) code = regions.find((item) => item.role === "story")?.id ?? regions[0]?.id;
    selection.region = code;
    $("region").value = code ?? "";
    const name = regions.find((item) => item.id === code);
    setText("region-code", code || "—");
    setText("region-name", name?.name || "地图");
    setText("region-en", name?.english === name?.name ? "" : name?.english || "");
    if (!code || !name) {
      chart.clear();
      showMessage(mapId === "watcher" && !regions.length ? "观望者地图尚未载入。请安装 DLC 或按 README 导入社区预览。"
        : `区域 ${code ?? "—"} 暂无地图资源`);
      return;
    }
    const data = await mapRead(signal, s => getJson("/api/maps/" + mapId + "/regions/" + code, s));
    if (signal.aborted) return;
    $("map-source").hidden = data.source !== "community_preview";
    const remembered = !keepZoom && !request.focus ? savedViews[viewKey(data.map_id, data.id, layout)] : null;
    const restore = (layout !== "flat" || remembered?.flatImage === data.flat?.image) &&
      remembered?.center?.length === 2 && remembered.center.every(Number.isFinite) &&
      Number.isFinite(remembered.zoom) ? remembered : null;
    const hadFocus = Boolean(chart.focusedRoom);
    chart.setRegion(data, layout, keepZoom, restore);
    if (request.focus) chart.fitRoom(request.focus.room, request.focus.point);
    else if (follow && playerOnChart()) {
      if (keepZoom || restore) {
        if (hadFocus) chart.focusedRoom = primary.mapping.room;
        chart.focus(primary.mapping.room, primary.mapping.point);
      }
      followRoom();
    }
    const renderStart = performance.now();
    draw(true);
    requestAnimationFrame(() => requestAnimationFrame(() =>
      recordLoad(code + "/overlay-frame", renderStart, {})));
    await loadTerrain();
    if (signal.aborted) return;
    if (request.focus && chart.focusedRoom !== request.focus.room) chart.fitRoom(request.focus.room, request.focus.point);
  } catch (error) {
    if (!signal.aborted) {
      showMessage(error.status === 401 ? "需要访问令牌" : "无法读取地图，请检查服务连接。",
        () => loadRegion(mapId, code, preserveZoom, request.focus));
    }
  } finally {
    if (mapRequest === request) mapRequest = null;
  }
}

async function loadTerrain() {
  const data = chart.data;
  if (!data || data.map_id !== selection.map || data.id !== selection.region) return;
  const palette = $("wall-palette").value;
  if (!data.layers.length) {
    showMessage("");
    return;
  }
  terrainRequest?.abort();
  const controller = new AbortController();
  terrainRequest = controller;
  const signal = controller.signal;
  showMessage("正在载入地图图层…");
  const results = await Promise.allSettled(data.layers.map(async (layer) => {
    const path = new URL(layer.image, location.origin);
    path.searchParams.set("palette", palette);
    path.searchParams.set("palette_rev", "1");
    const start = performance.now();
    const {headers, server, blob} = await mapRead(signal, async child => {
      const response = await fetchLocal(path, child);
      const headers = performance.now();
      const server = response.headers.get("Server-Timing");
      if (palette === "dark-walls" && response.headers.get("X-SlugGPS-Wall-Palette") !== palette) {
        await response.body?.cancel();
        return {headers, server, blob: await darkWalls(await (await fetchLocal(layer.image, child)).blob())};
      }
      return {headers, server, blob: await response.blob()};
    });
    const downloaded = performance.now();
    const url = URL.createObjectURL(blob);
    try {
      const decoded = new Image();
      decoded.src = url;
      await decoded.decode();
      recordLoad(path.pathname, start, {wait: Math.round(headers - start),
        server, download: Math.round(downloaded - headers),
        decode: Math.round(performance.now() - downloaded), bytes: blob.size});
      if (signal.aborted || data !== chart.data) return URL.revokeObjectURL(url);
      const old = chart.images.find(entry => entry.layer === layer.id);
      if (old) {
        old.image.remove();
        URL.revokeObjectURL(old.url);
        chart.images.splice(chart.images.indexOf(old), 1);
      }
      const image = chart.addImage(layer.id, url);
      chart.toggleImage({layer: layer.id, image}, $("layer").value, $("spoilers").checked ? roomLog() : null);
    } catch (error) {
      URL.revokeObjectURL(url);
      throw error;
    }
  }));
  if (terrainRequest === controller) terrainRequest = null;
  if (signal.aborted || data !== chart.data) return;
  if (results.some(result => result.status === "rejected")) showMessage("部分地图图层不可用。", loadTerrain);
  else showMessage("");
}

function updatePaletteControl(data) {
  const hint = !data.layers.length ? "此地图只有轮廓。" : $("spoilers").checked ? "探索筛选已隐藏地形底图。" : "";
  $("wall-palette").disabled = Boolean(hint);
  $("wall-palette-note").hidden = !hint;
  setText("wall-palette-note", hint);
}

function playerOnChart() {
  return primary?.mapping?.point && chart.data?.id === (primary.region ?? lastState?.telemetry?.region)?.toUpperCase()
    && chart.data.map_id === lastState?.map_id;
}

function followRoom(recentered = false) {
  const {room, precision} = primary.mapping;
  const roomKey = `${chart.data.map_id}/${chart.data.id}/${room}`;
  if (followedRoom !== roomKey) {
    if (!recentered && $("room-follow").value === "fit") {
      if (primary.in_shortcut || (precision === "held" && lastState.telemetry?.status !== "hibernating")) return;
      chart.fitRoom(room, null, true);
    } else if (chart.focusedRoom) chart.focusedRoom = room;
  }
  followedRoom = roomKey;
}

function syncMap(center = false) {
  const sample = lastState?.telemetry;
  const code = (primary?.region ?? sample?.region)?.toUpperCase();
  if (follow && code && lastState?.connection === "live") {
    if (selection.map !== lastState.map_id || selection.region !== code) {
      loadRegion(lastState.map_id, code, true);
      return;
    }
    if (center && playerOnChart()) {
      chart.focus(primary.mapping.room, primary.mapping.point);
    }
    if (playerOnChart()) followRoom(center);
  }
  draw(center);
}

function draw(force = false) {
  if (!chart.data) return;
  const data = chart.data;
  if (data.map_id !== selection.map || data.id !== selection.region) return;
  const visibleRooms = $("spoilers").checked ? roomLog() : null;
  const details = [$("layer").value, $("poi").checked, visibleRooms?.size ?? "all", $("show-connections").checked,
    $("show-geometry").checked, $("show-rifts").checked].join("/");
  if (force || drawn !== details) {
    updatePaletteControl(data);
    chart.paint($("layer").value, $("poi").checked, visibleRooms, $("show-connections").checked, symbols.room_tags,
      {geometry: $("show-geometry").checked, echoes: $("show-echoes").checked && !$("show-hide-reveals").checked, rifts: $("show-rifts").checked, riftSymbol: symbols.symbols?.WatcherRift});
    drawn = details;
    detailLayer.schedule();
  }
  const packet = lastState?.telemetry;
  const live = transport === "connected" && lastState?.connection === "live";
  const players = data.map_id === lastState?.map_id ? packet.players.filter((entry) =>
    data.id === (entry.region ?? packet.region)?.toUpperCase() && entry.mapping?.point) : [];
  const pin = playerOnChart() ? primary : null;
  chart.followWholeRoom = $("room-follow").value === "fit";
  chart.setPlayers(players, pin, live && packet?.status === "playing", !live, follow && live, packet?.sequence);
  const visibleRoute = route?.map === data.map_id && route.region === data.id && route.rooms[0] === pin?.mapping?.room ? route : null;
  if (force || chart.renderedRoute !== visibleRoute) chart.renderRoute(visibleRoute);
  const segments = [];
  if ($("trail").checked) {
    const regionKey = `${data.map_id}/${data.id}`;
    let previousRoom = null;
    for (const entry of track) {
      if (entry.region !== regionKey || !chart.painted.has(entry.room)) {
        previousRoom = null;
        continue;
      }
      if (entry.room !== previousRoom) segments.push([]);
      segments.at(-1).push(chart.point(entry.room, entry.point));
      previousRoom = entry.room;
    }
  }
  chart.renderTrail(segments.filter(segment => segment.length > 1));
  updateLiveCreatures();
}

function remember(state, player) {
  const packet = state.telemetry;
  if (!activeStatus(packet?.status) || state.connection !== "live") return;
  if (trackedSession !== packet.session_id) {
    trackedSession = packet.session_id;
    lastTrackSeq = null;
    track = [];
    visited = new Map();
    routeOrigin = null;
    lastRouteKey = "";
    routeVersion += 1;
  }
  if (lastTrackSeq === packet.sequence || !state.map_id || !player?.mapping?.room) return;
  lastTrackSeq = packet.sequence;
  const key = state.map_id + "/" + (player.region ?? packet.region).toUpperCase();
  if (!visited.has(key)) visited.set(key, new Set());
  visited.get(key).add(player.mapping.room);
  if (!hasRoomPoint(player.mapping) || packet.status !== "playing") return;
  const {room, point} = player.mapping;
  const last = track.at(-1);
  if (last?.region !== key || last.room !== room || Math.hypot(last.point[0] - point[0], last.point[1] - point[1]) >= 1) {
    track.push({region: key, room, point});
    if (track.length > 160) track.shift();
  }
}

function updateStatus() {
  const packet = lastState?.telemetry;
  const player = primary;
  const connection = transport === "connected" ? lastState?.connection : "disconnected";
  const labels = {live: "实时", stale: "数据过期", disconnected: "遥测未连接"};
  const offline = {locked: "需要令牌", reconnecting: "网页已断线", connecting: "正在连接"};
  $("connection").dataset.state = connection || "offline";
  $("connection").setAttribute("aria-label", offline[transport] || labels[connection] || "等待数据");
  $("connection").lastElementChild.textContent = offline[transport] || labels[connection] || "等待数据";
  $("source").hidden = !packet;
  $("source").dataset.source = packet?.source || "";
  setText("source", packet?.source === "simulator" ? "模拟模式" : "真实游戏");
  setText("room", player?.room || "—");
  setText("hud-room", player?.room || "等待位置");
  setText("top-room", player?.room || "等待位置");
  setText("coords", player?.mapping?.precision === "shortcut" ? `管道格 X ${player.shortcut_tile_x}  Y ${player.shortcut_tile_y}`
    : `X ${player?.x?.toFixed(1) ?? "—"}  Y ${player?.y?.toFixed(1) ?? "—"}`);
  setText("precision", player ? precisionNames[player.mapping?.precision] || "地图不支持" : "等待位置");
  const motion = activeStatus(packet?.status) && player?.alive === false ? "已死亡" :
    activeStatus(packet?.status) && player?.in_shortcut ? "通过管道" : statusNames[packet?.status];
  const mode = gameModes[packet?.game_mode];
  const compactMotion = packet?.status === "hibernating" ? "雨眠" :
    connection === "live" && (packet?.status === "paused" || player?.in_shortcut || player?.alive === false) ? motion : "";
  setText("top-motion", compactMotion);
  $("top-motion").hidden = !compactMotion;
  setText("game-status", motion ? [motion, mode].filter(Boolean).join(" · ") : "—");
  setText("cycle", packet?.cycle ?? "—");
  const seconds = Math.floor(packet?.rain_remaining_seconds ?? 0);
  const clock = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
  const rain = packet?.rain_state === "precycle" ? "周期前降雨" : packet?.rain_state === "rain" ? "降雨中" :
    packet?.rain_remaining_seconds != null ? clock : "—";
  setText("rain", rain);
  setText("top-rain", rain);
  $("weather").hidden = rain === "—";
  setText("hud-rain", rain);
  $("hud-rain").hidden = rain === "—";
  setText("food", player?.food == null ? "—" : `${player.food} / ${player.food_required ?? "—"}` +
    (player.food_max == null ? "" : `（上限 ${player.food_max}）`));
  setText("karma", packet?.karma == null ? "—" : `${packet.karma + 1} / ${packet.karma_cap == null ? "—" : packet.karma_cap + 1}`);
  setText("shelter", packet?.shelter ?? "—");
  updateRoomCreatureStats();
  describeFrame();
}

function describeFrame() {
  const packet = lastState?.telemetry;
  if (!packet || receivedAt == null) {
    setText("frame", "等待遥测数据");
    return;
  }
  const age = Math.max(0, Math.floor((Date.now() - receivedAt) / 1000));
  const prefix = packet.game_version || "";
  setText("frame", [prefix, age === 0 ? "刚刚更新" : `${age} 秒前更新`].filter(Boolean).join(" · "));
}
setInterval(describeFrame, 750);

function preserveShortcutTracking(state) {
  const packet = state.telemetry;
  const nextAnchors = new Map();
  const previous = lastState?.telemetry;
  const sameSession = packet?.source === previous?.source && packet?.session_id === previous?.session_id
    && state.map_id === lastState?.map_id;
  if (activeStatus(packet?.status)) packet.players = packet.players.map(player => {
    const saved = sameSession ? shortcutAnchors.get(player.id) : null;
    if (hasRoomPoint(player.mapping)) {
      nextAnchors.set(player.id, {mapping: player.mapping, region: player.region ?? packet.region});
      return player;
    }
    if (!saved || player.alive === false || (player.in_shortcut !== true && player.realized === true)) return player;
    nextAnchors.set(player.id, saved);
    return {...player, room: saved.mapping.room, region: saved.region, mapping: {...saved.mapping, precision: "held"}};
  });
  shortcutAnchors = nextAnchors;
}

function preserveStoryPosition(state) {
  const packet = state.telemetry;
  const saved = lastStoryPosition;
  if (!packet || state.connection !== "live" || (saved && (saved.source !== packet.source ||
      (state.map_id && saved.map !== state.map_id) || (packet.region && saved.region !== packet.region) ||
      (packet.game_mode && packet.game_mode !== "story")))) lastStoryPosition = null;
  if (!packet || state.connection !== "live") return;

  const hibernating = packet.status === "hibernating";
  if (activeStatus(packet.status) || hibernating) {
    const player = packet.players.find(entry => entry.is_local === true &&
      (hasRoomPoint(entry.mapping) || (hibernating && entry.mapping?.precision === "held")));
    const region = player?.region ?? packet.region;
    if (packet.game_mode === "story" && state.map_id && region && player) {
      lastStoryPosition = {source: packet.source, session: packet.session_id, map: state.map_id, region,
        id: player.id, mapping: player.mapping};
    } else if (packet.game_mode !== "story" || !state.map_id || saved?.session !== packet.session_id) {
      lastStoryPosition = null;
    }
    return;
  }

  if (!lastStoryPosition || packet.players.length || !["menu", "ended", "loading"].includes(packet.status)) return;
  const {map, region, id, mapping} = lastStoryPosition;
  state.map_id = map;
  packet.players = [{id, region, is_local: true, room: mapping.room, mapping: {...mapping, precision: "held"}}];
}

let revisions, versionTimer, checking = false;
async function checkVersions() {
  if (checking || transport !== "connected") return;
  checking = true;
  try {
    const next = await getJson("/api/versions", AbortSignal.timeout(5000));
    if (revisions && (revisions.script !== next.script || revisions.instance !== next.instance)) {
      save("mapViews", savedViews);
      location.reload();
      return;
    }
    if (revisions && revisions.style !== next.style) {
      await Promise.all([...document.querySelectorAll('link[href^="/web/styles/"]')].map(old =>
        new Promise((resolve, reject) => {
          const replacement = old.cloneNode();
          const path = new URL(old.href);
          path.searchParams.set("rev", next.style);
          replacement.href = path.href;
          replacement.onload = () => { old.remove(); resolve(); };
          replacement.onerror = () => { replacement.remove(); reject(new Error("CSS reload failed")); };
          old.after(replacement);
        })));
    }
    if (revisions && revisions.planner !== next.planner && destination) {
      lastRouteKey = "";
      refreshRoute();
    }
    revisions = next;
  } catch (error) {
    if (transport === "connected") console.warn("版本检测失败", error);
  } finally {
    checking = false;
    clearTimeout(versionTimer);
    if (transport === "connected") versionTimer = setTimeout(checkVersions, revisions?.watch ? 2000 : 30000);
  }
}

function connect() {
  clearTimeout(reconnectTimer);
  if (websocket) {
    websocket.onclose = null;
    websocket.onopen = null;
    websocket.onmessage = null;
    websocket.close();
  }
  const protocol = location.protocol === "https:" ? "wss:" : "ws:";
  const protocols = token ? ["sluggps.v1", "token." + token] : ["sluggps.v1"];
  const socket = new WebSocket(`${protocol}//${location.host}/ws/live?hz=${$("refresh-rate").value}`, protocols);
  websocket = socket;
  socket.onopen = () => {
    retryDelay = 400;
    transport = "connected";
    lastRouteKey = "";
    regionLists.clear();
    checkVersions();
    updateStatus();
  };
  socket.onmessage = ({data}) => {
    const message = JSON.parse(data);
    preserveShortcutTracking(message);
    preserveStoryPosition(message);
    lastState = message;
    const players = message.telemetry?.players || [];
    primary = players.find((entry) => entry.is_local === true && entry.realized)
      ?? players.find((entry) => entry.is_local === true)
      ?? (message.telemetry?.game_mode === "meadow" ? null : players[0]) ?? null;
    receivedAt = message.age_seconds == null ? null : Date.now() - message.age_seconds * 1000;
    remember(message, primary);
    updateStatus();
    syncMap();
    if (destination) refreshRoute();
  };
  socket.onclose = () => {
    if (transport === "locked") return;
    transport = "reconnecting";
    updateStatus();
    if (destination) refreshRoute();
    draw();
    reconnectTimer = setTimeout(connect, retryDelay);
    retryDelay = Math.min(6000, retryDelay * 1.6);
  };
}

let browseTarget = null;
const routeCautions = {unverified: "房内通路未确认", movement: "确认跳跃或攀爬条件", ascent: "上行需确认落脚或攀爬条件",
  worm_grass: "舌草路段", rain_deer: "舌草路段可能需要雨鹿"};

function updateGuide(message = "等待定位") {
  $("quick-shelter").hidden = Boolean(destination);
  $("guide").hidden = !destination;
  if (!destination) return;
  const next = route?.rooms[1] ?? route?.transition?.region;
  const exit = (route?.links[0] ?? route?.transition)?.exit;
  const terminal = route?.steps.at(-1)?.room;
  const label = terminal ?? (destination.id === "@shelter" ? "最近庇护所" : destination.id);
  const hibernating = lastState?.telemetry?.status === "hibernating";
  const conditions = route?.cautions?.find(entry =>
    entry.room === route.rooms[0] && entry.region === route.region)?.conditions ?? [];
  const caution = ["rain_deer", "worm_grass", "ascent", "movement", "unverified"]
    .find(condition => conditions.includes(condition));
  const shortCaution = {rain_deer: "可能需要雨鹿", worm_grass: "舌草路段", ascent: "上行待确认",
    movement: "动作待确认", unverified: "房内通路未确认"};
  setText("guide-kind", next ? "下一根管" : "目的地");
  setText("guide-next", next ? `→ ${next}` : label);
  setText("guide-confidence", route ? "地图估计" : message);
  const meta = route && next
    ? [`终点 ${label}`, `${route.total_steps} 次换房`, hibernating ? "雨眠 · 按最后位置" :
        route.transition && !route.rooms[1] ? "业力门 · 需确认通行" :
        shortCaution[caution] ?? "通行待确认",
        !exit ? "缺少管口坐标" : null].filter(Boolean).join(" · ")
    : route ? "已在目标房间" : "目的地已保留";
  setText("guide-meta", meta);
  $("guide-exit").disabled = !next || !exit;
}

function renderRouteSteps() {
  const list = $("route-steps");
  const details = $("route-steps-panel");
  list.replaceChildren();
  details.hidden = !route;
  if (!route) {
    details.open = false;
    return;
  }
  for (const {region, room} of route.steps) {
    const row = document.createElement("li");
    const preview = document.createElement("button");
    preview.type = "button";
    preview.textContent = `${region} / ${room}`;
    preview.title = "在地图上查看房间，暂停跟随";
    preview.addEventListener("click", () => {
      setFollow(false);
      $("hud-navigate").open = false;
      closeSidebar(false);
      loadRegion(route.map, region, true, room);
      $("map").focus();
    });
    const conditions = route.cautions?.find(entry => entry.region === region && entry.room === room)?.conditions ?? [];
    if (conditions.length) {
      const note = document.createElement("span");
      note.textContent = conditions.map(condition => routeCautions[condition]).filter(Boolean).join(" · ");
      preview.append(note);
    }
    row.append(preview);
    list.append(row);
  }
}

function routeMessage(text, guideMessage) {
  const note = $("route-note");
  if (Array.isArray(text)) {
    note.replaceChildren(...text.map(line => {
      const span = document.createElement("span");
      span.textContent = line;
      return span;
    }));
  } else {
    setText("route-note", text);
  }
  updateGuide(guideMessage);
  renderRouteSteps();
}

function renderDestination() {
  $("clear-route").hidden = !destination;
  $("hud-destination").hidden = !destination;
  if (destination) setText("hud-destination", destination.id === "@shelter" ? "庇护所" : destination.id);
  updateGuide();
}

function saveDestination() {
  try {
    if (destination) sessionStorage.setItem(destinationKey, JSON.stringify(destination));
    else sessionStorage.removeItem(destinationKey);
  } catch { /* Navigation still works for the current page. */ }
  renderDestination();
}

async function setDestination(id, targetMap = chart.data?.map_id, targetRegion = chart.data?.id) {
  if (!targetMap || !targetRegion) return;
  destination = {id, map: targetMap, region: targetRegion};
  route = null;
  lastRouteKey = "";
  routeVersion += 1;
  saveDestination();
  chart.renderRoute(null);
  routeMessage("正在更新路线。", "计算中");
  await refreshRoute();
}

function clearRoute() {
  destination = null;
  route = null;
  lastRouteKey = "";
  routeVersion += 1;
  saveDestination();
  chart.renderRoute(null);
  routeMessage("在地图上点选房间，或先查房再设为目的地。");
}

async function refreshRoute() {
  const packet = lastState?.telemetry;
  const hibernating = packet?.status === "hibernating";
  const start = primary?.room?.toUpperCase();
  const region = (primary?.region || packet?.region)?.toUpperCase();
  const mapId = lastState?.map_id;
  if (!destination || !start || !mapId || !region || lastState.connection !== "live" || transport !== "connected" ||
      (!hibernating && !activeStatus(packet?.status))) {
    if (lastRouteKey || route) {
      routeVersion += 1;
      route = null;
      chart.renderRoute(null);
    }
    lastRouteKey = "";
    routeMessage("等待实时定位后计算路线。", lastState?.connection === "stale" ? "位置已过期" : "等待定位");
    return;
  }
  if (primary.mapping?.precision === "unavailable") {
    if (lastRouteKey) {
      routeVersion += 1;
      lastRouteKey = "";
      route = null;
      chart.renderRoute(null);
    }
    routeMessage("当前位置缺少地图数据。", "缺少地图");
    return;
  }
  if (destination.map !== mapId || (destination.id === "@shelter" && destination.region !== region)) {
    if (destination.id === "@shelter") {
      destination = {id: "@shelter", map: mapId, region};
      saveDestination();
    }
    else {
      route = null;
      lastRouteKey = "";
      routeVersion += 1;
      chart.renderRoute(null);
      routeMessage("目标和玩家处于不同剧情，请重新选择目标。", "剧情不同");
      return;
    }
  }
  const params = new URLSearchParams({map_id: mapId, region, start, target: destination.id, target_region: destination.region});
  const roomKey = `${mapId}/${region}/${start}`;
  if (routeOrigin?.room !== roomKey) routeOrigin = null;
  if ((primary.mapping?.precision === "position" || (hibernating && primary.mapping?.precision === "held")) &&
      Number.isFinite(primary.x) && Number.isFinite(primary.y)) {
    const x = Math.floor(primary.x / 20), y = Math.floor(primary.y / 20);
    if (x >= 0 && y >= 0 && (!routeOrigin || Math.max(Math.abs(routeOrigin.x - x), Math.abs(routeOrigin.y - y)) >= 4))
      routeOrigin = {room: roomKey, x, y};
  }
  if (routeOrigin) {
    params.set("start_tile_x", routeOrigin.x);
    params.set("start_tile_y", routeOrigin.y);
  }
  const key = `${params}|${hibernating}`;
  if (key === lastRouteKey) return;
  lastRouteKey = key;
  const request = ++routeVersion;
  try {
    const result = await getJson("/api/route?" + params);
    if (request !== routeVersion) return;
    if ($("spoilers").checked && result.steps.some(({region: code, room}) => !visited.get(mapId + "/" + code)?.has(room))) {
      route = null;
      routeMessage("这条路线经过本次未探索的房间。可关闭探索筛选查看。", "探索筛选");
    } else {
      route = {...result, map: mapId, region};
      const next = result.rooms[1];
      const exit = result.links[0]?.exit;
      const room = chart.region?.rooms[start];
      const hint = exit && room && Number.isFinite(room.x) && Number.isFinite(room.y)
        ? `，出口位于房间内 (${Math.round((exit[1] - room.x) * 20)}, ${Math.round((exit[0] - room.y) * 20)})` : "";
      const goal = result.steps.at(-1);
      const crossing = result.transition ? `经 ${result.transition.gate} 前往 ${result.transition.region}。` : "";
      const severity = {movement: 1, ascent: 2, worm_grass: 3, rain_deer: 4};
      const priority = entry => Math.max(0, ...entry.conditions.map(condition => severity[condition] ?? 0));
      const cautions = (result.cautions ?? []).filter(entry => priority(entry) > 0).sort((a, b) => priority(b) - priority(a))
        .slice(0, 3).map(({room: name, conditions}) => `${name} · ${conditions.map(c => routeCautions[c]).filter(Boolean).join("、")}`);
      if (result.cautions?.some(entry => entry.conditions.includes("unverified"))) cautions.push("部分房内通路缺少数据");
      const advisory = cautions.length ? cautions.join("；") + "。" : "通行条件请在游戏内确认。";
      const location = hibernating ? "雨眠中，按最后确认的位置规划。" : "";
      routeMessage(next ? [
        location ? "地图估计 · " + location : "地图估计",
        `前往 ${goal.room} · ${result.total_steps} 次换房`,
        `下一站 ${next}${hint}。${crossing}${advisory}`,
      ] : "地图估计 · " + location + (crossing ? crossing + advisory : `已在目标房间 ${start}。`));
    }
    if (chart.data?.id === region && chart.data.map_id === mapId) chart.renderRoute(route);
  } catch (error) {
    if (request !== routeVersion) return;
    route = null;
    chart.renderRoute(null);
    routeMessage(error.message === "community_preview_no_route" ? "观望者社区预览仅支持地图浏览和房间级定位。" :
      error.message === "unknown_room" ? "当前位置或目标房间缺少地图数据。" :
      error.message === "no_route" ? "从当前位置未找到可连通的路线，请检查所在通路。" : "无法获取路线，请检查服务连接。",
      error.message === "no_route" ? "未找到路线" : "路线不可用");
  }
}

async function search() {
  const query = $("search").value.trim();
  const list = $("results");
  const version = ++searchVersion;
  list.hidden = !query;
  list.replaceChildren();
  if (!query || !selection.map) return;
  let results;
  if ($("spoilers").checked) {
    results = [...roomLog()].filter((id) => id.includes(query.toUpperCase())).slice(0, 12)
      .map((id) => ({room: id, region: selection.region}));
  } else {
    try {
      const params = new URLSearchParams({q: query, region: selection.region ?? ""});
      results = await getJson(`/api/maps/${selection.map}/search?${params}`);
    } catch {
      if (version === searchVersion) list.textContent = "搜索暂不可用";
      return;
    }
  }
  if (version !== searchVersion) return;
  for (const result of results) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = result.room ? `${result.room} · ${result.region}` : `${result.region}  ${result.name}`;
    button.addEventListener("click", () => {
      setFollow(false);
      browseTarget = result.room ? {id: result.room, map: selection.map, region: result.region} : null;
      $("plan-room").hidden = !browseTarget;
      if (browseTarget) setText("plan-room", `设为目的地 · ${browseTarget.id}`);
      $("search").value = "";
      list.hidden = true;
      list.replaceChildren();
      loadRegion(selection.map, result.region, true, result.room);
      (browseTarget ? $("plan-room") : $("search")).focus();
    });
    list.append(button);
  }
  if (!list.childElementCount) {
    const empty = document.createElement("p");
    empty.textContent = "没有匹配的房间或区域";
    list.append(empty);
  }
}

async function boot() {
  try {
    mapList = await getJson("/api/maps");
    symbols = await getJson("/api/map-symbols");
    detailLayer.setSymbols(symbols);
    liveCreatureLayer.setSymbols(symbols);
    $("access").hidden = !token;
    options($("campaign"), mapList, (item) => item.name + ({alternate: " · 替代", hidden: " · 隐藏"}[item.mode] || ""),
      (item) => expansions[item.variant]);
    for (const item of mapList.filter(item => item.mode === "alternate")) {
      const option = Array.from($("campaign").options).find(o => o.value === item.id);
      option.dataset.alternate = "";
      option.hidden = true;
    }
    connect();
    if (mapList.length) {
      const saved = preference("campaign", "white").replace(/(^|-)night$/, "$1white");
      const initial = mapList.find(item => item.id === saved) ?? mapList[0];
      const region = preference(`region.${initial.id}`, initial.id === saved ? preference("region", null) : null);
      loadRegion(initial.id, region);
    } else showMessage("未找到本机地图资源。请检查 Rain World 安装路径。");
  } catch (error) {
    showMessage(error.status === 401 ? "需要访问令牌" : "无法连接 SlugGPS 服务，请重试。");
    if (error.status !== 401) reconnectTimer = setTimeout(boot, 1500);
  }
}
$("follow").addEventListener("click", () => setFollow(!follow));
$("locate").addEventListener("click", () => {
  if (playerOnChart() && mapLayout() === "layered" && $("layer").value !== "all" && +$("layer").value !== primary.mapping.layer) $("layer").value = "all";
  if (chart.focusedRoom && playerOnChart()) chart.focusedRoom = primary.mapping.room;
  setFollow(true, true);
});
$("focus-room").addEventListener("click", () => {
  const code = (primary?.region || lastState?.telemetry?.region)?.toUpperCase();
  if (playerOnChart()) {
    if (mapLayout() === "layered" && $("layer").value !== "all" && +$("layer").value !== primary.mapping.layer) $("layer").value = "all";
    chart.fitRoom(primary.mapping.room);
    draw(true);
    detailLayer.schedule();
  } else if (primary?.mapping?.room && code && lastState.map_id) {
    loadRegion(lastState.map_id, code, false, primary.mapping.room);
  } else if (chart.focusedRoom) chart.fitRoom(chart.focusedRoom);
});
$("zoom-in").addEventListener("click", () => chart.map.zoomIn(0.5));
$("zoom-out").addEventListener("click", () => chart.map.zoomOut(0.5));
$("fit").addEventListener("click", () => {
  chart.fit();
  draw(true);
  detailLayer.schedule();
});
const panelNames = {live: "当前位置", browse: "浏览地图", navigate: "导航"};
const hudPanels = Object.keys(panelNames).map(id => ({id, home: $("home-" + id), content: $("panel-" + id),
  hud: $("hud-" + id), setting: $("dock-" + id), button: document.querySelector(`[data-dock="${id}"]`)}));
let sidebarCollapsed = preference("sidebarCollapsed", true);
let activePanel = "all";
let panelTrigger = null;
const panelButtons = Object.keys(panelNames).map(id => [id, $("open-" + id)]);
const dockedPanels = preference("dockedPanels", {});

function renderSidebar() {
  let count = 0;
  for (const {id, home, content, hud, setting, button} of hudPanels) {
    const docked = Boolean(dockedPanels[id]);
    const target = docked ? hud : home;
    if (content.parentElement !== target) {
      hud.open = false;
      target.append(content);
    }
    hud.hidden = !docked;
    home.hidden = docked;
    setting.checked = docked;
    if (docked) count += 1;
    const label = `${docked ? "移回侧栏" : "折叠到地图 HUD"} · ${panelNames[id]}`;
    button.title = label;
    button.setAttribute("aria-label", label);
    button.textContent = docked ? "↙" : "↗";
  }
  $("map-hud").hidden = count === 0;
  const hidden = sidebarCollapsed || count === hudPanels.length;
  document.body.dataset.panel = activePanel;
  setText("drawer-title", panelNames[activePanel] || "地图面板");
  for (const [id, trigger] of panelButtons) {
    trigger.setAttribute("aria-expanded", String(panelIsOpen(id)));
  }
  document.body.dataset.sidebar = hidden ? "hidden" : "shown";
  $("toggle-sidebar").setAttribute("aria-expanded", String(!hidden));
  $("toggle-sidebar").setAttribute("aria-label", hidden ? "显示侧栏" : "折叠侧栏");
  $("toggle-sidebar").disabled = count === hudPanels.length;
}

function dockPanel(id, docked) {
  if (docked && activePanel === id) sidebarCollapsed = true;
  dockedPanels[id] = docked;
  save("dockedPanels", dockedPanels);
  renderSidebar();
}

for (const {id, hud, setting, button} of hudPanels) {
  setting.addEventListener("change", () => dockPanel(id, setting.checked));
  button.addEventListener("click", () => {
    const docked = hud.hidden;
    if (!docked) {
      activePanel = id;
      panelTrigger = $("open-" + id);
      sidebarCollapsed = false;
      save("sidebarCollapsed", false);
    }
    dockPanel(id, docked);
    (docked ? hud.firstElementChild : button).focus();
  });
  hud.addEventListener("toggle", () => {
    if (hud.open) {
      $("layer-panel").open = false;
      if (!sidebarCollapsed) closeSidebar(false);
    }
    renderSidebar();
  });
}
$("layer-panel").addEventListener("toggle", () => {
  if ($("layer-panel").open) {
    hudPanels.forEach(({hud}) => { hud.open = false; });
    if (!sidebarCollapsed) closeSidebar(false);
  }
});
function panelIsOpen(id) {
  const hud = $("hud-" + id);
  return hud.hidden ? !sidebarCollapsed && (activePanel === id || activePanel === "all") : hud.open;
}

function closeSidebar(restoreFocus = true) {
  sidebarCollapsed = true;
  renderSidebar();
  if (restoreFocus) panelTrigger?.focus();
}

for (const [id, trigger] of panelButtons) {
  trigger.addEventListener("click", () => {
    const hud = $("hud-" + id);
    $("layer-panel").open = false;
    if (!hud.hidden) {
      const open = !hud.open;
      hud.open = open;
      if (open) (id === "browse" ? $("search") : hud.querySelector("summary")).focus();
      return;
    }
    if (!sidebarCollapsed && activePanel === id) {
      closeSidebar();
      return;
    }
    hudPanels.forEach(({hud}) => { hud.open = false; });
    activePanel = id;
    panelTrigger = trigger;
    sidebarCollapsed = false;
    renderSidebar();
    if (id === "browse") $("search").focus();
    else $("close-sidebar").focus();
  });
}
$("close-sidebar").addEventListener("click", () => closeSidebar());

// Only the drawer header owns the gesture, so long routes still scroll normally.
const drawerHead = document.querySelector(".drawer-head");
let swipeStart = null;
drawerHead.addEventListener("pointerdown", event => {
  if (!event.isPrimary || event.target.closest("button") ||
      !matchMedia("(max-width: 650px) and (orientation: portrait)").matches) return;
  swipeStart = event.clientY;
  drawerHead.setPointerCapture(event.pointerId);
});
drawerHead.addEventListener("pointerup", event => {
  if (drawerHead.hasPointerCapture(event.pointerId) && swipeStart !== null && event.clientY - swipeStart >= 48) {
    closeSidebar();
  }
});
drawerHead.addEventListener("lostpointercapture", () => { swipeStart = null; });
renderSidebar();
$("toggle-sidebar").addEventListener("click", () => {
  panelTrigger = $("toggle-sidebar");
  activePanel = "all";
  sidebarCollapsed = !sidebarCollapsed;
  save("sidebarCollapsed", sidebarCollapsed);
  renderSidebar();
  if (!sidebarCollapsed) $("close-sidebar").focus();
  else panelTrigger.focus();
});
function immersive(enabled) {
  document.body.dataset.immersive = String(enabled);
  $("immersive").setAttribute("aria-pressed", String(enabled));
  $("immersive").setAttribute("aria-label", enabled ? "退出纯地图模式" : "进入纯地图模式");
  if (enabled) {
    $("layer-panel").open = false;
    hudPanels.forEach(({hud}) => { hud.open = false; });
  }
  chart.updateRouteHint();
}
$("immersive").addEventListener("click", () => {
  const enabled = document.body.dataset.immersive !== "true";
  immersive(enabled);
  if (!enabled) $("immersive").focus();
});
document.addEventListener("keydown", event => {
  if ($("token-dialog").open || event.isComposing) return;
  if (event.key === "/" && !event.ctrlKey && !event.altKey && !event.metaKey &&
      !event.target.closest("input, select, textarea, [contenteditable]") && document.body.dataset.immersive !== "true") {
    event.preventDefault();
    if (!panelIsOpen("browse")) $("open-browse").click();
    $("search").select();
    return;
  }
  if (event.key !== "Escape") return;
  if (document.body.dataset.immersive === "true") {
    immersive(false);
    $("immersive").focus();
    return;
  }
  const open = [$("layer-panel"), ...hudPanels.map(({hud}) => hud)].find(panel => panel.open);
  if (open) {
    open.open = false;
    open.firstElementChild.focus();
  } else if (!sidebarCollapsed && document.body.dataset.immersive !== "true") closeSidebar();
  else immersive(false);
});
$("theme").addEventListener("click", () => {
  const theme = document.documentElement.dataset.theme === "light" ? "dark" : "light";
  document.documentElement.dataset.theme = theme;
  save("theme", theme);
  draw(true);
});
document.addEventListener("fullscreenchange", () => {
  const label = document.fullscreenElement ? "退出全屏" : "进入全屏";
  $("full").title = label;
  $("full").setAttribute("aria-label", label);
});
$("full").addEventListener("click", async () => {
  try {
    if (document.fullscreenElement) await document.exitFullscreen();
    else if (document.documentElement.requestFullscreen) await document.documentElement.requestFullscreen();
    else showMessage("当前浏览器的网页全屏不可用。");
  } catch { showMessage("当前浏览器的网页全屏不可用。"); }
});
$("campaign").addEventListener("change", (event) => {
  browseTarget = null;
  $("plan-room").hidden = true;
  save("campaign", event.target.value);
  setFollow(false);
  loadRegion(event.target.value, preference(`region.${event.target.value}`, null));
});
$("region").addEventListener("change", (event) => {
  browseTarget = null;
  $("plan-room").hidden = true;
  save(`region.${selection.map}`, event.target.value);
  setFollow(false);
  loadRegion(selection.map, event.target.value, true);
});
$("layer").addEventListener("change", (event) => {
  save("layer", event.target.value);
  const layout = mapRequest?.layout ?? chart.layout;
  if (layout !== mapLayout() && selection.map) {
    loadRegion(selection.map, selection.region, false, mapRequest?.focus ?? chart.focusedRoom);
  } else draw(true);
});
$("spoilers").addEventListener("change", () => { lastRouteKey = ""; if (destination) refreshRoute(); });
$("near-shelter").addEventListener("click", () => setDestination("@shelter"));
$("quick-shelter").addEventListener("click", () => setDestination("@shelter"));
$("guide-details").addEventListener("click", () => {
  if (!panelIsOpen("navigate")) $("open-navigate").click();
  else $("panel-navigate").scrollIntoView({block: "nearest"});
  if (route) $("route-steps-panel").open = true;
});
$("guide-exit").addEventListener("click", async () => {
  if (!route) return;
  if (chart.data?.id !== route.region || chart.data?.map_id !== route.map) {
    await loadRegion(route.map, route.region);
  }
  chart.showNextExit();
});
$("plan-room").addEventListener("click", () => {
  if (!browseTarget) return;
  setDestination(browseTarget.id, browseTarget.map, browseTarget.region);
  $("hud-browse").open = false;
  closeSidebar(false);
  if (playerOnChart()) setFollow(true, true);
  $("open-navigate").focus();
});
$("clear-route").addEventListener("click", clearRoute);
$("search").addEventListener("input", search);
$("search-form").addEventListener("keydown", event => {
  if (event.isComposing || !["ArrowDown", "ArrowUp"].includes(event.key)) return;
  const buttons = [...$("results").querySelectorAll("button")];
  if (!buttons.length) return;
  event.preventDefault();
  const index = buttons.indexOf(event.target);
  const next = event.key === "ArrowDown" ? index + 1 : index < 0 ? buttons.length - 1 : index - 1;
  (buttons[next] ?? $("search")).focus();
});
$("search-form").addEventListener("submit", (event) => {
  event.preventDefault();
  $("results").querySelector("button")?.click();
});
$("access").addEventListener("click", () => $("token-dialog").showModal());
$("token-form").addEventListener("submit", (event) => {
  event.preventDefault();
  token = $("token").value;
  try { sessionStorage.setItem("sluggps.token", token); } catch { /* storage optional */ }
  $("token").value = "";
  $("token-dialog").close();
  boot();
});
renderDestination();
boot();
