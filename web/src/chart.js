import {flatLinks, linkKey} from "./flat-links.js";

const mediaMotion = matchMedia("(prefers-reduced-motion: reduce)");
const hasRoomBounds = (room) => Boolean(room && room.geometry_status !== "logical_only"
  && Number.isFinite(room.x) && Number.isFinite(room.y) && room.width > 0 && room.height > 0);
const midpoint = (room) => [room.y + room.height / 2, room.x + room.width / 2];
export const roomBounds = (room) => [[room.y, room.x], [room.y + room.height, room.x + room.width]];
const ink = (variable) => getComputedStyle(document.documentElement).getPropertyValue(variable).trim();
// Atlas directions face into the pipe and use x/y. These vectors face out in Leaflet y/x.
const OUTWARD = [[0, 1], [1, 0], [0, -1], [-1, 0]];

function connectionCurve(start, end, direction, arrivalDirection) {
  const from = OUTWARD[direction], to = OUTWARD[arrivalDirection];
  if (!from || !to) return [start, end];
  const span = Math.hypot(start[0] - end[0], start[1] - end[1]) / 4;
  const first = start.map((value, axis) => value + from[axis] * span);
  const last = end.map((value, axis) => value + to[axis] * span);
  return Array.from({length: 13}, (_, index) => {
    const t = index / 12, u = 1 - t;
    return start.map((value, axis) => u ** 3 * value + 3 * u ** 2 * t * first[axis]
      + 3 * u * t ** 2 * last[axis] + t ** 3 * end[axis]);
  });
}

export function mapIcon(name, title, className = "", count = null) {
  const face = document.createElement("span");
  face.className = "symbol-face";
  if (name) {
    const image = document.createElement("img");
    image.src = `/map-symbols/${name}.png?v=trim1`;
    image.alt = "";
    image.draggable = false;
    face.append(image);
  } else if (className === "symbol-unlock") {
    face.innerHTML = '<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="M8 1 13 8 8 15 3 8Z"/><circle cx="8" cy="8" r="1"/></svg>';
  } else {
    face.textContent = title.slice(0, 2);
    face.classList.add("symbol-text");
  }
  if (count != null) {
    const badge = document.createElement("small");
    badge.textContent = count;
    face.append(badge);
  }
  return L.divIcon({className: "map-symbol " + className, html: face, iconSize: [21, 21], iconAnchor: [10.5, 10.5]});
}

export class Chart {
  constructor(onRoom, onDrag, onFocus) {
    this.map = L.map("map", {
      crs: L.CRS.Simple, minZoom: -5, maxZoom: 6, zoomSnap: 0.25, zoomDelta: 0.5,
      zoomControl: false, attributionControl: false, preferCanvas: true
    }).setView([0, 0], 0);
    const scaleIcons = () => {
      const factor = Math.max(.32, Math.min(1, 2 ** ((this.map.getZoom() - 2) * .38)));
      this.map.getContainer().style.setProperty("--marker-scale", factor);
    };
    scaleIcons();
    this.map.on("zoom", scaleIcons);
    this.map.on("dragstart boxzoomstart", () => {
      clearTimeout(this.clickTimer);
      onDrag();
    });
    this.routeHint = document.getElementById("route-edge");
    this.routeHint.addEventListener("click", () => this.showNextExit());
    this.onManualMove = onDrag;
    this.map.on("move zoom resize", this.updateRouteHint, this);
    this.map.on("zoomstart", () => {
      clearTimeout(this.clickTimer);
      this.zooming = true;
      if (!this.fittingRoom) this.followFitRoom = null;
    });
    this.map.on("zoomend", () => {
      this.zooming = false;
      this.followPlayer();
    });
    this.map.on("moveend", () => {
      if (!this.followPanning) return;
      this.followPanning = false;
      requestAnimationFrame(() => this.followPlayer());
    });
    new ResizeObserver(() => {
      this.map.invalidateSize({pan: false});
      if (this.followFitRoom) this.fitRoom(this.followFitRoom, null, true);
      else this.followPlayer();
    }).observe(this.map.getContainer());
    [0, 1, 2, "flat"].forEach((depth, index) => {
      const pane = this.map.createPane("terrain-" + depth);
      pane.style.zIndex = 230 + index;
      pane.style.pointerEvents = "none";
    });
    this.paths = L.layerGroup().addTo(this.map);
    this.rooms = L.layerGroup().addTo(this.map);
    this.poi = L.layerGroup().addTo(this.map);
    this.navigation = L.layerGroup().addTo(this.map);
    this.endpoint = L.layerGroup().addTo(this.map);
    this.endpointRenderer = L.svg();
    this.players = new Map();
    this.images = [];
    this.shelterMarkers = new Map();
    this.connectedPairs = new Set();
    this.detailedShelterEntrances = new Set();
    this.onRoom = onRoom;
    this.onFocus = onFocus;
  }

