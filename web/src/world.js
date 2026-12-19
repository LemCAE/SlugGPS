import { flatLinks } from "./flat-links.js";

const template = `<style>
:host{color-scheme:dark;--mint:#90f3ce;--line:#2b4046;--dim:#9cafb3;--bg:#101e23}
*{box-sizing:border-box}main{margin:0;font:14px "Segoe UI","Microsoft YaHei",sans-serif;color:#ecf5f4;overflow:hidden;background:#091317}
button,select,input,a{font:inherit;color:inherit}button,select,a{cursor:pointer}button,select,input{border:1px solid var(--line);border-radius:9px;background:var(--bg);padding:9px 13px;outline-offset:3px}button:hover,a:hover,select:hover{background:#20373c}button:active{transform:scale(.97)}
header,nav,.group,.name,#toolbar,.badge{display:flex;align-items:center;gap:10px}
header{height:66px;padding:0 24px;border-bottom:1px solid #26373d;background:#0e1b20;gap:18px}header h1{font-size:16px;font-weight:600;margin:0;border-left:1px solid #354347;padding-left:19px}header strong{font:bold 21px Arial;letter-spacing:-.7px}
nav{margin-left:auto}.badge{font-size:13px;color:#c2d4d6;gap:7px}.badge i{height:7px;width:7px;background:var(--mint);border-radius:50%}.muted{color:var(--dim);font-size:12px}a{text-decoration:none}header a{padding:9px 12px;border-radius:8px;color:#a5c2c8}
#view{position:fixed;inset:66px 0 0;overflow:hidden;background:radial-gradient(ellipse at 51% 44%,#15272c88,transparent 70%),radial-gradient(#243237 0.8px,transparent 1px) 0 0/25px 25px;touch-action:none;cursor:grab;user-select:none}
#view:active{cursor:grabbing}canvas,#pins{position:absolute;inset:0}#pins{pointer-events:none}
.pin{position:absolute;display:flex;align-items:center;gap:6px;white-space:nowrap;transform:translate(-50%,-50%);background:#081216ed;border:1px solid #324347;padding:5px 8px;color:#eef8f8;box-shadow:0 2px 8px #0007;font-weight:600;border-radius:7px;font-size:clamp(12px,.95vw,16px)}
.pin b{font:700 .88em monospace;color:var(--c)}.pin.on{border-color:var(--c);box-shadow:0 0 0 2px #0006}
#toolbar,#zoom,#info,#hint{position:fixed;z-index:2}
#toolbar{top:84px;left:22px}#toolbar select{font-weight:600}#info{top:90px;right:24px;color:var(--dim);font-size:12px}
#zoom{right:21px;bottom:27px;display:grid;gap:5px;text-align:center}#zoom button{padding:0;width:39px;height:39px;font-size:22px}#zoom output{font:12px monospace;color:#b7c8ca;padding:4px 0}

#hint{bottom:30px;left:23px;font-size:12px;line-height:1.9;color:var(--dim)}
#tip{z-index:4;position:fixed;display:none;pointer-events:none;white-space:pre;background:#091217ed;border:1px solid #456067;border-radius:7px;padding:8px 12px;line-height:1.7;font-size:13px}
[hidden]{display:none!important}#mode.active{color:var(--mint);border-color:#477266}
@media(max-width:1050px){#hint,header .muted{display:none}header{padding:0 14px;gap:10px}.pin{padding:4px 5px;gap:4px}}
@media(max-width:730px){header{height:53px}header strong{font-size:17px}header h1{display:none}header a{font-size:12px;padding:3px}.badge{font-size:12px}#view{top:53px}#toolbar{top:65px;left:12px;gap:6px}#info{display:none}#zoom{right:10px;bottom:22px}#toolbar>*{font-size:12px;padding:8px}.pin span{display:none}.pin{padding:4px}#view.close .pin span{display:inline}}
#status{position:fixed;left:50%;top:52%;transform:translate(-50%,-50%);background:#102025;padding:14px;border-radius:10px}
@media(max-width:600px){header strong,.badge{display:none}header h1{display:block;border:none;padding:0}header button{font-size:12px;padding:7px}}
#view.compact .pin:not(.on) span{display:none}

#portals{position:fixed;right:0;top:66px;bottom:0;width:300px;overflow:auto;background:#0e1b20;border-left:1px solid #294047;padding:18px 15px;color:#e3eff1;line-height:1.5}
#portals h2{font-size:17px;margin:0}
#portals h3{font-size:14px;color:#93dfcf;margin:20px 0 4px}
#portals p,#portals small{display:block;color:#a9c1c6;margin:6px 0;font-size:12px;overflow-wrap:anywhere}
.portalHead,.portalRow{display:flex;align-items:center;gap:9px}
.portalHead{padding-bottom:12px}.portalHead button{margin-left:auto;font-size:11px;padding:5px}
.portalRow{width:100%;text-align:left;border:0;border-radius:0;border-top:1px solid #263b42;background:none;padding:10px 0}
.portalRow b{border:1px solid;width:21px;height:21px;line-height:19px;text-align:center;border-radius:50%;flex-shrink:0}
.portalRow.selected{background:#20373c}
.portalRow span{margin-left:auto;font-size:11px;white-space:nowrap;color:#dbbcff}
#portals .portalRow small{font:11px monospace;margin:3px 0 0}
main.islands #view,main.islands #info{right:300px}
main.islands #info{margin-right:18px}
main.islands #zoom{right:310px}
main.islands #hint{display:none}
.pin[data-index]::before{content:attr(data-index);font: bold 12px/18px Arial;text-align:center;background:var(--c);color:#081217;width:18px;border-radius:50%}
@media(max-width:1100px){main.islands #info{display:none}}
@media(max-width:850px),(orientation:portrait){
#portals{top:auto;bottom:0;width:100%;height:25vh;border-top:1px solid #294047;padding:10px 16px}
main.islands #view{right:0;bottom:25vh}
main.islands #zoom{right:10px;bottom:calc(25vh + 8px)}
main.islands #info{display:none}
}
</style><main>
<header><div class="name"><svg width="31" height="31" viewBox="0 0 36 36"><circle cx="18" cy="18" r="16" fill="none" stroke="#90f3ce" stroke-width="2"/><path d="M26 8L21 21 9 28 15 15Z" fill="#90f3ce"/><circle cx="18" cy="18" r="2.4" fill="#102025"/></svg><strong>SlugGPS</strong></div><h1>世界全览</h1><span class="muted"></span><nav><div class="badge"></div><button id="back">返回</button></nav></header>
<div id="view"><canvas></canvas><div id="pins"></div></div>
<div id="toolbar"><select id="loc" aria-label="定位区域"><option value="">全部区域</option></select><button id="mode" class="active">业力门</button><button id="home">全览</button></div>
<div id="info"></div>
<div id="zoom"><button id="plus" aria-label="放大">+</button><output id="level"></output><button id="minus" aria-label="缩小">−</button></div>
<div id="hint">圆圈数字为从该侧出发所需业力　·　R 为特殊锁<br>轻触门标查看双向要求　·　虚线为区内通路</div>

<aside hidden id="portals"></aside><div id="tip"></div>
<div id="status">正在整理世界地图…</div></main>`;
export async function openWorld(map, fetchLocal, palette) {
  const dialog = document.createElement("dialog");
  dialog.style.cssText =
    "padding:0;border:0;max-width:none;max-height:none;width:100%;height:100%;background:#091317";
  const host = document.createElement("div");
  dialog.append(host);
  const root = host.attachShadow({ mode: "open" });
  root.innerHTML = template;
  const $ = (id) => root.getElementById(id);
  root.querySelector(".badge").textContent =
    map.variant === "watcher"
      ? map.name
      : map.name +
        " · " +
        { base: "原版", downpour: "倾盆大雨", watcher: "观望者" }[map.variant];
  const controller = new AbortController(),
    signal = controller.signal;
  dialog.onclose = () => {
    controller.abort();
    dialog.remove();
  };
  dialog.addEventListener("keydown", (e) => e.stopPropagation());
  $("back").onclick = () => dialog.close();
  document.body.append(dialog);
  dialog.showModal();
  try {
    const response = await fetchLocal("/api/maps/" + map.id + "/world", signal);
    const world = await response.json();
    if (signal.aborted) return;
    if (!Object.keys(world.regions).length) throw Error("暂无可绘制的区域");
    render(world, root, $, fetchLocal, signal, palette);
    $("status").hidden = true;
  } catch (error) {
    if (!signal.aborted)
      $("status").textContent = "全览加载失败 · " + error.message;
  }
}

