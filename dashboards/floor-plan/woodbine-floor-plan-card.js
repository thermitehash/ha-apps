/*
 * Woodbine floor plan card
 * Shows where tracked devices are right now on a simplified plan of each floor.
 *
 * Today: room level. Each Bermuda "<device> Area" sensor puts a marker in the
 * room for its Home Assistant area. Later: if a sensor (or the entity named in
 * `position`) has numeric x / y / z attributes in feet, the marker is drawn at
 * that exact spot instead, in the same feet coordinates as the `floors:`
 * geometry (x along the front, y toward the back, z above the main floor).
 *
 * No build step, no dependencies. Follows the Home Assistant theme (light/dark).
 */
const VERSION = "0.1.5";

// ---------- Geometry comes from the card config (`floors:`), never from this file,
// so a house layout stays inside Home Assistant (behind its login) and out of
// public code. Units are feet. See README.md for the format.

// Owner colours: checked for contrast against white icons and both theme backgrounds.
const PALETTE = ["#2a78d6", "#c2410c", "#7c3aed", "#0f8a5f", "#be185d", "#a16207", "#0e7490", "#4d5bce"];

const KIND_ICONS = {
  phone: "mdi:cellphone",
  "work phone": "mdi:briefcase",
  watch: "mdi:watch-variant",
  tablet: "mdi:tablet",
  car: "mdi:car",
  "trash can": "mdi:trash-can-outline",
  recycling: "mdi:recycle",
  tag: "mdi:tag",
};

// Which device tops a person's stack in a room: the presence priority
// (same as Phone Pairing's room_priority): a worn watch, then personal phone,
// work phone, tablet. A watch that hasn't moved (not worn) drops below those.
const STACK_ORDER = ["worn watch", "phone", "work phone", "tablet", "watch"];

const AWAY_STATES = new Set(["unknown", "unavailable", "not_home", "away", "", "none"]);

function normalizeFloors(floors) {
  if (!Array.isArray(floors) || !floors.length) throw new Error("woodbine-floor-plan-card: `floors` is required (see README)");
  return floors.map((f, i) => ({
    id: f.id || `floor${i}`,
    name: f.name || f.id || `Floor ${i + 1}`,
    zMin: typeof f.z_min === "number" ? f.z_min : -Infinity,
    outline: f.outline || null,
    stairs: f.stairs || null,
    rooms: (f.rooms || []).map((r) => ({
      name: r.name || "",
      area: r.area || null,
      r: r.rect || null,
      poly: r.poly || null,
      box: r.marker_rect || null,
      open: r.style === "open",
      porch: r.style === "porch",
      solid: r.style === "solid",
      closet: r.style === "closet",
      labelAt: r.label_at || null,
      label: r.label,
      nav: r.navigation_path || null,
    })).filter((r) => r.r || r.poly),
  }));
}

function viewFor(floors) {
  const xs = [];
  const ys = [];
  for (const f of floors) {
    const polys = [...(f.outline ? [f.outline] : []), ...f.rooms.map((r) => r.poly || rectPoly(r.r))];
    for (const p of polys) for (const [x, y] of p) { xs.push(x); ys.push(y); }
  }
  const pad = 1.5;
  return { x0: Math.min(...xs) - pad, y0: Math.min(...ys) - pad, x1: Math.max(...xs) + pad, y1: Math.max(...ys) + pad };
}

function rectPoly(r) {
  return [[r[0], r[1]], [r[2], r[1]], [r[2], r[3]], [r[0], r[3]]];
}
// Ray casting: is the point (feet) inside the polygon?
function inPoly([x, y], poly) {
  let inside = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i];
    const [xj, yj] = poly[j];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

// Area id -> where its area card lives, from the given dashboards' configs: the
// card's own tap target when it has one, otherwise the view the card is on.
function areaTargets(dashboards) {
  const out = {};
  for (const { url, config } of dashboards) {
    (config && Array.isArray(config.views) ? config.views : []).forEach((view, vi) => {
      const viewPath = `/${url}/${view.path || vi}`;
      const walk = (o) => {
        if (Array.isArray(o)) { o.forEach(walk); return; }
        if (!o || typeof o !== "object") return;
        if (o.type === "area" && o.area && !out[o.area]) {
          const tap = o.tap_action && o.tap_action.action === "navigate" ? o.tap_action.navigation_path : null;
          out[o.area] = tap || o.navigation_path || viewPath;
        }
        for (const v of Object.values(o)) if (v && typeof v === "object") walk(v);
      };
      walk(view);
    });
  }
  return out;
}