  clear() {
    this.stop();
    this.setFollowTarget(null);
    this.followFitRoom = null;
    this.renderedRoute = null;
    this.nextExit = null;
    this.updateRouteHint();
    this.players.forEach(({marker}) => marker.remove());
    this.players.clear();
    this.shelterMarkers.clear();
    this.detailedShelterEntrances.clear();
    this.clearImages();
    this.trail?.remove();
    for (const group of [this.paths, this.rooms, this.poi, this.navigation, this.endpoint]) group.clearLayers();
    this.region = null;
    this.data = null;
    this.flatPaths = null;
    this.pipeDetails = new Map();
    this.activeRoom = null;
    this.focusedRoom = null;
    clearTimeout(this.clickTimer);
  }

  setRegion(region, layout, preserveZoom, restore) {
    const previousZoom = this.map.getZoom();
    this.clear();
    this.region = region;
    this.layout = layout;
    this.projected = (layout === "flat" || region.source === "installed_layout") && Boolean(region.flat);
    this.map.getContainer().dataset.mapLayout = layout;
    this.data = region;
    this.sheltersWithEntrances = new Set(Object.entries(region.connections).flatMap(([source, edges]) =>
      region.rooms[source]?.poi === "shelter" ? [] : edges.filter(edge => edge.exit &&
        region.rooms[edge.target]?.poi === "shelter").map(edge => edge.target)));
    if (this.projected) {
      const rooms = Object.fromEntries(Object.values(region.rooms)
        .filter(room => hasRoomBounds(room) && Array.isArray(room.flat))
        .map(room => [room.id, {...room, y: room.flat[0], x: room.flat[1]}]));
      this.data = {...region, rooms, bounds: region.flat.bounds, layers: [{id: "flat", image: region.flat.image}]};
      this.flatPaths = flatLinks(rooms, region.connections, (id, p) => this.point(id, p));
    }
    if (restore) {
      this.focusedRoom = Object.hasOwn(this.data.rooms, restore.focus) ? restore.focus : null;
      this.map.setView(restore.center, restore.zoom, {animate: false});
    }
    else {
      this.fit();
      if (preserveZoom) this.map.setZoom(previousZoom, {animate: false});
    }
  }

  point(id, point) {
    if (!this.projected || !point) return point;
    const room = this.region.rooms[id];
    if (!room || !Array.isArray(room.flat) || !hasRoomBounds(room)) return null;
    const {x, y, flat} = room;
    return [flat[0] + (point[0] - y), flat[1] + (point[1] - x)];
  }

  pipeTrace(source, target, point) {
    return this.pipeDetails?.get(source)?.get(target + ":" + point);
  }