function innerPaths(r) {
  const rooms = {},
    connections = {};
  for (const [id, [x, y, width, height]] of Object.entries(r.rooms))
    rooms[id] = { id, x, y: r.h - y - height, width, height };
  for (const [
    i,
    target,
    [y, x],
    [v, u],
    direction,
    arrival_direction,
  ] of r.links) {
    (connections[i] ??= []).push({
      target,
      exit: [r.h - y, x],
      arrival: [r.h - v, u],
      direction,
      arrival_direction,
    });
  }
  const path = new Path2D();
  for (const points of flatLinks(
    rooms,
    connections,
    (_, point) => point,
  ).values()) {
    points.forEach(([y, x], i) =>
      i ? path.lineTo(x, r.h - y) : path.moveTo(x, r.h - y),
    );
  }
  return path;
}

// Keep adjacent regions close. The lower bands contain timeline and abnormal destinations.
const bands = [
  "LF SH WSKA WPGA WSKD WARD WSSR",
  "SU HI CC WSKB WARF WMPA WSKC",
  "WRRA WRFA WTDB WARG WTDA WBLA WVWB",
  "WRFB WVWA WPTA WARE WARB WARC WARA",
  "WSUR WHIR WDSR WGWR WORA WRSA WAUA",
];

function arrangePortals(R, edges, bounds, portrait) {
  const rows = bands.map((row) => row.split(" ").filter((k) => R[k]));
  const rest = Object.keys(R).filter((k) => !rows.flat().includes(k));
  if (rest.length) rows.push(rest);
  const lines = portrait ? [] : rows;
  if (portrait) {
    const all = rows.flat();
    while (all.length) lines.push(all.splice(0, 3));
  }
  const width = portrait ? 10500 : 20000;
  let y = 0;
  for (const row of lines.filter((row) => row.length)) {
    const sizes = row.map((k) =>
      Math.max(R[k].w + 320, portrait ? 1900 : 2000),
    );
    const gap = Math.max(
      0,
      (width - sizes.reduce((a, b) => a + b, 0)) / row.length,
    );
    let x = 0;
    const h = Math.max(...row.map((k) => R[k].h));
    row.forEach((k, n) => {
      const r = R[k],
        span = sizes[n] + gap;
      r.tx = x + span / 2;
      r.ty = y + h / 2 + (n % 2 ? 110 : -110);
      r.x = r.tx - r.w / 2;
      r.y = r.ty - r.h / 2;
      x += span;
    });
    y += h + (portrait ? 1100 : 1360);
  }
  Object.assign(bounds, { x: 0, y: -850, w: width, h: y + 350 });
  for (const e of edges) {
    e.points = e.local.map(([dx, dy], n) => {
      let r = R[n ? e.b : e.a];
      return [r.x + dx, r.y + dy];
    });
  }
}