function bbox(poly) {
  const xs = poly.map((p) => p[0]);
  const ys = poly.map((p) => p[1]);
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}
// Largest rectangle to place markers in: the rect itself, or for a polygon its biggest box.
function placeBox(room) {
  if (room.box) return room.box;
  if (room.r) return room.r;
  return bbox(room.poly);
}
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function relTime(iso) {
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} d ago`;
}

// HA label colours are theme names ("deep-orange") or hex values.
function cssColor(c) {
  const v = String(c).trim();
  if (/^#|^rgb|^hsl|^var\(/i.test(v)) return v;
  return `var(--${v}-color, ${v})`;
}

// Fallback only: the owner from "Name's …" when the device has no owner label.
function ownerOf(name) {
  const m = String(name).match(/^(.+?)[’']s\b/);
  return m ? m[1].trim() : null;
}

function guessKind(name) {
  const n = String(name).toLowerCase();
  if (n.includes("watch")) return "watch";
  if (n.includes("ipad") || n.includes("tablet")) return "tablet";
  if (n.includes("work") && (n.includes("phone") || n.includes("iphone"))) return "work phone";
  if (n.includes("phone")) return "phone";
  if (n.includes("ibeacon") || n.includes("car")) return "car";
  if (n.includes("recycl")) return "recycling";
  if (n.includes("trash")) return "trash can";
  return "tag";
}

class WoodbineFloorPlanCard extends HTMLElement {
  static getStubConfig() {
    return {
      layout: "stacked",
      floors: [{ id: "main", name: "Main floor", outline: [[0, 0], [30, 0], [30, 20], [0, 20]], rooms: [{ name: "Living room", rect: [0, 0, 30, 20] }] }],
    };
  }

  setConfig(config) {
    this._config = {
      title: "Where devices are",
      layout: "stacked", // stacked | tabs
      show_list: true,
      still_after: 15, // minutes without moving before a marker gets the "still" ring; 0 turns it off
      move_threshold: 8, // shift in median Bermuda distance (its unit, ft here) that counts as moving within a room
      stack: true, // one marker per person per room, with a count, instead of one per device
      settle: 10, // minutes: a marker shows the room the device spent the most of this window in, so it doesn't flicker; 0 = live
      hold_action: true, // long-press a room to open the view with that area's area card (or the room's navigation_path)
      // area_dashboards: [url_path, ...] limits where area cards are looked for; default: every dashboard
      ...config,
    };
    this._floors = normalizeFloors(config.floors);
    const v = viewFor(this._floors);
    this._view = v;
    this._W = v.x1 - v.x0;
    this._H = v.y1 - v.y0;
    // floors are listed top to bottom; z_min picks the floor for x/y/z positions
    this._byZ = [...this._floors].sort((a, b) => b.zMin - a.zMin);
    const def = this._floors.find((f) => f.id === config.default_floor);
    this._tab = (def || this._floors[Math.floor((this._floors.length - 1) / 2)]).id;
    this._rendered = "";
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    if (this._hass) this._render();
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) { this._loadLabels(); this._areaNav = null; }
    this._render();
  }

  getCardSize() {
    return this._config && this._config.layout === "tabs" ? 7 : 16;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6 };
  }

  async _loadLabels() {
    try {
      const labels = await this._hass.callWS({ type: "config/label_registry/list" });
      this._labels = Object.fromEntries(labels.map((l) => [l.label_id, l.name]));
      // Phone Pairing owner labels: "Owner: <name>", tagged "[phone-pairing owner <person>]"
      // in the description; the label's colour is the person's colour.
      this._ownerLabels = {};
      for (const l of labels) {
        const tagged = /\[phone-pairing owner [^\]\s]+\]/.test(String(l.description || ""));
        const m = String(l.name || "").match(/^Owner:\s*(.+)$/i);
        if (tagged || m) {
          this._ownerLabels[l.label_id] = { name: (m ? m[1] : l.name).trim(), color: l.color || null };
        }
      }
      this._rendered = "";
      this._render();
    } catch (e) {
      this._labels = {};
    }
    this._loadLinkedLabels();
  }

  // Bermuda makes its own device for each tracked phone, watch or tablet, so the
  // owner and kind labels (set on the Private BLE Device device by Phone Pairing)
  // are not on the device of the Bermuda area sensor. Both devices carry the same
  // ["private_ble_device", <id>] identifier: borrow labels across that link.
  // The device registry list is admin-only; without it, nothing is borrowed.
  async _loadLinkedLabels() {
    try {
      const devices = await this._hass.callWS({ type: "config/device_registry/list" });
      const byIdent = {};
      for (const d of devices) {
        for (const i of d.identifiers || []) {
          const k = JSON.stringify(i);
          (byIdent[k] = byIdent[k] || []).push(d);
        }
      }
      const linked = {};
      for (const group of Object.values(byIdent)) {
        if (group.length < 2) continue;
        for (const d of group) {
          const extra = linked[d.id] || (linked[d.id] = new Set());
          for (const o of group) if (o.id !== d.id) for (const l of o.labels || []) extra.add(l);
        }
      }
      this._linked = Object.fromEntries(Object.entries(linked).map(([k, v]) => [k, [...v]]));
      this._rendered = "";
      this._render();
    } catch (e) {
      this._linked = {};
    }
  }

  // Label ids for an entity: its own, its device's, then labels borrowed from a linked device.
  _labelIds(entityId) {
    const hass = this._hass;
    const ent = hass.entities && hass.entities[entityId];
    const dev = ent && ent.device_id && hass.devices && hass.devices[ent.device_id];
    const linked = (dev && this._linked && this._linked[dev.id]) || [];
    return [...((dev && dev.labels) || []), ...((ent && ent.labels) || []), ...linked];
  }

  // ---------- Data
  _trackedEntities() {
    const hass = this._hass;
    const cfg = this._config;
    let ids;
    if (Array.isArray(cfg.entities) && cfg.entities.length) {
      ids = cfg.entities.map((e) => (typeof e === "string" ? { entity: e } : e));
    } else {
      const reg = hass.entities || {};
      ids = Object.keys(hass.states)
        .filter((id) => id.startsWith("sensor.") && id.endsWith("_area"))
        .filter((id) => (reg[id] ? reg[id].platform === "bermuda" : false))
        .map((id) => ({ entity: id }));
    }
    const exclude = new Set(cfg.exclude || []);
    return ids.filter((e) => hass.states[e.entity] && !exclude.has(e.entity));
  }

  _areaIdForState(stateObj) {
    const hass = this._hass;
    const a = stateObj.attributes || {};
    if (a.area_id && hass.areas && hass.areas[a.area_id]) return a.area_id;
    const name = String(stateObj.state).trim().toLowerCase();
    for (const [id, area] of Object.entries(hass.areas || {})) {
      if (String(area.name).trim().toLowerCase() === name) return id;
    }
    return null;
  }

  _roomIndex() {
    const idx = {};
    for (const f of this._floors) {
      for (const room of f.rooms) {
        const areaId = room.area;
        if (areaId && !idx[areaId]) idx[areaId] = { floor: f.id, room };
      }
    }
    return idx;
  }

  _devices() {
    const hass = this._hass;
    const reg = hass.entities || {};
    const owners = this._config.colors || {};
    const roomIdx = this._roomIndex();
    const ownerColors = {};
    let next = 0;
    const out = [];
    const list = this._trackedEntities();
    // stable colours: sort owners by name
    const ownerFor = (e, name) => {
      if (e.owner) return { name: e.owner };
      return this._ownerFromLabels(e.entity) || (ownerOf(name) ? { name: ownerOf(name) } : null);
    };
    const found = list.map((e) => ownerFor(e, e.name || this._deviceName(e.entity, hass.states[e.entity]))).filter(Boolean);
    const labelColor = {};
    for (const o of found) if (o.color && !labelColor[o.name]) labelColor[o.name] = cssColor(o.color);
    const ownerNames = [...new Set(found.map((o) => o.name))].sort();
    // config colours > Phone Pairing label colour > palette (alphabetical, stable)
    for (const o of ownerNames) ownerColors[o] = owners[o] || labelColor[o] || PALETTE[next++ % PALETTE.length];

    for (const e of list) {
      const st = hass.states[e.entity];
      const name = e.name || this._deviceName(e.entity, st);
      const o = ownerFor(e, name);
      const owner = o ? o.name : null;
      const kind = (e.kind || this._kindFromLabels(e.entity) || guessKind(name)).toLowerCase();
      const icon = e.icon || KIND_ICONS[kind] || "mdi:map-marker";
      const color = e.color || (owner ? ownerColors[owner] : "#6b7280");
      const pos = this._position(e, st);
      const d = { entity: e.entity, name, owner, kind, icon, color, state: st, changed: st.last_changed };
      if (pos) {
        d.floor = pos.floor;
        d.xy = [pos.x, pos.y];
        d.where = st.state;
      } else if (AWAY_STATES.has(String(st.state).toLowerCase())) {
        d.away = true;
        d.where = st.state === "not_home" || String(st.state).toLowerCase() === "away" ? "Away" : "Not seen";
      } else {
        const settled = this._settled && this._settled[e.entity];
        const shown = settled && settled !== st.state ? { state: settled, attributes: {} } : st;
        const areaId = this._areaIdForState(shown);
        const hit = areaId && roomIdx[areaId];
        d.where = shown.state;
        if (hit) {
          d.floor = hit.floor;
          d.room = hit.room;
        } else {
          d.elsewhere = true;
        }
      }
      out.push(d);
    }
    out.sort((a, b) => (a.owner || "~").localeCompare(b.owner || "~") || a.name.localeCompare(b.name));
    return out;
  }

  _deviceName(entityId, st) {
    const hass = this._hass;
    const ent = hass.entities && hass.entities[entityId];
    const dev = ent && ent.device_id && hass.devices && hass.devices[ent.device_id];
    if (dev) return dev.name_by_user || dev.name;
    return String(st.attributes.friendly_name || entityId).replace(/\s+Area$/i, "");
  }

  _ownerFromLabels(entityId) {
    if (!this._ownerLabels) return null;
    for (const id of this._labelIds(entityId)) {
      if (this._ownerLabels[id]) return this._ownerLabels[id];
    }
    return null;
  }

  _kindFromLabels(entityId) {
    if (!this._labels) return null;
    for (const id of this._labelIds(entityId)) {
      const n = String(this._labels[id] || "").toLowerCase();
      if (KIND_ICONS[n]) return n;
    }
    return null;
  }

  _position(e, st) {
    let src = st;
    if (e.position) src = this._hass.states[e.position];
    if (!src) return null;
    const { x, y, z } = src.attributes || {};
    if (typeof x !== "number" || typeof y !== "number") return null;
    const zz = typeof z === "number" ? z : 0;
    const floor = this._byZ.find((f) => zz >= f.zMin) || this._byZ[this._byZ.length - 1];
    return { x, y, floor: floor.id };
  }

  // ---------- Layout of markers inside a room
  // Spacing is set in screen pixels (markers are a fixed 26 px), converted to
  // feet with the plan's rendered scale, so markers never touch on a phone.
  _slots(room, n) {
    const [x0, y0, x1, y1] = placeBox(room);
    const ppf = this._ppf || 5; // px per foot, measured after each render
    const pad = Math.max(1.2, 17 / ppf); // half a marker plus its ring
    const w = Math.max(0, x1 - x0 - 2 * pad);
    const h = Math.max(0, y1 - y0 - 2 * pad - 2.2); // leave room for the label
    let step, cols, rows;
    for (const px of [44, 38, 34]) { // roomy first, tighter only if needed
      step = Math.max(5.6, px / ppf);
      cols = Math.max(1, Math.floor(w / step) + 1);
      rows = Math.max(1, Math.floor(h / step) + 1);
      if (cols * rows >= n) break;
    }
    const cap = cols * rows;
    const overflowing = n > cap;
    const shown = overflowing ? cap - 1 : n;
    const total = shown + (overflowing ? 1 : 0);
    const aspect = w / Math.max(h, 1);
    const c = Math.max(1, Math.min(cols, total, Math.ceil(Math.sqrt(total * aspect))));
    const r = Math.ceil(total / c);
    const cx = (x0 + x1) / 2;
    const cy = (y0 + y1 + 2.2) / 2; // middle of the band above the label
    const out = [];
    for (let i = 0; i < total; i++) {
      const row = Math.floor(i / c);
      const inRow = Math.min(c, total - row * c);
      const col = i % c;
      out.push([cx + (col - (inRow - 1) / 2) * step, cy + ((r - 1) / 2 - row) * step]);
    }
    return { pos: out, shown, overflow: n - shown };
  }

  // ---------- Render
  _render() {
    if (!this._hass || !this._config || !this.shadowRoot) return;
    const devices = this._devices();
    this._refreshSwing(devices);
    const sig = JSON.stringify([this._tab, this._open || null, devices.map((d) => [d.entity, d.where, d.floor, d.room && d.room.name, d.xy, d.icon, d.color, this._isStill(d)])]);
    if (sig === this._rendered) { this._patchDetails(devices); return; }
    this._rendered = sig;

    const cfg = this._config;
    const floors = this._floors;
    const counts = Object.fromEntries(floors.map((f) => [f.id, devices.filter((d) => d.floor === f.id).length]));
    const shownFloors = cfg.layout === "tabs" ? floors.filter((f) => f.id === this._tab) : floors;

    const tabs = cfg.layout === "tabs"
      ? `<div class="tabs" role="tablist">${floors.map((f) => `<button role="tab" aria-selected="${f.id === this._tab}" data-tab="${f.id}">${esc(f.name)}${counts[f.id] ? ` <span class="count">${counts[f.id]}</span>` : ""}</button>`).join("")}</div>`
      : "";

    const floorsHtml = shownFloors.map((f) => this._floorHtml(f, devices.filter((d) => d.floor === f.id), cfg.layout !== "tabs")).join("");
    const off = devices.filter((d) => d.away || d.elsewhere);
    const offHtml = off.length
      ? `<div class="off"><div class="off-title">Not on the plan</div>${off.map((d) => this._rowHtml(d)).join("")}</div>`
      : "";
    const list = cfg.show_list
      ? `<div class="list">${devices.filter((d) => d.floor).map((d) => this._rowHtml(d)).join("")}</div>`
      : "";
    const empty = devices.length ? "" : `<div class="empty">No Bermuda area sensors found.</div>`;

    this.shadowRoot.innerHTML = `
      <style>${STYLE}</style>
      <ha-card>
        ${cfg.title ? `<div class="header">${esc(cfg.title)}</div>` : ""}
        ${tabs}
        ${floorsHtml}
        ${list}
        ${offHtml}
        ${empty}
      </ha-card>`;

    this._measure();
    this._patchDetails(devices);

    this.shadowRoot.querySelectorAll("[data-tab]").forEach((b) =>
      b.addEventListener("click", () => { this._tab = b.dataset.tab; this._rendered = ""; this._render(); }));
    // A stack opens (fans out) on click; any other click closes it again.
    this.shadowRoot.querySelectorAll("[data-stack]").forEach((el) =>
      el.addEventListener("click", (ev) => { ev.stopPropagation(); this._setOpen(el.dataset.stack); }));
    this.shadowRoot.querySelectorAll("[data-entity]").forEach((el) =>
      el.addEventListener("click", (ev) => {
        if (el.dataset.stack) return;
        ev.stopPropagation();
        if (!el.classList.contains("fan")) this._setOpen(null); // a fanned-out device keeps its stack open
        this._moreInfo(el.dataset.entity);
      }));
    const card = this.shadowRoot.querySelector("ha-card");
    if (card) card.addEventListener("click", () => this._setOpen(null));
    if (this._config.hold_action !== false) this.shadowRoot.querySelectorAll(".plan").forEach((el) => this._bindHold(el));
  }

  // ---------- Long press on a room: go to its area card
  _bindHold(plan) {
    let timer = null;
    let start = null;
    const cancel = () => { clearTimeout(timer); timer = null; plan.querySelectorAll(".room.press").forEach((r) => r.classList.remove("press")); };
    plan.addEventListener("pointerdown", (ev) => {
      if (ev.button !== 0) return;
      cancel();
      start = [ev.clientX, ev.clientY];
      const hit = this._roomAt(plan, ev.clientX, ev.clientY);
      if (!hit) return;
      // on window, so a release still cancels if a state update redraws the plan mid-press
      for (const t of ["pointerup", "pointercancel"]) window.addEventListener(t, cancel, { once: true, capture: true });
      const poly = plan.querySelector(`polygon[data-room="${hit.index}"]`);
      timer = setTimeout(() => {
        timer = null;
        if (poly) poly.classList.remove("press");
        this._held = Date.now(); // swallow the click that follows the release
        this._openRoom(hit.room);
      }, 500);
      // show the press only after a moment, so ordinary taps don't flash
      setTimeout(() => { if (timer && poly) poly.classList.add("press"); }, 150);
    });
    plan.addEventListener("pointermove", (ev) => {
      if (timer && start && Math.hypot(ev.clientX - start[0], ev.clientY - start[1]) > 10) cancel();
    });
    plan.addEventListener("pointerleave", cancel);
    plan.addEventListener("click", (ev) => {
      if (this._held && Date.now() - this._held < 800) { ev.stopPropagation(); ev.preventDefault(); this._held = 0; }
    }, true);
    plan.addEventListener("contextmenu", (ev) => { if (timer || this._held) ev.preventDefault(); });
  }

  _roomAt(plan, cx, cy) {
    const f = this._floors.find((x) => x.id === plan.dataset.floor);
    const b = plan.getBoundingClientRect();
    if (!f || !b.width) return null;
    const k = b.width / this._W;
    const pt = [this._view.x0 + (cx - b.left) / k, this._view.y1 - (cy - b.top) / k];
    // the last room drawn is on top, so search from the end
    for (let i = f.rooms.length - 1; i >= 0; i--) {
      const room = f.rooms[i];
      if (inPoly(pt, room.poly || rectPoly(room.r))) return { room, index: `${f.id}|${i}` };
    }
    return null;
  }

  async _openRoom(room) {
    let path = room.nav;
    if (!path && room.area) path = (await this._areaTargets())[room.area];
    const name = this._roomLabel(room) || "This room";
    if (!path) { this._toast(`${name} has no area card`); return; }
    this.dispatchEvent(new CustomEvent("haptic", { detail: "medium", bubbles: true, composed: true }));
    history.pushState(null, "", path);
    window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
  }

  // Area cards are looked up once per page load. Reading dashboard configs other
  // than the current one needs an admin user; if that fails the card stays quiet.
  async _areaTargets() {
    if (this._areaNav) return this._areaNav;
    const want = this._config.area_dashboards;
    let urls = Array.isArray(want) ? want : null;
    if (!urls) {
      try {
        const list = await this._hass.callWS({ type: "lovelace/dashboards/list" });
        urls = list.filter((d) => d.mode !== "yaml").map((d) => d.url_path);
      } catch (e) { urls = []; }
    }
    const dashboards = [];
    for (const url of urls) {
      try { dashboards.push({ url, config: await this._hass.callWS({ type: "lovelace/config", url_path: url }) }); } catch (e) { /* skip */ }
    }
    this._areaNav = areaTargets(dashboards);
    return this._areaNav;
  }

  _toast(message) {
    this.dispatchEvent(new CustomEvent("hass-notification", { detail: { message }, bubbles: true, composed: true }));
  }

  // Plan scale in px per foot; when it changes (first paint, rotation, resize)
  // lay the markers out again.
  _measure() {
    const plan = this.shadowRoot.querySelector(".plan");
    const ppf = plan && plan.clientWidth ? plan.clientWidth / this._W : 0;
    if (ppf && (!this._ppf || Math.abs(ppf - this._ppf) / this._ppf > 0.05)) {
      this._ppf = ppf;
      this._rendered = "";
      requestAnimationFrame(() => this._render());
    }
  }

  _setOpen(key) {
    const next = key && key !== this._open ? key : null;
    if (next === (this._open || null)) return;
    this._open = next;
    this._rendered = "";
    this._render();
  }

  _floorHtml(f, devs, heading) {
    const byRoom = new Map();
    const free = [];
    for (const d of devs) {
      if (d.xy) free.push(d);
      else {
        if (!byRoom.has(d.room)) byRoom.set(d.room, []);
        byRoom.get(d.room).push(d);
      }
    }
    const occupied = new Set(byRoom.keys());
    const roomSvg = f.rooms.map((room) => {
      const poly = room.poly || rectPoly(room.r);
      const cls = ["room", room.open ? "open" : "", room.porch ? "porch" : "", room.solid ? "solid" : "", room.closet ? "closet" : "", occupied.has(room) ? "occ" : ""].join(" ");
      const [x0, y0, x1] = placeBox(room);
      const text = this._roomLabel(room);
      const [lx, ly] = room.labelAt || [(x0 + x1) / 2, y0 + 0.9];
      // shrink the label to fit narrow rooms (average glyph is about 0.56 em wide)
      const size = Math.min(1.7, (x1 - x0 - 0.6) / (Math.max(1, String(text).length) * 0.56));
      const label = room.label === false || !text ? "" :
        `<text class="label" style="font-size:${size.toFixed(2)}px" x="${this._sx(lx).toFixed(2)}" y="${this._sy(ly).toFixed(2)}">${esc(text)}</text>`;
      const fill = room.open ? ` style="fill:url(#hatch-${f.id})"` : "";
      return `<polygon class="${cls}"${fill} data-room="${esc(f.id)}|${f.rooms.indexOf(room)}" points="${this._pts(poly)}"/>${label}`;
    }).join("");
    const st = f.stairs;
    let stairs = "";
    if (st) {
      const n = 7;
      const lines = [];
      for (let i = 1; i < n; i++) {
        const y = st[1] + ((st[3] - st[1]) * i) / n;
        lines.push(`<line x1="${this._sx(st[0])}" x2="${this._sx(st[2])}" y1="${this._sy(y)}" y2="${this._sy(y)}"/>`);
      }
      stairs = `<g class="stairs"><rect x="${this._sx(st[0])}" y="${this._sy(st[3])}" width="${st[2] - st[0]}" height="${st[3] - st[1]}"/>${lines.join("")}</g>`;
    }

    const markers = [];
    for (const [room, devList] of byRoom) {
      const list = this._stacks(devList);
      const { pos, shown, overflow } = this._slots(room, list.length);
      const ri = f.rooms.indexOf(room);
      list.slice(0, shown).forEach((g, i) => {
        const key = `${f.id}|${ri}|${g[0].owner || g[0].entity}`;
        if (g.length > 1 && this._open === key) markers.push(this._fanHtml(g, pos[i]));
        else markers.push(this._markerHtml(g[0], pos[i], g, key));
      });
      if (overflow > 0) {
        const p = pos[pos.length - 1];
        const rest = list.slice(shown).flat();
        markers.push(`<div class="marker more" style="${this._at(p)}" title="${esc(rest.map((d) => d.name).join(", "))}">+${rest.length}</div>`);
      }
    }
    for (const d of free) markers.push(this._markerHtml(d, d.xy));

    return `
      <section class="floor">
        ${heading ? `<div class="floor-name">${esc(f.name)}${devs.length ? ` <span class="count">${devs.length}</span>` : ""}</div>` : ""}
        <div class="plan" data-floor="${esc(f.id)}" style="aspect-ratio:${this._W.toFixed(2)} / ${this._H.toFixed(2)}">
          <svg viewBox="0 0 ${this._W.toFixed(2)} ${this._H.toFixed(2)}" preserveAspectRatio="xMidYMid meet" aria-label="${esc(f.name)} plan">
            <defs>
              <pattern id="hatch-${f.id}" width="1.6" height="1.6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
                <line x1="0" y1="0" x2="0" y2="1.6" class="hatch"/>
              </pattern>
            </defs>
            ${f.outline ? `<polygon class="outline" points="${this._pts(f.outline)}"/>` : ""}
            ${roomSvg}
            ${stairs}
          </svg>
          ${markers.join("")}
        </div>
      </section>`;
  }

  // A room without a name is labelled with its Home Assistant area's name.
  _roomLabel(room) {
    if (room.name) return room.name;
    const a = room.area && this._hass.areas && this._hass.areas[room.area];
    return a ? a.name : "";
  }

  _sx(x) { return x - this._view.x0; }
  _sy(y) { return this._view.y1 - y; } // y toward the back is up on screen
  _pts(poly) { return poly.map(([x, y]) => `${this._sx(x).toFixed(2)},${this._sy(y).toFixed(2)}`).join(" "); }

  _at([x, y]) {
    return `left:${((this._sx(x) / this._W) * 100).toFixed(3)}%;top:${((this._sy(y) / this._H) * 100).toFixed(3)}%`;
  }

  // Still = no room change for `still_after` minutes AND the median of its Bermuda
  // distance (sensor.<device>_distance) shifted less than `move_threshold` in that time,
  // the same "worn/moving" rule Phone Pairing uses. No distance data: room only.
  _isStill(d) {
    const mins = Number(this._config.still_after);
    if (!mins || !d.changed) return false;
    if (Date.now() - new Date(d.changed).getTime() < mins * 60000) return false;
    const swing = this._swing && this._swing[d.entity];
    return !(typeof swing === "number" && swing >= Number(this._config.move_threshold));
  }

  // Another Bermuda sensor of the same device, e.g. "distance" or "nearest_rssi".
  // Its entity id is not always <name>_<suffix> (HA adds _2 on a clash), so look
  // it up on the same device.
  _sibling(areaEntity, suffix) {
    const hass = this._hass;
    const id = areaEntity.replace(/_area$/, `_${suffix}`);
    if (id !== areaEntity && hass.states[id]) return id;
    const ent = hass.entities && hass.entities[areaEntity];
    if (!ent || !ent.device_id) return null;
    const re = new RegExp(`^sensor\\..*_${suffix}(_\\d+)?$`);
    const hit = Object.values(hass.entities).find((x) => x.device_id === ent.device_id && x.platform === "bermuda" &&
      re.test(x.entity_id) && hass.states[x.entity_id]);
    return hit ? hit.entity_id : null;
  }
  _distanceEntity(areaEntity) { return this._sibling(areaEntity, "distance"); }

  // Signal details for hover text and the list: distance to the nearest room
  // sensor, its signal (RSSI), which sensor that is, when it was last heard and
  // how long the device has been in this room. Bermuda leaves the RSSI and
  // scanner sensors disabled by default; without them only distance shows.
  _details(d) {
    const hass = this._hass;
    const st = (suffix) => {
      const id = this._sibling(d.entity, suffix);
      const s = id && hass.states[id];
      return s && !["unknown", "unavailable", ""].includes(String(s.state)) ? s : null;
    };
    const out = {};
    const dist = st("distance");
    const v = dist && Number(dist.state);
    if (Number.isFinite(v)) out.distance = `${v < 10 ? v.toFixed(1) : Math.round(v)} ${dist.attributes.unit_of_measurement || "m"}`;
    const rssi = st("nearest_rssi");
    const r = rssi && Number(rssi.state);
    if (Number.isFinite(r)) out.signal = `${Math.round(r)} dBm (${r >= -65 ? "strong" : r >= -80 ? "fair" : "weak"})`;
    const scanner = st("nearest_scanner");
    if (scanner) out.scanner = String(scanner.state);
    const heard = [dist, rssi].filter(Boolean).map((s) => new Date(s.last_updated).getTime()).filter(Number.isFinite);
    if (heard.length) out.heard = relTime(new Date(Math.max(...heard)).toISOString());
    if (!d.floor) {
      const last = st("area_last_seen");
      if (last && last.state !== d.where) out.lastRoom = String(last.state);
    } else if (d.changed) {
      out.since = relTime(d.changed).replace(/ ago$/, "");
    }
    return out;
  }

  // "2.6 ft from Garage proxy · -62 dBm (strong)"
  _signalLine(x) {
    const a = x.distance ? `${x.distance}${x.scanner ? ` from ${x.scanner}` : ""}` : x.scanner ? `near ${x.scanner}` : "";
    return [a, x.signal].filter(Boolean).join(" · ");
  }

  _titleFor(entities) {
    const all = this._lastDevices || [];
    const g = entities.map((e) => all.find((d) => d.entity === e)).filter(Boolean);
    if (!g.length) return "";
    const top = g[0];
    if (g.length === 1) {
      const x = this._details(top);
      const tail = [x.heard && `heard ${x.heard}`, x.since && (x.since === "just now" ? "just arrived" : `in this room for ${x.since}`),
        x.lastRoom && `last in ${x.lastRoom}`].filter(Boolean).join(" · ");
      return [`${top.name} · ${top.where}`, this._signalLine(x), tail].filter(Boolean).join("\n");
    }
    return [`${top.where}`, ...g.map((d) => {
      const line = this._signalLine(this._details(d));
      return line ? `${d.name}: ${line}` : d.name;
    })].join("\n");
  }

  _detailText(d) {
    const x = this._details(d);
    return [this._signalLine(x), x.heard && `heard ${x.heard}`, x.lastRoom && `last in ${x.lastRoom}`].filter(Boolean).join(" · ");
  }

  // Signal values change every few seconds. Patch them into the existing
  // markers and rows instead of re-rendering (which would close the fan
  // and restart the marker animations).
  _patchDetails(devices) {
    this._lastDevices = devices;
    const root = this.shadowRoot;
    if (!root) return;
    root.querySelectorAll("button.marker[data-entity]").forEach((el) => {
      const t = this._titleFor((el.dataset.group || el.dataset.entity).split(" "));
      if (t && el.title !== t) el.title = t;
    });
    root.querySelectorAll("button.row[data-entity]").forEach((el) => {
      const d = devices.find((x) => x.entity === el.dataset.entity);
      const span = el.querySelector(".detail");
      if (!d || !span) return;
      const t = this._detailText(d);
      if (span.textContent !== t) span.textContent = t;
      span.hidden = !t;
    });
  }

  // Distance swing (max - min) per area sensor over the last `still_after` minutes,
  // from the recorder. Refreshed at most once a minute.
  async _refreshSwing(devices) {
    const mins = Number(this._config.still_after) || 0;
    const settle = Number(this._config.settle) || 0;
    if ((!mins && !settle) || this._swingBusy || (this._swingAt && Date.now() - this._swingAt < 60000)) return;
    const pairs = mins ? devices.map((d) => [d.entity, this._distanceEntity(d.entity)]).filter((p) => p[1]) : [];
    const areas = settle ? devices.filter((d) => !d.xy).map((d) => d.entity) : [];
    if (!pairs.length && !areas.length) return;
    this._swingBusy = true;
    this._swingAt = Date.now();
    try {
      const res = await this._hass.callWS({
        type: "history/history_during_period",
        start_time: new Date(Date.now() - Math.max(mins, settle) * 60000).toISOString(),
        entity_ids: [...new Set([...pairs.map((p) => p[1]), ...areas])],
        include_start_time_state: true,
        minimal_response: true,
        no_attributes: true,
      });
      this._settled = this._settleAreas(res, areas, settle);
      // Bermuda distance from a single far proxy jitters by 10-40 ft with the device
      // lying still, so raw max-min is useless. Split the window into 3 slices and
      // compare the slice medians: a real move shifts the median, jitter doesn't.
      const start = Date.now() - mins * 60000;
      const slice = (mins * 60000) / 3;
      const median = (a) => {
        const b = [...a].sort((x, y) => x - y);
        const m = Math.floor(b.length / 2);
        return b.length % 2 ? b[m] : (b[m - 1] + b[m]) / 2;
      };
      const swing = {};
      for (const [area, dist] of mins ? pairs : []) {
        const buckets = [[], [], []];
        for (const h of res[dist] || []) {
          const v = parseFloat(h.s);
          if (!Number.isFinite(v)) continue;
          const t = (typeof h.lu === "number" ? h.lu * 1000 : Date.parse(h.lu || h.lc || "")) || start;
          buckets[Math.min(2, Math.max(0, Math.floor((t - start) / slice)))].push(v);
        }
        const meds = buckets.filter((b) => b.length).map(median);
        if (meds.length >= 2) swing[area] = Math.max(...meds) - Math.min(...meds);
      }
      this._swing = swing;
      this._rendered = "";
      this._render();
    } catch (e) {
      this._swing = null; // no recorder access: fall back to room changes only
    } finally {
      this._swingBusy = false;
    }
  }

  // Bermuda picks the nearest scanner on every advert, so with few, far-apart
  // scanners a device can flip rooms every minute. Show the room it spent the
  // most time in over the last `settle` minutes instead (ties go to the newest).
  _settleAreas(res, areas, settle) {
    const out = {};
    if (!settle) return out;
    const now = Date.now();
    const from = now - settle * 60000;
    for (const id of areas) {
      const rows = res[id] || [];
      if (!rows.length) continue;
      const time = {};
      let last = null;
      rows.forEach((h, i) => {
        const t0 = Math.max(from, this._rowTime(h, from));
        const next = rows[i + 1];
        const t1 = next ? Math.max(from, this._rowTime(next, from)) : now;
        if (t1 > t0) time[h.s] = (time[h.s] || 0) + (t1 - t0);
        last = h.s;
      });
      let best = last;
      for (const [s, ms] of Object.entries(time)) if (ms > (time[best] || 0)) best = s;
      out[id] = best;
    }
    return out;
  }

  _rowTime(h, fallback) {
    const v = typeof h.lc === "number" ? h.lc : h.lu; // lc = when this state began
    const t = typeof v === "number" ? v * 1000 : Date.parse(h.lc || h.lu || "");
    return Number.isFinite(t) ? t : fallback;
  }

  // A person's devices in one room become one stack (first by STACK_ORDER);
  // devices with no owner stay on their own.
  _stacks(list) {
    if (this._config.stack === false) return list.map((d) => [d]);
    const by = new Map();
    const out = [];
    for (const d of list) {
      if (!d.owner) { out.push([d]); continue; }
      if (!by.has(d.owner)) { const g = []; by.set(d.owner, g); out.push(g); }
      by.get(d.owner).push(d);
    }
    const rank = (d) => {
      const k = d.kind === "watch" && !this._isStill(d) ? "worn watch" : d.kind;
      const i = STACK_ORDER.indexOf(k);
      return i < 0 ? STACK_ORDER.length : i;
    };
    for (const g of out) g.sort((a, b) => rank(a) - rank(b));
    return out;
  }

  // An opened stack: every device on its own marker, in a ring around the spot.
  _fanHtml(g, p) {
    const n = g.length;
    const r = n <= 2 ? 18 : n <= 4 ? 24 : 30; // px
    // keep the whole ring on the plan, even for a stack by an outside wall
    const R = (r + 19) / (this._ppf || 5);
    const v = this._view;
    p = [Math.min(Math.max(p[0], v.x0 + R), v.x1 - R), Math.min(Math.max(p[1], v.y0 + R), v.y1 - R)];
    const ring = `<div class="fan-ring" style="${this._at(p)};--r:${r + 17}px;--c:${g[0].color}"></div>`;
    return ring + g.map((d, i) => {
      const a = (n === 2 ? Math.PI : -Math.PI / 2) + (2 * Math.PI * i) / n; // 2 side by side, more round from the top
      const dx = (r * Math.cos(a)).toFixed(1);
      const dy = (r * Math.sin(a)).toFixed(1);
      const still = this._isStill(d) ? " still" : "";
      return `<button class="marker fan${still}" data-entity="${esc(d.entity)}" style="${this._at(p)};--c:${d.color};--dx:${dx}px;--dy:${dy}px" title="${esc(d.name)} · ${esc(d.where)}" aria-label="${esc(d.name)} in ${esc(d.where)}"><ha-icon icon="${esc(d.icon)}"></ha-icon></button>`;
    }).join("");
  }

  _markerHtml(d, p, group, key) {
    const g = group || [d];
    const n = g.length;
    const still = g.every((x) => this._isStill(x)) ? " still" : "";
    const names = g.map((x) => x.name).join(", ");
    const label = `${names} · ${d.where}`;
    const count = n > 1 ? `<span class="n">${n}</span>` : "";
    const stackAttr = (n > 1 && key ? ` data-stack="${esc(key)}" aria-expanded="false"` : "") +
      (n > 1 ? ` data-group="${esc(g.map((x) => x.entity).join(" "))}"` : "");
    return `<button class="marker${still}${n > 1 ? " stack" : ""}" data-entity="${esc(d.entity)}"${stackAttr} style="${this._at(p)};--c:${d.color}" title="${esc(label)}" aria-label="${esc(n > 1 ? `${n} devices: ${names}` : d.name)} in ${esc(d.where)}"><ha-icon icon="${esc(d.icon)}"></ha-icon>${count}</button>`;
  }

  _rowHtml(d) {
    return `<button class="row" data-entity="${esc(d.entity)}">
      <span class="dot${this._isStill(d) && d.floor ? " still" : ""}" style="--c:${d.color}"><ha-icon icon="${esc(d.icon)}"></ha-icon></span>
      <span class="name">${esc(d.name)}</span>
      <span class="where">${esc(d.where)}</span>
      <span class="detail" hidden></span>
      <span class="when">${esc(relTime(d.changed))}</span>
    </button>`;
  }

  _moreInfo(entityId) {
    const ev = new Event("hass-more-info", { bubbles: true, composed: true });
    ev.detail = { entityId };
    this.dispatchEvent(ev);
  }

  connectedCallback() {
    // a click anywhere outside the card closes an opened stack too
    this._outside = (ev) => { if (this._open && !ev.composedPath().includes(this)) this._setOpen(null); };
    document.addEventListener("click", this._outside, true);
    if (window.ResizeObserver && !this._ro) this._ro = new ResizeObserver(() => this.shadowRoot && this._measure());
    if (this._ro) this._ro.observe(this);
    // refresh "x min ago" without waiting for a state change
    this._timer = setInterval(() => this._render(), 60000);
  }
  disconnectedCallback() {
    clearInterval(this._timer);
    document.removeEventListener("click", this._outside, true);
    if (this._ro) this._ro.disconnect();
  }
}

const STYLE = `
  :host { display: block; }
  ha-card { padding: 12px 12px 8px; overflow: hidden; }
  .header { font-size: 1.15rem; font-weight: 500; color: var(--primary-text-color); padding: 2px 4px 8px; }
  .tabs { display: flex; gap: 4px; background: var(--secondary-background-color, rgba(127,127,127,.12)); border-radius: 10px; padding: 3px; margin-bottom: 8px; }
  .tabs button { flex: 1; border: 0; background: transparent; color: var(--secondary-text-color); font: inherit; font-size: .9rem; padding: 7px 4px; border-radius: 8px; cursor: pointer; }
  .tabs button[aria-selected="true"] { background: var(--card-background-color, #fff); color: var(--primary-text-color); box-shadow: 0 1px 2px rgba(0,0,0,.15); font-weight: 500; }
  .count { display: inline-block; min-width: 1.3em; padding: 0 .35em; border-radius: 1em; background: var(--primary-color); color: var(--text-primary-color, #fff); font-size: .75rem; line-height: 1.4em; text-align: center; font-weight: 500; }
  .floor + .floor { margin-top: 6px; }
  .floor-name { font-size: .85rem; font-weight: 500; letter-spacing: .02em; color: var(--secondary-text-color); text-transform: uppercase; padding: 4px 4px 2px; }
  .plan { position: relative; width: 100%; -webkit-touch-callout: none; -webkit-user-select: none; user-select: none; }
  .plan > svg { position: absolute; inset: 0; width: 100%; height: 100%; display: block; }
  .outline { fill: none; stroke: var(--primary-text-color); stroke-opacity: .85; stroke-width: .55; stroke-linejoin: round; }
  .room { fill: var(--primary-text-color); fill-opacity: .035; stroke: var(--primary-text-color); stroke-opacity: .35; stroke-width: .22; stroke-linejoin: round; }
  .room.occ { fill: var(--primary-color); fill-opacity: .10; }
  .room.press { fill: var(--primary-color); fill-opacity: .25; }
  .room.porch { fill-opacity: 0; stroke-dasharray: .8 .6; }
  .room.solid { fill-opacity: .09; stroke-opacity: .2; }
  .room.closet { fill-opacity: .07; }
  .room.open { fill-opacity: 1; stroke-dasharray: .8 .6; }
  .hatch { stroke: var(--primary-text-color); stroke-opacity: .13; stroke-width: .35; }
  .label { fill: var(--secondary-text-color); font-size: 1.7px; font-family: var(--paper-font-body1_-_font-family, inherit); text-anchor: middle; dominant-baseline: auto; }
  .stairs rect { fill: var(--card-background-color, #fff); stroke: var(--primary-text-color); stroke-opacity: .35; stroke-width: .18; }
  .stairs line { stroke: var(--primary-text-color); stroke-opacity: .3; stroke-width: .14; }
  .marker { position: absolute; transform: translate(-50%, -50%); width: 26px; height: 26px; border-radius: 50%; border: 2px solid var(--card-background-color, #fff); background: var(--c); color: #fff; display: grid; place-items: center; padding: 0; cursor: pointer; box-shadow: 0 1px 3px rgba(0,0,0,.35); transition: left .6s ease, top .6s ease; }
  .marker ha-icon { --mdc-icon-size: 15px; display: flex; width: 15px; height: 15px; }
  .marker.still::after { content: ""; position: absolute; inset: -5px; border-radius: 50%; border: 1.5px dashed var(--c); opacity: .85; pointer-events: none; }
  .marker.stack { box-shadow: 3px -3px 0 -1px var(--card-background-color, #fff), 3px -3px 0 0.5px var(--c), 0 1px 3px rgba(0,0,0,.35); }
  .marker.fan { transform: translate(calc(-50% + var(--dx)), calc(-50% + var(--dy))); z-index: 2; animation: fan-in .18s ease-out; }
  @keyframes fan-in { from { transform: translate(-50%, -50%) scale(.6); opacity: 0; } }
  .fan-ring { position: absolute; width: calc(var(--r) * 2); height: calc(var(--r) * 2); transform: translate(-50%, -50%); border-radius: 50%; background: var(--card-background-color, #fff); border: 1.5px solid var(--c); opacity: .92; box-shadow: 0 2px 8px rgba(0,0,0,.25); z-index: 1; pointer-events: none; }
  .marker .n { position: absolute; bottom: -7px; right: -8px; min-width: 15px; height: 15px; padding: 0 3px; box-sizing: border-box; border-radius: 8px; background: var(--card-background-color, #fff); color: var(--primary-text-color); border: 1.5px solid var(--c); font-size: 10px; font-weight: 700; line-height: 12px; text-align: center; }
  .marker.more { background: var(--secondary-text-color); font-size: 11px; font-weight: 600; cursor: default; }
  .list, .off { margin-top: 8px; border-top: 1px solid var(--divider-color); padding-top: 4px; }
  .off-title { font-size: .8rem; color: var(--secondary-text-color); padding: 4px 4px 0; }
  .row { display: grid; grid-template-columns: 26px 1fr auto; grid-template-rows: auto auto; column-gap: 10px; align-items: center; width: 100%; background: none; border: 0; padding: 6px 4px; text-align: left; font: inherit; color: var(--primary-text-color); cursor: pointer; border-radius: 8px; }
  .row:hover { background: var(--secondary-background-color, rgba(127,127,127,.08)); }
  .row .dot { grid-row: 1 / span 2; width: 26px; height: 26px; border-radius: 50%; background: var(--c); color: #fff; display: grid; place-items: center; }
  .row .dot { position: relative; }
  .row .dot.still::after { content: ""; position: absolute; inset: -4px; border-radius: 50%; border: 2px dashed var(--c); }
  .row .dot ha-icon { --mdc-icon-size: 15px; display: flex; width: 15px; height: 15px; }
  .row .name { font-size: .95rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .row .where { font-size: .85rem; color: var(--secondary-text-color); grid-column: 2; }
  .row .detail { font-size: .78rem; color: var(--secondary-text-color); opacity: .85; grid-column: 2; }
  .row .detail[hidden] { display: none; }
  .row .when { grid-column: 3; grid-row: 1 / span 2; font-size: .8rem; color: var(--secondary-text-color); white-space: nowrap; }
  .off .row { opacity: .75; }
  .empty { color: var(--secondary-text-color); padding: 12px 4px; }
`;

customElements.define("woodbine-floor-plan-card", WoodbineFloorPlanCard);
window.customCards = window.customCards || [];
window.customCards.push({
  type: "woodbine-floor-plan-card",
  name: "Woodbine floor plan",
  description: "Where tracked devices are, on a simplified plan of each floor.",
  preview: false,
});
console.info(`%c WOODBINE-FLOOR-PLAN-CARD %c ${VERSION} `, "background:#2a78d6;color:#fff", "");