  setPipeDetails(entries) {
    if (!this.data) return;
    const available = entries.filter(([, detail]) => detail?.available);
    if (available.length === this.pipeDetails.size &&
        available.every(([room]) => this.pipeDetails.has(room.id))) return;
    this.pipeDetails.clear();
    for (const [room, detail] of available) {
      const pipes = new Map();
      for (const node of detail.markers) {
        if (node.kind !== "exit" || !node.target || !node.path || node.path.length < 2) continue;
        const points = node.path.map(point => this.point(room.id, point));
        pipes.set(node.target.room + ":" + points[0], points);
      }
      this.pipeDetails.set(room.id, pipes);
    }
    if (this.projected) {
      this.flatPaths = flatLinks(this.data.rooms, this.data.connections,
        (id, point) => this.point(id, point), (a, b, point) => this.pipeTrace(a, b, point));
    }
    // Detail requests complete after both the basemap and the route were painted.
    this.paths.eachLayer(layer => {
      const link = layer.options.roomLink;
      if (link) {
        const detailed = this.pipeDetails.has(link.source) || this.pipeDetails.has(link.edge.target);
        layer.setLatLngs(this.connectionPath(link.source, link.edge));
        layer.setStyle(this.connectionStyle(detailed));
      }
    });
    if (this.renderedRoute) this.renderRoute(this.renderedRoute);
  }

  connectionPath(source, edge) {
    const start = this.point(source, edge.exit);
    const end = this.point(edge.target, edge.arrival);
    if (!start || !end) return [start, end].filter(Boolean);
    const path = this.flatPaths?.get(linkKey(source, edge.target, start, end));
    if (path && path[0][0] === start[0] && path[0][1] === start[1]
        && path.at(-1)[0] === end[0] && path.at(-1)[1] === end[1]) return path;
    const from = this.pipeTrace(source, edge.target, start) ?? [start];
    const to = this.pipeTrace(edge.target, source, end) ?? [end];
    return [...from.slice(0, -1), ...connectionCurve(from.at(-1), to.at(-1), edge.direction, edge.arrival_direction),
      ...to.slice(0, -1).reverse()];
  }

  keepInView(point) {
    this.map.panInside(point, {padding: [65, 65], animate: false});
  }

  fit() {
    if (!this.data) return;
    this.followFitRoom = null;
    this.focusedRoom = null;
    this.endpoint.clearLayers();
    // The atlas margins vary. Fit the occupied area and reserve room for touch controls.
    const rooms = Object.values(this.data.rooms).filter(hasRoomBounds);
    const box = rooms.length ? L.latLngBounds(rooms.flatMap(roomBounds)) : this.data.bounds;
    const size = this.map.getSize();
    this.map.fitBounds(box, {paddingTopLeft: [24, 62], paddingBottomRight: [size.x < 580 ? 65 : 85, 92], animate: false});
  }

  fitRoom(id, target = null, following = false) {
    const room = this.data?.rooms[id];
    if (!hasRoomBounds(room)) return;
    this.followFitRoom = following ? id : null;
    this.focusedRoom = id;
    this.endpoint.clearLayers();
    this.fittingRoom = true;
    this.map.fitBounds(roomBounds(room), {paddingTopLeft: [26, 64], paddingBottomRight: [72, 104],
      maxZoom: 5, animate: false});
    this.fittingRoom = false;
    if (target) {
      target = this.point(id, target);
      this.keepInView(target);
      L.circleMarker(target, {radius: 13, color: ink("--amber"), weight: 2, fillOpacity: .12,
        interactive: false, renderer: this.endpointRenderer, className: "endpoint-highlight"}).addTo(this.endpoint);
    }
    this.map.getContainer().dataset.focusedRoom = id;
  }

  addImage(layer, url) {
    const image = L.imageOverlay(url, this.data.bounds, {pane: "terrain-" + layer, alt: ""});
    this.images.push({layer, image, url});
    return image;
  }

  clearImages() {
    this.images.forEach(({image, url}) => { image.remove(); URL.revokeObjectURL(url); });
    this.images = [];
  }

  connectionStyle(detailed) {
    if (detailed) return {weight: 1.5, opacity: .85, dashArray: "4 3"};
    return {weight: 1, opacity: this.projected ? .68 : .42, dashArray: this.projected ? "2 3" : "3 5"};
  }