function portalPanel(R, edges, panel, select, preview) {
  const labels = {
    rot: "条件",
    echoRipple: "回响·涟漪",
    warp: "裂隙",
    echo: "回响",
    ripple: "涟漪",
    gate: "业力门",
    bad: "异常落点",
    landing: "动态落点",
  };
  const connections = Object.fromEntries(Object.keys(R).map((k) => [k, []]));
  for (const [a, r] of Object.entries(R)) {
    for (const [i, type, b, j, level] of r.portals) {
      if (a === b) continue;
      connections[a].push({ i, type, b, j, level, dir: "→" });
      if (R[b]) connections[b].push({ i: j, type, b: a, j: i, dir: "←" });
    }
  }
  for (const e of edges)
    for (const [a, b] of [
      [e.a, e.b],
      [e.b, e.a],
    ]) {
      connections[a].push({
        i: e.id,
        b,
        type: "gate",
        dir: "↔",
        j: "业力 " + e.karma[a],
      });
    }
  let previous,
    neighbors = new Map();
  function add(parent, tag, text, cls) {
    const el = document.createElement(tag);
    el.textContent = text;
    el.className = cls || "";
    parent.append(el);
    return el;
  }
  return (key, locked) => {
    const signature = key + ":" + locked;
    if (signature === previous) return neighbors;
    previous = signature;
    neighbors = new Map();
    panel.replaceChildren();
    panel.scrollTop = 0;
    if (!key) {
      add(panel, "h2", "传送关系");
      add(
        panel,
        "p",
        "悬停预览，点选区域固定列表。查看单条连接时，悬停或轻触列表项。再次点选区域可放大。",
      );
      for (const [title, desc] of [
        ["↔  固定连接", "同一对房间可双向通行时合并显示。"],
        ["→  回响与涟漪", "需要触发事件或进入涟漪层。"],
        ["◎  动态落点", "候选房间取决于进度和存档，不表示固定通路。"],
      ]) {
        add(panel, "h3", title);
        add(panel, "p", desc);
      }
      return neighbors;
    }
    const r = R[key];
    const head = add(panel, "div", "", "portalHead");
    add(head, "b", key).style.color = r.color;
    add(head, "strong", r.name);
    if (locked) add(head, "button", "取消固定").onclick = () => select("");
    const rows = connections[key];
    const links = rows.filter((v) => R[v.b]);
    for (const v of links) {
      if (
        v.dir === "←" &&
        links.some(
          (u) =>
            u.dir === "→" &&
            u.b === v.b &&
            u.i === v.i &&
            u.j === v.j &&
            u.type === v.type,
        )
      )
        continue;
      const both =
        v.dir === "→" &&
        links.some(
          (u) =>
            u.dir === "←" &&
            u.b === v.b &&
            u.i === v.i &&
            u.j === v.j &&
            u.type === v.type,
        );
      if (!neighbors.has(v.b)) neighbors.set(v.b, neighbors.size + 1);
      const target = R[v.b];
      const line = add(panel, "button", "", "portalRow");
      line.onclick = (e) => {
        if (e.pointerType === "touch" && !line.classList.contains("selected")) {
          panel.querySelector(".selected")?.classList.remove("selected");
          line.classList.add("selected");
          preview({ ...v, a: key });
        } else {
          preview(null);
          select(v.b);
        }
      };
      line.onpointerenter = () => preview({ ...v, a: key });
      line.onpointerleave = (e) => {
        if (e.pointerType !== "touch") preview(null);
      };
      add(line, "b", neighbors.get(v.b)).style.color = target.color;
      const text = add(line, "div", "");
      add(text, "strong", (both ? "↔" : v.dir) + " " + target.name);
      add(
        text,
        "small",
        [v.i || "动态落点", v.j || "动态落点"].join(
          both ? " ↔ " : " " + v.dir + " ",
        ),
      );
      add(line, "span", labels[v.type]);
    }
    if (rows.some((v) => v.type === "rot"))
      add(
        panel,
        "small",
        "腐化区出口通常动态选点。涟漪等级与王子剧情满足条件时，可转往外缘。",
      );
    if (rows.some((v) => v.type === "echoRipple"))
      add(
        panel,
        "small",
        "回响触发涟漪传送，按剧情落在 WAUA_E01、WAUA_B02B 或 WAUA_BATH。",
      );
    if (rows.some((v) => v.type === "ripple"))
      add(panel, "small", "涟漪层通路，需满足游戏内开启条件。");
    const variable = rows.filter((v) => !R[v.b]);
    if (variable.length) {
      const landings = variable.filter((v) => v.type === "landing");
      if (landings.length) {
        add(panel, "h3", "随机传送可能到达的房间");
        add(panel, "p", "传送到这个区域时，游戏会根据进度选择落点，不能直接指定房间。");
        const levels = [...new Set(landings.map((v) => Number(v.level)))].sort((a, b) => a - b);
        for (const level of levels) {
          const rooms = landings.filter((v) => Number(v.level) === level).map((v) => v.i);
          add(panel, "strong", level <= 1 ? "无需提升涟漪等级" : "通常需要涟漪等级达到 " + level);
          add(panel, "p", rooms.join("、"));
        }
      }
      for (const type of ["echo", "ripple", "warp", "bad"]) {
        const group = variable.filter((v) => v.type === type);
        if (!group.length) continue;
        add(panel, "h3", type === "bad" ? "异常传送可能到达的房间" : labels[type]);
        add(panel, "p", group.map((v) => v.i + (v.b ? " → " + (v.j || v.b) : "")).join("、"));
      }
      if (variable.some((v) => v.type === "bad"))
        add(
          panel,
          "small",
          key === "WORA"
            ? "外缘落点受剧情进度影响。"
            : "异常传送可能抵达这里。剩余传送次数耗尽后，普通传送可能失常。",
        );
      if (
        variable.some(
          (v) => !v.b && ["ripple", "warp", "echo"].includes(v.type),
        )
      )
        add(panel, "small", "未指定固定目的地，需在游戏中确认。");
    }
    if (!rows.length) add(panel, "p", "本机数据中未找到可确认的跨区连接。");
    return neighbors;
  };
}

