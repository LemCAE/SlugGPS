const mediaMotion = matchMedia("(prefers-reduced-motion: reduce)");
const midpoint = (room) => [room.y + room.height / 2, room.x + room.width / 2];
export const roomBounds = (room) => [[room.y, room.x], [room.y + room.height, room.x + room.width]];
const ink = (variable) => getComputedStyle(document.documentElement).getPropertyValue(variable).trim();

export function mapIcon(name, title, className = "", count = null) {
  const face = document.createElement("span");
  face.className = "symbol-face";
  if (name) {
    const image = document.createElement("img");
    image.src = `/map-symbols/${name}.png?v=trim1`;
    image.alt = "";
    image.draggable = false;
    face.append(image);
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
    this.map.on("dragstart boxzoomstart", onDrag);
    new ResizeObserver(() => this.map.invalidateSize({pan: false})).observe(this.map.getContainer());
    this.panels = [0, 1, 2].map((depth) => {
      const pane = this.map.createPane("terrain-" + depth);
      pane.style.zIndex = 230 + depth;
      pane.style.pointerEvents = "none";
      return pane;
    });
    this.paths = L.layerGroup().addTo(this.map);
    this.rooms = L.layerGroup().addTo(this.map);
    this.poi = L.layerGroup().addTo(this.map);
    this.navigation = L.layerGroup().addTo(this.map);
    this.highlight = L.layerGroup().addTo(this.map);
    this.endpoint = L.layerGroup().addTo(this.map);
    this.endpointRenderer = L.svg();
    this.players = new Map();
    this.images = [];
    this.onRoom = onRoom;
    this.onFocus = onFocus;
  }

  clear() {
    this.stop();
    this.players.forEach(({marker}) => marker.remove());
    this.players.clear();
    this.images.forEach(({image, url}) => { image.remove(); URL.revokeObjectURL(url); });
    this.images = [];
    for (const group of [this.paths, this.rooms, this.poi, this.navigation, this.highlight, this.endpoint]) group.clearLayers();
    this.data = null;
    this.activeRoom = null;
    this.focusedRoom = null;
    clearTimeout(this.clickTimer);
  }

  setRegion(data, preserveZoom, restore) {
    const previousZoom = this.map.getZoom();
    this.clear();
    this.data = data;
    if (restore) {
      this.focusedRoom = Object.hasOwn(data.rooms, restore.focus) ? restore.focus : null;
      this.map.setView(restore.center, restore.zoom, {animate: false});
    }
    else {
      this.fit();
      if (preserveZoom) this.map.setZoom(previousZoom, {animate: false});
    }
  }

  keepInView(point) {
    this.map.panInside(point, {padding: [65, 65], animate: false});
  }

  fit() {
    if (!this.data) return;
    this.focusedRoom = null;
    this.endpoint.clearLayers();
    // The atlas margins vary. Fit the occupied area and reserve room for touch controls.
    const rooms = Object.values(this.data.rooms);
    const box = rooms.length ? L.latLngBounds(rooms.flatMap(roomBounds)) : this.data.bounds;
    const size = this.map.getSize();
    this.map.fitBounds(box, {paddingTopLeft: [24, 90], paddingBottomRight: [size.x < 580 ? 56 : 85, 65], animate: false});
  }

  fitRoom(id, target = null) {
    const room = this.data?.rooms[id];
    if (!room) return;
    this.focusedRoom = id;
    this.endpoint.clearLayers();
    this.map.fitBounds(roomBounds(room), {paddingTopLeft: [26, 101], paddingBottomRight: [74, 85],
      maxZoom: 5, animate: false});
    if (target) {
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

  paint(layer, showPoi, visibleRooms, activeDepth, showConnections, roomSymbols, preview) {
    if (!this.data) return;
    const {rooms, connections, preview_links, rifts} = this.data;
    const accept = (room) => room && (layer === "all" || +layer === room.layer)
      && (!visibleRooms || visibleRooms.has(room.id));
    const interactive = Object.values(rooms).filter(accept);
    const idOrder = (a, b) => Number(a.layer === activeDepth) - Number(b.layer === activeDepth);
    interactive.sort(idOrder);
    this.paths.clearLayers();
    this.rooms.clearLayers();
    this.poi.clearLayers();
    this.painted = new Set(interactive.map((room) => room.id));
    for (const [index, pane] of this.panels.entries()) pane.style.zIndex = index === activeDepth ? 235 : 230 + index;
    this.images.forEach((entry) => this.toggleImage(entry, layer, visibleRooms, activeDepth));
    const connectionStyle = {color: ink("--muted"), opacity: 0.42, weight: 1, dashArray: "3 5", interactive: false};
    if (showConnections && !visibleRooms && (layer === "all" || +layer === 0) && preview_links?.length) {
      L.polyline(preview_links, connectionStyle).addTo(this.paths);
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
        const key = [room.id, other.id].sort().join("/");
        if (seen.has(key)) continue;
        seen.add(key);
        const reverse = connections[other.id].find((candidate) => candidate.target === room.id);
        L.polyline([edge.exit || midpoint(room), reverse?.exit || midpoint(other)], connectionStyle).addTo(this.paths);
      }
      const hit = L.rectangle(roomBounds(room), {weight: visibleRooms ? 1 : 0, color: ink("--muted"), opacity: .55,
        fillColor: ink("--edge"), fillOpacity: visibleRooms ? 0.42 : 0.02, bubblingMouseEvents: false});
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
      if (showPoi && room.poi) {
        const entry = room.poi_point ?? connections[room.id].find(edge => edge.exit)?.exit;
        if (entry) L.marker(entry, {icon: mapIcon(roomSymbols?.[room.poi], room.poi === "shelter" ? "庇护" : "业力", "symbol-poi"),
          title: room.id, alt: room.id, zIndexOffset: 20}).on("click", () => this.onRoom(room.id)).addTo(this.poi);
      }
    }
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

  toggleImage({layer, image}, selection, visibleRooms, active) {
    if (!visibleRooms && (selection === "all" || +selection === layer)) {
      image.setOpacity(active == null || active === layer || selection !== "all" ? 1 : 0.64).addTo(this.map);
    } else image.remove();
  }

  selectRoom(id) {
    if (this.activeRoom === id) return;
    this.activeRoom = id;
    this.highlight.clearLayers();
    if (!this.painted?.has(id)) return;
    L.rectangle(roomBounds(this.data.rooms[id]), {color: ink("--green"), weight: 1.5, fillOpacity: 0.09,
      interactive: false, dashArray: "4 3"}).addTo(this.highlight);
  }

  renderRoute(route) {
    this.navigation.clearLayers();
    if (!route || !this.data) return;
    const {rooms, connections} = this.data;
    route.rooms.forEach((id, i) => {
      if (!this.painted.has(id)) return;
      L.rectangle(roomBounds(rooms[id]), {color: ink("--amber"), weight: 1.5, fillOpacity: 0.11, interactive: false})
        .addTo(this.navigation);
      const next = route.rooms[i + 1];
      if (!this.painted.has(next)) return;
      const reverse = connections[next].find((edge) => edge.target === id);
      const points = [midpoint(rooms[id]), route.links[i].exit, reverse?.exit, midpoint(rooms[next])].filter(Boolean);
      L.polyline(points, {color: ink("--amber"), weight: 2.5, interactive: false}).addTo(this.navigation);
    });
  }

  renderTrail(points) {
    if (this.trail) this.trail.remove();
    this.trail = null;
    if (points.length > 1)
      this.trail = L.polyline(points, {color: ink("--blue"), weight: 1.5, opacity: 0.62, interactive: false}).addTo(this.paths);
  }

  setPlayers(players, primary, moving, stale, follow) {
    const visible = new Set();
    for (const player of players) {
      const mapping = player.mapping;
      if (!mapping?.point || !this.painted?.has(mapping.room)) continue;
      const key = `${mapping.room}/${mapping.precision}`;
      const style = "slug-marker" + (player.id === primary?.id ? "" : " remote") +
        (mapping.precision === "room" ? " room-only" : "") + (stale ? " stale" : "");
      let entry = this.players.get(player.id);
      if (!entry) {
        entry = {marker: L.marker(mapping.point, {interactive: false, keyboard: false, zIndexOffset: 1000})};
        entry.marker.setIcon(L.divIcon({className: style, iconSize: [13, 13]})).addTo(this.map);
        this.players.set(player.id, entry);
      }
      visible.add(player.id);
      if (entry.style !== style) entry.marker.setIcon(L.divIcon({className: style, iconSize: [13, 13]}));
      const interpolate = moving && mapping.precision === "position" && key === entry.key && !mediaMotion.matches;
      const unchanged = entry.target && entry.target[0] === mapping.point[0] && entry.target[1] === mapping.point[1];
      if (interpolate && !unchanged) {
        const from = entry.marker.getLatLng();
        entry.from = [from.lat, from.lng];
        entry.since = performance.now();
      } else if (!interpolate) {
        entry.marker.setLatLng(mapping.point);
        entry.from = null;
      }
      entry.target = mapping.point;
      entry.style = style;
      entry.key = key;
    }
    this.players.forEach((entry, id) => {
      if (!visible.has(id)) {
        entry.marker.remove();
        this.players.delete(id);
      }
    });
    if (follow && this.players.has(primary?.id)) {
      this.keepInView(this.players.get(primary.id).target);
    }
    if (!moving) this.stop();
    else if (!this.frame && [...this.players.values()].some((entry) => entry.from)) this.animate();
    this.selectRoom(primary?.mapping?.room);
  }

  animate() {
    this.frame = requestAnimationFrame((now) => {
      this.frame = 0;
      let more = false;
      for (const entry of this.players.values()) {
        if (!entry.from) continue;
        const fraction = Math.min(1, (now - entry.since) / 86);
        entry.marker.setLatLng(entry.from.map((coord, index) => coord + (entry.target[index] - coord) * fraction));
        if (fraction === 1) entry.from = null;
        else more = true;
      }
      if (more) this.animate();
    });
  }

  stop() {
    if (this.frame) cancelAnimationFrame(this.frame);
    this.frame = 0;
    this.players.forEach((entry) => { entry.from = null; });
  }

  focus(id, point) {
    if (!this.data?.rooms[id]) return;
    this.map.setView(point || midpoint(this.data.rooms[id]), this.map.getZoom(), {animate: false});
  }
}