  paint(layer, showPoi, visibleRooms, showConnections, roomSymbols, preview) {
    if (!this.data) return;
    if (this.data.source === "installed_layout") layer = "flat";
    const {rooms, connections, preview_links, rifts} = this.data;
    const accept = (room) => hasRoomBounds(room) && (layer === "all" || layer === "flat" || +layer === room.layer)
      && (!visibleRooms || visibleRooms.has(room.id));
    const interactive = Object.values(rooms).filter(accept);
    interactive.sort((a, b) => a.layer - b.layer);
    this.paths.clearLayers();
    this.rooms.clearLayers();
    this.poi.clearLayers();
    this.shelterMarkers.clear();
    this.painted = new Set(interactive.map((room) => room.id));
    this.connectedPairs.clear();
    this.images.forEach((entry) => this.toggleImage(entry, layer, visibleRooms));
    const connectionStyle = {color: ink("--muted"), interactive: false};
    if (showConnections && !visibleRooms && (layer === "all" || layer === "flat" || +layer === 0) && preview_links?.length) {
      L.polyline(preview_links, {...connectionStyle, ...this.connectionStyle(false)}).addTo(this.paths);
    }
    const seen = new Set();
    for (const room of interactive) {
      if (preview.geometry && room.preview_lines?.length) {
        L.polyline(room.preview_lines, {color: ink("--ink"), opacity: .77, weight: 1.25, interactive: false})
          .addTo(this.paths);
      }
      for (const edge of showConnections ? connections[room.id] : []) {
        const other = rooms[edge.target];
        if (!accept(other)) continue;
        const start = this.point(room.id, edge.exit);
        const end = this.point(other.id, edge.arrival);
        if (!start || !end) continue;
        const fwd = linkKey(room.id, other.id, start, end);
        const rev = linkKey(other.id, room.id, end, start);
        if (seen.has(fwd) || seen.has(rev)) continue;
        seen.add(fwd);
        const path = this.connectionPath(room.id, edge);
        if (path.length >= 2) {
          this.connectedPairs.add(room.id + ":" + other.id);
          this.connectedPairs.add(other.id + ":" + room.id);
          const detailed = this.pipeDetails.has(room.id) || this.pipeDetails.has(other.id);
          L.polyline(path, {...connectionStyle, ...this.connectionStyle(detailed), renderer: this.endpointRenderer, noClip: true,
            smoothFactor: 0, className: "connection-link", roomLink: {source: room.id, edge}}).addTo(this.paths);
        }
      }
      const hit = L.rectangle(roomBounds(room), {weight: visibleRooms ? 1 : 0, color: ink("--muted"), opacity: .55,
        fillColor: ink("--edge"), fillOpacity: visibleRooms ? 0.42 : 0, bubblingMouseEvents: false});
      hit.bindTooltip(() => {
        const label = document.createElement("span");
        label.textContent = room.id;
        return label;
      }, {sticky: true}).on("click", () => {
        clearTimeout(this.clickTimer);
        this.clickTimer = setTimeout(() => this.onRoom(room.id), 270);
      }).on("dblclick", () => {
        clearTimeout(this.clickTimer);
        this.onFocus(room.id);
      }).addTo(this.rooms);
      const echo = preview.echoes && this.data.echoes?.[room.id];
      if (echo) {
        const title = "回响 · " + room.id;
        const marker = L.marker(this.point(room.id, echo.point), {title, alt: title,
          icon: mapIcon(echo.sprite, "回响", "symbol-echo"), zIndexOffset: 410});
        const popup = document.createElement("section");
        popup.className = "detail-popup";
        popup.textContent = title + " · 静态位置，是否出现取决于剧情和业力等条件。";
        const go = document.createElement("button");
        go.textContent = "导航至该房间";
        go.onclick = () => { marker.closePopup(); this.onRoom(room.id); };
        popup.append(go);
        marker.bindPopup(popup).addTo(this.poi);
      }
      if (showPoi && room.poi !== "shelter") {
        for (const edge of connections[room.id]) {
          const targetRoom = this.region.rooms[edge.target];
          if (targetRoom?.poi === "shelter" && edge.exit && (!visibleRooms || visibleRooms.has(edge.target))) {
            const title = `庇护所入口 · ${edge.target}`;
            const marker = L.marker(this.point(room.id, edge.exit), {icon: mapIcon(roomSymbols?.shelter, "庇护", "symbol-poi"),
              title, alt: title, zIndexOffset: 20}).on("click", () => this.onRoom(edge.target));
            this.shelterMarkers.set(`${room.id}/${edge.target}`, marker);
          } else if (targetRoom?.poi === "gate" && targetRoom.geometry_status === "logical_only" && edge.exit
              && (!visibleRooms || visibleRooms.has(edge.target))) {
            const dest = edge.gate_target_region ? ` → ${edge.gate_target_region}` : "";
            const title = `${edge.target}${dest}（无底图矩形）`;
            L.marker(this.point(room.id, edge.exit), {icon: mapIcon(roomSymbols?.gate, "业力", "symbol-poi symbol-logical-gate"),
              title, alt: title, zIndexOffset: 22}).on("click", () => this.onRoom(edge.target)).addTo(this.poi);
          }
        }
      }
      if (showPoi && room.poi && !this.sheltersWithEntrances.has(room.id)) {
        const entry = room.poi_point ?? connections[room.id].find(edge => edge.exit)?.exit;
        if (entry) L.marker(this.point(room.id, entry), {icon: mapIcon(roomSymbols?.[room.poi], room.poi === "shelter" ? "庇护" : "业力", "symbol-poi"),
          title: room.id, alt: room.id, zIndexOffset: 20}).on("click", () => this.onRoom(room.id)).addTo(this.poi);
      }
    }
    this.showShelterOverview(this.detailedShelterEntrances);
    if (preview.rifts) {
      for (const rift of rifts ?? []) {
        if (!this.painted.has(rift.room)) continue;
        const marker = L.marker(rift.point, {icon: mapIcon(preview.riftSymbol, "裂", "symbol-rift"),
          title: `裂隙 · ${rift.room}`, alt: `裂隙 · ${rift.room}`, zIndexOffset: 25});
        marker.bindPopup(() => {
          const content = document.createElement("div");
          const label = document.createElement("strong");
          const target = document.createElement("p");
          label.textContent = `裂隙 · ${rift.room}`;
          const known = [rift.target_region, rift.target_room].filter(Boolean).join(" · ");
          target.textContent = known && !visibleRooms ? `目的地 ${known}` : "地图未标注可显示的目的地";
          content.append(label, target);
          return content;
        }).addTo(this.poi);
      }
    }
    this.activeRoom = null;
  }