function render(WORLD, root, $, fetchLocal, signal, palette) {
  const { regions: R, edges: E } = WORLD,
    view = $("view"),
    canvas = root.querySelector("canvas"),
    ctx = canvas.getContext("2d"),
    codes = Object.keys(R);
  let W,
    H,
    s,
    x,
    y,
    scale,
    active = "",
    hover = "",
    show = true,
    marks = [],
    frame = 0,
    anim = 0;
  for (const [k, r] of Object.entries(R)) {
    $("loc").add(new Option(k + " · " + r.name, k));
    let el = document.createElement("div");
    el.className = "pin";
    el.style.setProperty("--c", r.color);
    const tag = document.createElement("b"),
      name = document.createElement("span");
    tag.textContent = k;
    name.textContent = r.name;
    el.append(tag, name);
    $("pins").append(el);
    r.el = el;
    r.img = new Image();
    r.inner = innerPaths(r);
    r.rect = new Path2D();
    for (let [a, b, w, h] of Object.values(r.rooms)) r.rect.rect(a, b, w, h);
  }

  const regions = Object.values(R);
  const left = Math.min(...regions.map((r) => r.x)) - 120,
    top =
      Math.min(...regions.map((r) => r.y)) - (WORLD.warps.length ? 580 : 100);
  const bounds = {
    x: left,
    y: top,
    w: Math.max(...regions.map((r) => r.x + r.w)) - left + 120,
    h: Math.max(...regions.map((r) => r.y + r.h)) - top + 180,
  };
  const warps = WORLD.warps;
  const islands = WORLD.islands;
  let locked = "",
    highlight = null;
  const panel = $("portals");
  function lock(k) {
    highlight = null;
    locked = k;
    hover = "";
    $("tip").style.display = "none";
    redraw();
  }
  if (islands) {
    root.querySelector("main").classList.add("islands");
    panel.hidden = false;
    for (const e of E)
      e.local = [e.a, e.b].map((k, n) => {
        const [x, y] = e.points.at(n ? -1 : 0);
        return [x - R[k].x, y - R[k].y];
      });
  }
  const updatePanel = islands
    ? portalPanel(R, E, panel, lock, (v) => {
        highlight = v;
        redraw();
      })
    : null;
  $("info").textContent =
    codes.length +
    " 个区域　·　" +
    (islands ? warps.length + " 条已知房间传送记录" : E.length + " 组业力门") +
    "　·　" +
    regions.reduce((n, r) => n + Object.keys(r.rooms).length, 0) +
    " 间房间";
  if (islands) {
    $("mode").textContent = "传送";
    $("hint").textContent = "";
  }
  let generation = 0;
  async function terrain() {
    const current = ++generation,
      queue = regions.filter((r) => r.image);
    let failures = 0;
    async function worker() {
      while (queue.length && !signal.aborted && current === generation) {
        const r = queue.shift();
        try {
          const url = new URL(r.image, location.href);
          url.searchParams.set("palette", palette.value);
          const svg = await (await fetchLocal(url, signal)).text();
          const shade = (f) =>
            "#" +
            [1, 3, 5]
              .map((i) =>
                Math.round(parseInt(r.color.slice(i, i + 2), 16) * f + 7)
                  .toString(16)
                  .padStart(2, "0"),
              )
              .join("");
          const tinted = svg
            .replaceAll("#53706b", shade(0.88))
            .replaceAll("#233833", shade(0.17))
            .replaceAll("#2c4540", shade(0.34))
            .replaceAll("#315758", shade(0.49))
            .replace(
              "viewBox=",
              'width="' + r.w + '" height="' + r.h + '" viewBox=',
            );
          const image = new Image(),
            src = URL.createObjectURL(
              new Blob([tinted], { type: "image/svg+xml" }),
            );
          try {
            image.src = src;
            await image.decode();
          } finally {
            URL.revokeObjectURL(src);
          }
          if (!signal.aborted && current === generation) {
            r.img = image;
            redraw();
          }
        } catch (error) {
          if (!signal.aborted) {
            failures++;
            console.warn("世界地图底图", r.name, error);
          }
        }
      }
    }
    await Promise.all(Array.from({ length: 3 }, worker));
    if (current === generation && failures)
      $("info").textContent += " · " + failures + " 区仅显示轮廓";
  }
  palette.addEventListener("change", terrain, { signal });
  terrain();
  const offsets = {
    OE: [-400, -430],
    LF: [-200, -610],
    SI: [-150, -640],
    CC: [60, -770],
    UW: [535, -130],
    SS: [1160, 0],
    SH: [-80, -610],
    HI: [-140, -470],
    SU: [-350, -540],
    VS: [870, -260],
    GW: [-180, 500],
    DS: [-200, 515],
    SB: [650, 555],
    SL: [-40, -610],
    MS: [390, -780],
  };
  function redraw() {
    if (!frame) frame = requestAnimationFrame(draw);
  }
  function fit(k = "", ease = true) {
    highlight = null;
    locked = "";
    active = k;
    hover = "";
    $("tip").style.display = "none";
    $("loc").value = k;
    const r = R[k] || bounds,
      z = Math.min((W - 40) / r.w, (H - 106) / r.h);
    let tx = W / 2 - (r.x + r.w / 2) * z,
      ty = H / 2 + 14 - (r.y + r.h / 2) * z;
    cancelAnimationFrame(anim);
    if (!ease) {
      x = tx;
      y = ty;
      s = z;
      redraw();
      return;
    }
    let t = performance.now(),
      sx = x,
      sy = y,
      ss = s;
    function tick(now) {
      let f = 1 - (1 - Math.min(1, (now - t) / 420)) ** 3;
      x = sx + (tx - sx) * f;
      y = sy + (ty - sy) * f;
      s = ss + (z - ss) * f;
      redraw();
      if (f < 1) anim = requestAnimationFrame(tick);
    }
    anim = requestAnimationFrame(tick);
  }
  function resize() {
    W = view.clientWidth;
    H = view.clientHeight;
    if (islands) arrangePortals(R, E, bounds, W < H);
    let ratio = Math.min(devicePixelRatio, 2);
    canvas.width = W * ratio;
    canvas.height = H * ratio;
    canvas.style.width = W + "px";
    canvas.style.height = H + "px";
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    scale = Math.min((W - 52) / bounds.w, (H - 106) / bounds.h);
    fit(active, false);
  }
  function draw() {
    frame = 0;
    let z = s / scale;
    view.classList.toggle("close", z > 2.2);
    $("level").textContent = z.toFixed(1) + "×";
    ctx.clearRect(0, 0, W, H);
    view.classList.toggle("compact", islands && s * 2400 < 127);
    const focus = locked || hover || active;
    const neighbors = updatePanel?.(show ? focus : "", Boolean(locked));

    const screen = ([a, b]) => [a * s + x, b * s + y];
    for (let [k, r] of Object.entries(R)) {
      let X = x + r.x * s,
        Y = y + r.y * s,
        el = r.el;
      const muted =
        islands && show && focus && focus !== k && !neighbors.has(k);
      el.style.opacity = muted ? ".42" : "1";
      if (neighbors?.has(k)) el.dataset.index = neighbors.get(k);
      else delete el.dataset.index;
      el.hidden = true;
      if (X > W || Y > H || X + r.w * s < 0 || Y + r.h * s < 0) continue;

      ctx.save();
      if (muted) ctx.filter = "opacity(30%)";
      ctx.translate(X, Y);
      ctx.scale(s, s);
      ctx.globalAlpha = 1;
      ctx.fillStyle = r.color;
      ctx.globalAlpha *= 0.55;
      ctx.fill(r.rect);
      ctx.globalAlpha = 1;
      if (r.img.naturalWidth) ctx.drawImage(r.img, 0, 0, r.w, r.h);
      ctx.strokeStyle = r.color;
      ctx.lineWidth = Math.max(0.5, 0.65 / s);
      ctx.globalAlpha = s < 0.35 ? 0.64 : 0.28;
      ctx.stroke(r.rect);
      ctx.lineWidth = Math.max(0.95, 0.95 / s);
      ctx.globalAlpha = 0.8;
      ctx.setLineDash(s > 0.36 ? [3 / s, 3 / s] : []);
      ctx.stroke(r.inner);
      ctx.setLineDash([]);
      if (s > 0.8) {
        ctx.textAlign = "center";
        ctx.font = 11 / s + "px monospace";
        for (let [id, [a, b, w, h, poi]] of Object.entries(r.rooms)) {
          let u = a + w / 2,
            v = b + h / 2;
          if (poi === "shelter") {
            ctx.fillStyle = "#ffe1aa";
            ctx.fillRect(u - 3 / s, b + 2 / s, 6 / s, 6 / s);
          }
          if (s * w < 50 && !poi) continue;
          let str = id.replace(k + "_", ""),
            tw = ctx.measureText(str).width;
          ctx.fillStyle = "#08151bd9";
          ctx.fillRect(u - tw / 2 - 3 / s, v - 8 / s, tw + 6 / s, 16 / s);
          ctx.fillStyle = "#fff";
          ctx.fillText(str, u, v + 4 / s);
        }
      }

      ctx.restore();
      let [a, b] = screen([r.tx, r.ty]);

      if (islands || W > 730 || z > 2.2) {
        let [dx, dy] = islands
            ? [0, -r.h / 2 - (W < H ? 530 : 310)]
            : (offsets[k] ?? [0, -r.h / 2 - 140]),
          f = Math.min(s, 0.115);

        let ex = dx * f,
          ey = dy * f;
        if (s < 0.14) {
          ctx.beginPath();
          ctx.moveTo(a + dx * f * 0.45, b + dy * f * 0.45);
          ctx.lineTo(a + ex, b + ey);
          ctx.strokeStyle = r.color;
          ctx.globalAlpha = 0.5;
          ctx.lineWidth = 1;
          ctx.stroke();
          ctx.globalAlpha = 1;
        }
        a += ex;
        b += ey;
      }
      el.hidden = s > 0.48 || a < 0 || b < 0 || a > W || b > H;
      r.pin = [a, b];
      el.style.left = a + "px";
      el.style.top = b + "px";
      el.classList.toggle("on", k === focus);
    }
    for (const e of E) {
      const lit = focus && (e.a === focus || e.b === focus);
      if (!show || islands) continue;
      let pts = e.points.map(screen);
      ctx.beginPath();
      pts.forEach(([a, b], n) => (n ? ctx.lineTo(a, b) : ctx.moveTo(a, b)));
      ctx.lineJoin = "round";
      ctx.strokeStyle = "#071217";
      ctx.lineWidth = 3;
      ctx.stroke();
      ctx.strokeStyle = lit ? "#abffdf" : "#99b7bc";
      ctx.globalAlpha = lit ? 1 : focus ? 0.42 : 0.74;
      ctx.lineWidth = lit ? 2 : 1.25;
      ctx.stroke();
      ctx.globalAlpha = 1;
    }
    marks = [];
    if (show) {
      drawGates(screen);
      drawWarps(screen, focus);
    }
  }
  function drawWarps(screen, focus) {
    function center(k, id) {
      const r = R[k],
        [a, b, w, h] = r.rooms[id];
      return screen([a + w / 2 + r.x, b + h / 2 + r.y]);
    }
    ctx.save();
    if (
      highlight &&
      focus === highlight.a &&
      highlight.type !== "rot" &&
      highlight.i &&
      highlight.j
    ) {
      const { a, b, i, j, type } = highlight;
      const anchor = (code, id) =>
        R[code].rooms[id] ? center(code, id) : screen([R[code].tx, R[code].ty]);
      const [ax, ay] = anchor(a, i),
        [bx, by] = anchor(b, type === "gate" ? i : j);
      const lift = Math.min(72, Math.hypot(bx - ax, by - ay) * 0.18);
      ctx.beginPath();
      ctx.moveTo(ax, ay);
      ctx.quadraticCurveTo(
        (ax + bx) / 2,
        (ay + by) / 2 + (ay + by < H ? lift : -lift),
        bx,
        by,
      );
      ctx.lineWidth = 5;
      ctx.strokeStyle = "#061216";
      ctx.stroke();
      ctx.lineWidth = 2;
      ctx.strokeStyle = "#ffe3a3";
      ctx.setLineDash([6, 4]);
      ctx.stroke();
      ctx.setLineDash([]);
      for (const [x, y] of [
        [ax, ay],
        [bx, by],
      ]) {
        ctx.beginPath();
        ctx.arc(x, y, 7, 0, Math.PI * 2);
        ctx.stroke();
      }
    }
    if (islands)
      for (const [a, r] of Object.entries(R)) {
        for (const [i, type, b, j] of r.portals) {
          if (a !== focus && b !== focus) continue;
          if (
            s < 0.09 &&
            (type === "landing" || type === "bad") &&
            r.portals.length > 3
          )
            continue;
          if (!focus || !r.rooms[i]) continue;
          const [x, y] = center(a, i);
          const kind = {
            rot: "条件传送",
            echoRipple: "回响·涟漪",
            echo: "回响",
            ripple: "涟漪",
            warp: "裂隙",
            bad: "异常落点",
            landing: "动态落点",
          }[type];
          ctx.fillStyle =
            type === "echo"
              ? "#ffe49b"
              : type === "warp"
                ? "#eac0ff"
                : "#8de9dd";
          ctx.beginPath();
          ctx.arc(x, y, 4, 0, 2 * Math.PI);
          ctx.fill();
          marks.push({
            x,
            y,
            radius: 5,
            k: a,
            label: kind + " · " + i + (b ? " → " + (j || b + " 动态落点") : ""),
          });
        }
      }
    ctx.restore();
  }
  function gateText({ e, k }) {
    const row = (a, b) =>
      R[a].name +
      " → " +
      R[b].name +
      "　" +
      (e.karma[a] === "R" ? "特殊锁 R" : "业力 " + e.karma[a]);
    let j = k === e.a ? e.b : e.a;
    return [
      e.id,
      row(k, j),
      row(j, k),
      ...(e.id.includes("OE") ? ["外层空间通行另受解锁条件限制"] : []),
    ].join("\n");
  }
  function showTip(e, label) {
    const tip = $("tip");
    tip.style.display = "block";
    tip.textContent = label;
    tip.style.left =
      Math.max(4, Math.min(W - tip.offsetWidth - 8, e.clientX + 14)) + "px";
    tip.style.top =
      Math.min(innerHeight - tip.offsetHeight - 8, e.clientY + 12) + "px";
  }
  function drawGates(screen) {
    const small = s < 0.061,
      radius = small ? 3 : s < 0.14 ? 8 : 10;
    const boxes = Object.values(R)
      .filter((r) => !r.el.hidden)
      .map(({ el }) => [
        parseFloat(el.style.left),
        parseFloat(el.style.top),
        el.offsetWidth / 2,
        el.offsetHeight / 2,
      ]);
    ctx.save();
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.font = "bold " + (radius + 3) + "px Segoe UI";
    for (const e of E)
      for (const k of [e.a, e.b]) {
        const [a, b] = screen(k === e.a ? e.points[0] : e.points.at(-1));
        if (a < -20 || a > W + 20 || b < -20 || b > H + 20) continue;
        let x = a,
          y = b;
        search: for (let d = 0; d <= 60; d += radius + 2)
          for (let i = 0; i < 12; i++) {
            let u = a + d * Math.cos((i * Math.PI) / 6),
              v = b + d * Math.sin((i * Math.PI) / 6);
            if (
              boxes.some(
                ([p, q, w, h]) =>
                  Math.abs(u - p) < w + radius + 1 &&
                  Math.abs(v - q) < h + radius + 1,
              )
            )
              continue;
            if (
              marks.some((m) => Math.hypot(u - m.x, v - m.y) < 2 * radius + 1)
            )
              continue;
            x = u;
            y = v;
            break search;
          }
        marks.push({ e, k, x, y, radius });
        ctx.strokeStyle = R[k].color;
        ctx.lineWidth = 1.3;
        if (x !== a || y !== b) {
          ctx.beginPath();
          ctx.moveTo(a, b);
          ctx.lineTo(x, y);
          ctx.stroke();
        }
        ctx.fillStyle = "#071217";
        ctx.beginPath();
        ctx.arc(x, y, radius, 0, 2 * Math.PI);
        ctx.fill();
        ctx.stroke();
        if (!small) {
          ctx.fillStyle = "#fff4d7";
          ctx.fillText(e.karma[k], x, y + 0.5);
        }
      }
    ctx.restore();
  }
  function zoom(f, a = W / 2, b = H / 2) {
    cancelAnimationFrame(anim);
    let t = Math.min(6, Math.max(scale * 0.7, s * f));
    x = a - ((a - x) * t) / s;
    y = b - ((b - y) * t) / s;
    s = t;
    redraw();
  }
  function hit(a, b) {
    let u = (a - x) / s,
      v = (b - y) / s;
    for (let m of marks)
      if (Math.hypot(a - m.x, b - m.y) < m.radius + 4)
        return [m.k, m.label ?? gateText(m), null, true];

    for (const k of codes) {
      const { el, pin } = R[k];
      if (
        !el.hidden &&
        pin &&
        Math.abs(a - pin[0]) <= el.offsetWidth / 2 &&
        Math.abs(b - pin[1]) <= el.offsetHeight / 2
      )
        return [k, R[k].name];
    }
    // Inside a region footprint, prefer actual rooms, then the closest room
    // across overlapping region bounds. Keep gap hovers free of room tooltips.
    let nearest = "",
      distance = Infinity;
    for (let k of codes) {
      let r = R[k],
        dx = u - r.x,
        dy = v - r.y;
      if (dx < 0 || dy < 0 || dx > r.w || dy > r.h) continue;
      for (let [id, [a, b, w, h]] of Object.entries(r.rooms)) {
        const d =
          Math.max(a - dx, dx - a - w, 0) ** 2 +
          Math.max(b - dy, dy - b - h, 0) ** 2;
        if (!d) return [k, r.name + " · " + id, id];
        if (d < distance) {
          nearest = k;
          distance = d;
        }
      }
    }
    return nearest ? [nearest, R[nearest].name] : ["", ""];
  }
  function pointer(e) {
    return [e.clientX, e.clientY - view.offsetTop];
  }
  let touches = new Map(),
    drag = false,
    origin;
  view.onpointerdown = (e) => {
    cancelAnimationFrame(anim);
    view.setPointerCapture(e.pointerId);
    touches.set(e.pointerId, pointer(e));
    origin = pointer(e);
    drag = touches.size > 1;
    $("tip").style.display = "none";
  };
  view.onpointermove = (e) => {
    let [a, b] = pointer(e),
      q = touches.get(e.pointerId);
    if (q) {
      if (Math.hypot(a - origin[0], b - origin[1]) > 4) drag = true;
      if (touches.size === 2) {
        let [i, j] = [...touches.entries()].find(
          ([id]) => id !== e.pointerId,
        )[1];
        zoom(
          Math.hypot(a - i, b - j) /
            Math.max(1, Math.hypot(q[0] - i, q[1] - j)),
          i,
          j,
        );
      } else {
        x += a - q[0];
        y += b - q[1];
      }
      touches.set(e.pointerId, [a, b]);
      redraw();
      return;
    }
    let [k, label] = hit(a, b);
    if (k !== hover) {
      hover = k;
      redraw();
    }
    view.style.cursor = k ? "pointer" : "grab";
    if (label && label !== R[k]?.name) showTip(e, label);
    else $("tip").style.display = "none";
  };
  view.onpointerup = (e) => {
    touches.delete(e.pointerId);
    if (drag) return;
    let [k, label, id, gate] = hit(...pointer(e));
    if (!k) {
      lock("");
      return;
    }
    if (islands && show && s < 0.36 && locked !== k) {
      lock(k);
      return;
    }
    if (gate) {
      showTip(e, label);
      return;
    }
    if (id && s > 0.36) {
      let r = R[k],
        [a, b, w, h] = r.rooms[id];
      active = k;
      $("loc").value = k;
      let t = Math.min(5, (W - 100) / w, (H - 200) / h);
      s = t;
      x = W / 2 - (r.x + a + w / 2) * s;
      y = H / 2 - (r.y + b + h / 2) * s;
      redraw();
    } else fit(k);
  };
  view.onpointercancel = (e) => {
    touches.delete(e.pointerId);
    drag = true;
  };
  view.onpointerleave = (e) => {
    if (e.pointerType === "touch") return;
    hover = "";
    $("tip").style.display = "none";
    redraw();
  };
  view.onwheel = (e) => {
    e.preventDefault();
    $("tip").style.display = "none";
    zoom(Math.exp(-e.deltaY * 0.0018), ...pointer(e));
  };
  $("plus").onclick = () => zoom(1.55);
  $("minus").onclick = () => zoom(1 / 1.55);
  $("home").onclick = () => fit();
  $("loc").onchange = () => fit($("loc").value);
  $("mode").onclick = () => {
    $("tip").style.display = "none";
    show = !show;
    if (islands) {
      panel.hidden = !show;
      locked = "";
      root.querySelector("main").classList.toggle("islands", show);
      resize();
    }
    $("mode").classList.toggle("active", show);
    redraw();
  };

  window.addEventListener("resize", resize, { signal });
  signal.addEventListener("abort", () => {
    cancelAnimationFrame(frame);
    cancelAnimationFrame(anim);
  });
  resize();
}