  showShelterOverview(detailedEntrances) {
    this.detailedShelterEntrances = detailedEntrances;
    for (const [key, marker] of this.shelterMarkers) {
      if (detailedEntrances.has(key)) this.poi.removeLayer(marker);
      else this.poi.addLayer(marker);
    }
  }

  toggleImage({layer, image}, selection, visibleRooms) {
    if (this.data?.source === "installed_layout") selection = "flat";
    if (selection === "flat" && !this.projected) selection = "all";
    if (!visibleRooms && (selection === "all" || selection === "flat" || +selection === layer)) {
      image.setOpacity(selection === "all" ? [.78, .88, 1][layer] : 1).addTo(this.map);
    } else image.remove();
  }

  renderRoute(route) {
    this.renderedRoute = route;
    this.navigation.clearLayers();
    this.nextExit = null;
    if (!route || !this.data) {
      this.updateRouteHint();
      return;
    }
    const color = ink("--amber");
    const room = route.rooms[0];
    const next = route.links[0] ?? route.transition;
    if (next?.exit && this.painted.has(room)) {
      this.nextExit = {point: this.point(room, next.exit), label: next.target ?? next.region};
      L.circleMarker(this.nextExit.point, {renderer: this.endpointRenderer, radius: 7, color, weight: 2,
        fillOpacity: .14, interactive: false, className: "route-next-exit"}).addTo(this.navigation);
    }
    route.links.forEach((edge, index) => {
      const id = route.rooms[index];
      const next = route.rooms[index + 1];
      if (!this.painted.has(id) || !this.painted.has(next)) return;
      const points = this.connectionPath(id, edge);
      const style = {color, weight: 2.5, dashArray: "5 6", interactive: false, renderer: this.endpointRenderer};
      if (points.length >= 2) L.polyline(points, {...style, noClip: true, smoothFactor: 0, className: "route-link"}).addTo(this.navigation);
      else if (points.length === 1) L.circleMarker(points[0], {...style, radius: 5, fill: false}).addTo(this.navigation);
    });
    this.updateRouteHint();
  }

  showNextExit() {
    if (!this.nextExit) return;
    clearTimeout(this.clickTimer);
    this.onManualMove();
    this.map.setView(this.nextExit.point, this.map.getZoom(), {animate: false});
  }

  updateRouteHint() {
    const hint = this.routeHint;
    const point = this.nextExit && this.map.latLngToContainerPoint(this.nextExit.point);
    const size = this.map.getSize();
    const immersive = document.body.dataset.immersive === "true";
    const right = immersive ? 58 : 70;
    const top = immersive ? 12 : 55;
    const bottom = immersive ? 14 : 145;
    hint.hidden = !point || (point.x >= 12 && point.x <= size.x - right &&
      point.y >= top && point.y <= size.y - bottom);
    if (hint.hidden) return;
    const label = this.nextExit.label;
    const text = `管口 ${label}`;
    if (hint.lastElementChild.textContent !== text) {
      hint.lastElementChild.textContent = text;
      hint.setAttribute("aria-label", `查看通往 ${label} 的管口`);
    }
    const halfWidth = hint.offsetWidth / 2;
    const halfHeight = hint.offsetHeight / 2;
    const minX = halfWidth + 8;
    const maxX = Math.max(minX, size.x - halfWidth - right);
    const minY = Math.min(size.y / 2, halfHeight + top);
    const maxY = Math.max(size.y / 2, size.y - halfHeight - bottom);
    const center = L.point((minX + maxX) / 2, (minY + maxY) / 2);
    const delta = point.subtract(center);
    const horizontal = delta.x === 0 ? Infinity : ((delta.x > 0 ? maxX : minX) - center.x) / delta.x;
    const vertical = delta.y === 0 ? Infinity : ((delta.y > 0 ? maxY : minY) - center.y) / delta.y;
    const edge = center.add(delta.multiplyBy(Math.min(1, horizontal, vertical)));
    hint.style.left = `${Math.round(edge.x)}px`;
    hint.style.top = `${Math.round(edge.y)}px`;
    hint.style.setProperty("--exit-angle", `${Math.atan2(delta.y, delta.x)}rad`);
  }

  renderTrail(segments) {
    if (!segments.length) {
      this.trail?.remove();
      return;
    }
    this.trail ??= L.polyline([], {weight: 1.5, opacity: 0.62, interactive: false, renderer: this.endpointRenderer,
      className: "player-trail"});
    this.trail.setStyle({color: ink("--blue")});
    this.trail.setLatLngs(segments).addTo(this.map);
  }

  setPlayers(players, primary, moving, stale, follow, sequence) {
    const visible = new Set();
    const now = performance.now();
    for (const player of players) {
      const mapping = player.mapping;
      if (!mapping?.point || !this.painted?.has(mapping.room)) continue;
      let entry = this.players.get(player.id);
      const located = mapping.precision === "position" || mapping.precision === "shortcut";
      const previousPoint = entry?.room === mapping.room ? entry.lastLocated : null;
      const point = this.point(mapping.room, mapping.point);
      const style = "slug-marker" + (player.id === primary?.id ? "" : " remote") +
        (mapping.precision === "room" || mapping.precision === "held" ? " room-only" : "") +
        (mapping.precision === "shortcut" ? " in-pipe" : "") + (stale ? " stale" : "");
      if (!entry) {
        entry = {marker: L.marker(point, {interactive: false, keyboard: false, zIndexOffset: 1000})};
        entry.marker.setIcon(L.divIcon({className: style, iconSize: [13, 13]})).addTo(this.map);
        this.players.set(player.id, entry);
      }
      visible.add(player.id);
      if (entry.style !== style) entry.marker.setIcon(L.divIcon({className: style, iconSize: [13, 13]}));
      const interpolate = moving && (located || mapping.precision === "held") && previousPoint && !mediaMotion.matches;
      const unchanged = entry.target && entry.target[0] === point[0] && entry.target[1] === point[1];
      if (entry.sequence !== sequence) {
        entry.duration = entry.sampledAt === undefined ? 86 : Math.min(500, Math.max(25, now - entry.sampledAt));
        entry.sampledAt = now;
        entry.sequence = sequence;
      }
      if (interpolate && !unchanged) {
        const from = entry.marker.getLatLng();
        entry.from = [from.lat, from.lng];
        entry.since = now;
      } else if (!interpolate) {
        entry.marker.setLatLng(point);
        entry.from = null;
      }
      entry.target = point;
      entry.style = style;
      entry.precision = mapping.precision;
      entry.room = mapping.room;
      entry.lastLocated = located ? point : previousPoint;
    }
    this.players.forEach((entry, id) => {
      if (!visible.has(id)) {
        entry.marker.remove();
        this.players.delete(id);
      }
    });
    this.setFollowTarget(follow ? primary?.id : null);
    this.followPlayer();
    if (!moving) this.stop();
    else if (!this.frame && [...this.players.values()].some((entry) => entry.from)) this.animate();
    this.activeRoom = primary?.mapping?.room;
  }

  followPlayer() {
    const player = this.players?.get(this.followId);
    if (!player || player.precision === "held" || this.zooming || this.followPanning) return;
    const room = this.data?.rooms[player.room];
    if (this.followWholeRoom && room && this.map.getBounds().contains(roomBounds(room))) return;
    const size = this.map.getSize();
    const offset = this.map.latLngToContainerPoint(player.marker.getLatLng()).subtract(size.divideBy(2));
    // Wait until the marker leaves the middle 44%, then bring it back inside the middle 24%.
    const nudge = (distance, dimension) => Math.abs(distance) > dimension * .22
      ? Math.round(distance - Math.sign(distance) * dimension * .12) : 0;
    const pan = L.point(nudge(offset.x, size.x), nudge(offset.y, size.y));
    if (!pan.x && !pan.y) return;
    this.followPanning = !mediaMotion.matches;
    this.map.panBy(pan, {animate: this.followPanning, duration: .28, easeLinearity: .45});
  }

  stopFollowPan() {
    if (!this.followPanning) return;
    this.followPanning = false;
    this.map.stop();
  }

  setFollowTarget(id) {
    this.followId = id;
    if (id == null) this.stopFollowPan();
  }

  setFollowMode(enabled) {
    const zoomAnchor = enabled ? "center" : true;
    this.map.options.scrollWheelZoom = zoomAnchor;
    this.map.options.touchZoom = zoomAnchor;
    this.map.options.doubleClickZoom = zoomAnchor;
    if (!enabled) {
      this.followFitRoom = null;
      this.setFollowTarget(null);
    }
  }

  animate() {
    this.frame = requestAnimationFrame((now) => {
      this.frame = 0;
      let more = false;
      for (const entry of this.players.values()) {
        if (!entry.from) continue;
        const fraction = Math.min(1, (now - entry.since) / entry.duration);
        entry.marker.setLatLng(entry.from.map((coord, index) => coord + (entry.target[index] - coord) * fraction));
        if (fraction === 1) entry.from = null;
        else more = true;
      }
      this.followPlayer();
      if (more) this.animate();
    });
  }

  stop() {
    if (this.frame) cancelAnimationFrame(this.frame);
    this.frame = 0;
    this.players.forEach((entry) => { entry.from = null; });
  }

  focus(id, point) {
    if (!hasRoomBounds(this.data?.rooms[id])) return;
    this.followFitRoom = null;
    this.map.setView(this.point(id, point) || midpoint(this.data.rooms[id]), this.map.getZoom(), {animate: false});
  }
}
