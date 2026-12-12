/*
 * Cough graph card for Cough Tracker (https://github.com/thermitehash/ha-apps).
 * Live coughs per 10 minutes, time on the x-axis from the start of the
 * session to now. The axis grows through the night: the whole session always
 * fits the card's width. Paused time (gate closed) is shaded.
 *
 *   type: custom:cough-graph-card
 *   entity: sensor.cough_tracker_<room>_coughs   # required
 *   title: Coughs tonight                         # optional
 *
 * Reads the entity's attributes (slots, slot_start, slot_minutes, gaps) and
 * the room's _status and _coughs_last_hour sensors. Needs Cough Tracker 0.1.1+.
 *
 * Cough Tracker 0.1.4+ registers this file itself when it starts, so it shows
 * up as "Cough graph" in the card picker; the editor picks the room from a
 * dropdown.
 */
// One scope, so a second copy (module or classic script) never clashes.
(() => {
const VERSION = "0.1.4";
const H = 170;
const PAD = { l: 26, r: 8, t: 12, b: 24 };

class CoughGraphCard extends HTMLElement {
  setConfig(config) {
    if (!config || !config.entity || !/^sensor\.cough_tracker_.+_coughs$/.test(config.entity)) {
      throw new Error("entity must be a Cough Tracker sensor.cough_tracker_<room>_coughs");
    }
    this._config = config;
    this._base = config.entity.replace(/_coughs$/, "");
    if (!this.shadowRoot) {
      this.attachShadow({ mode: "open" });
      this.shadowRoot.innerHTML = `<style>
        :host{display:block}
        ha-card{padding:0 16px 14px;overflow:hidden}
        h1{font-size:24px;font-weight:400;margin:0;padding:20px 0 10px;color:var(--ha-card-header-color,var(--primary-text-color))}
        .sum{font-size:14px;line-height:1.5;color:var(--primary-text-color)}
        .state{color:var(--secondary-text-color);font-style:italic}
        svg{display:block;width:100%;height:${H}px;margin-top:8px;overflow:visible}
        .note{font-size:12px;color:var(--secondary-text-color);margin-top:2px}
        .axis{fill:var(--secondary-text-color);font-size:11px}
        .grid{stroke:var(--divider-color)}
        .tick{stroke:var(--secondary-text-color)}
        .bar{fill:var(--cough-bar-color,#ef6c00)}
        .gap{fill:var(--secondary-text-color);opacity:.15}
        .now{stroke:var(--secondary-text-color);stroke-dasharray:2 2}
        .empty{fill:var(--secondary-text-color);font-size:13px}
      </style><ha-card><h1></h1><div class="sum"></div><div class="chart"></div><div class="note"></div></ha-card>`;
      this._ro = new ResizeObserver(() => this._render());
      this._ro.observe(this);
    }
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  connectedCallback() {
    // The right edge is "now": redraw every minute even without new states.
    this._timer = setInterval(() => this._render(), 60000);
  }

  disconnectedCallback() {
    clearInterval(this._timer);
  }

  getCardSize() {
    return 5;
  }

  static getConfigElement() {
    return document.createElement("cough-graph-card-editor");
  }

  static getStubConfig(hass) {
    const first = roomsIn(hass)[0];
    return { entity: first ? first.entity : "sensor.cough_tracker_room_coughs" };
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6, rows: "auto" };
  }

  _render() {
    if (!this._config || !this._hass || !this.shadowRoot) return;
    const root = this.shadowRoot;
    const st = this._hass.states[this._config.entity];
    const status = this._hass.states[this._base + "_status"]?.state;
    const lastHour = this._hass.states[this._base + "_coughs_last_hour"]?.state;
    const a = st?.attributes || {};
    root.querySelector("h1").textContent = this._config.title || "Coughs tonight";
    const start = a.start ? new Date(a.start) : null;
    const time = (d) => d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
    const sum = root.querySelector(".sum");
    sum.innerHTML = "";
    const b = document.createElement("b");
    b.textContent = st ? `${st.state} ${st.state === "1" ? "cough" : "coughs"}` : "\u2013 coughs";
    sum.append(b);
    const parts = [];
    if (start) parts.push(`since ${time(start)}`);
    if (lastHour !== undefined) parts.push(`${lastHour} in the last hour`);
    if (a.episodes !== undefined) parts.push(`${a.episodes} ${a.episodes === 1 ? "episode" : "episodes"}`);
    sum.append(" " + parts.join(" \u00b7 "));
    if (status && status !== "listening") {
      const s = document.createElement("span");
      s.className = "state";
      s.textContent = " \u00b7 " + status.replace(/_/g, " ");
      sum.append(s);
    }
    root.querySelector(".chart").innerHTML = this._svg(a, status);
    const mins = a.slot_minutes || 10;
    root.querySelector(".note").textContent = !(a.slots || []).length ? "" :
      `Each bar = ${mins} minutes` + ((a.gaps || []).length ? " \u00b7 shaded = paused (door opened)" : "");
  }

  _svg(a, status) {
    const W = Math.max(200, Math.round(this.shadowRoot.querySelector(".chart")?.clientWidth || this.clientWidth - 32 || 358));
    const slots = Array.isArray(a.slots) ? a.slots : [];
    if (!a.slot_start || !slots.length) {
      return `<svg viewBox="0 0 ${W} ${H}"><text class="empty" x="${W / 2}" y="${H / 2}" text-anchor="middle">No listening session yet</text></svg>`;
    }
    const mins = a.slot_minutes || 10;
    const slotMs = mins * 60000;
    const t0 = new Date(a.slot_start).getTime();
    const running = status && !["idle", "unavailable", "unknown"].includes(status);
    // Right edge: now while running, else the last update; never before the last slot.
    const updated = a.updated ? new Date(a.updated).getTime() : Date.now();
    const t1 = Math.max(running ? Date.now() : updated, t0 + slots.length * slotMs, t0 + 60 * 60000);
    const pw = W - PAD.l - PAD.r;
    const ph = H - PAD.t - PAD.b;
    const x = (t) => PAD.l + ((t - t0) / (t1 - t0)) * pw;
    const peak = Math.max(1, ...slots);
    const y = (v) => PAD.t + ph - (ph * v) / peak;
    let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Coughs per ${mins} minutes">`;
    const levels = peak >= 4 ? [0, Math.round(peak / 2), peak] : [...Array(peak + 1).keys()];
    for (const v of levels) {
      s += `<line class="grid" x1="${PAD.l}" x2="${W - PAD.r}" y1="${y(v)}" y2="${y(v)}"/>`;
      s += `<text class="axis" x="${PAD.l - 6}" y="${y(v) + 4}" text-anchor="end">${v}</text>`;
    }
    for (const [g0, g1] of a.gaps || []) {
      const a0 = x(new Date(g0).getTime());
      const a1 = x(new Date(g1).getTime());
      if (a1 > a0) s += `<rect class="gap" x="${a0}" y="${PAD.t}" width="${a1 - a0}" height="${ph}"/>`;
    }
    const bw = (slotMs / (t1 - t0)) * pw;
    const inset = Math.min(1, bw * 0.12);
    slots.forEach((v, i) => {
      if (!v) return;
      const bx = x(t0 + i * slotMs);
      const label = `${new Date(t0 + i * slotMs).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}: ${v}`;
      s += `<rect class="bar" x="${bx + inset}" y="${y(v)}" width="${Math.max(1, bw - 2 * inset)}" height="${PAD.t + ph - y(v)}" rx="1"><title>${label}</title></rect>`;
    });
    // Hour ticks; labels every 1, 2 or 3 hours so they never crowd.
    const spanH = (t1 - t0) / 3600000;
    const every = spanH <= 4 ? 1 : spanH <= 9 ? 2 : 3;
    const first = new Date(t0);
    first.setMinutes(0, 0, 0);
    if (first.getTime() < t0) first.setHours(first.getHours() + 1);
    for (let t = first.getTime(); t <= t1; t += 3600000) {
      const tx = x(t);
      s += `<line class="tick" x1="${tx}" x2="${tx}" y1="${PAD.t + ph}" y2="${PAD.t + ph + 4}"/>`;
      const hr = new Date(t).getHours();
      if (hr % every === 0 && tx > PAD.l + 8 && tx < W - PAD.r - 14) {
        s += `<text class="axis" x="${tx}" y="${H - 6}" text-anchor="middle">${hr % 12 || 12}${hr < 12 ? "a" : "p"}</text>`;
      }
    }
    if (running) {
      s += `<line class="now" x1="${W - PAD.r}" x2="${W - PAD.r}" y1="${PAD.t + 10}" y2="${PAD.t + ph}"/>`;
      s += `<text class="axis" x="${W - PAD.r}" y="${PAD.t + 6}" text-anchor="end">now</text>`;
    }
    return s + "</svg>";
  }
}

// Rooms are the Cough Tracker "coughs" sensors: one per room.
function roomsIn(hass) {
  return Object.keys((hass && hass.states) || {})
    .filter((id) => /^sensor\.cough_tracker_.+_coughs$/.test(id))
    .map((id) => {
      const name = hass.states[id].attributes.friendly_name || id;
      return { entity: id, name: name.replace(/^Cough Tracker /, "").replace(/ Coughs this session$/, "") };
    })
    .sort((a, b) => a.name.localeCompare(b.name));
}

// Visual editor: room from a dropdown (no typed entity IDs) and a title.
class CoughGraphCardEditor extends HTMLElement {
  setConfig(config) {
    this._config = { ...config };
    this._render();
  }

  set hass(hass) {
    const before = JSON.stringify(roomsIn(this._hass));
    this._hass = hass;
    if (JSON.stringify(roomsIn(hass)) !== before) this._render();
  }

  _changed(patch) {
    this._config = { ...this._config, ...patch };
    if (!this._config.title) delete this._config.title;
    this.dispatchEvent(new CustomEvent("config-changed", { detail: { config: this._config }, bubbles: true, composed: true }));
  }

  _render() {
    if (!this._config) return;
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    const rooms = roomsIn(this._hass);
    const root = this.shadowRoot;
    root.innerHTML = `<style>
      :host{display:block}
      label{display:block;font-size:12px;color:var(--secondary-text-color);margin:12px 0 4px}
      select,input{width:100%;box-sizing:border-box;padding:10px;font:inherit;color:var(--primary-text-color);
        background:var(--secondary-background-color,#f3f3f3);border:1px solid var(--divider-color);border-radius:6px}
      .hint{font-size:12px;color:var(--secondary-text-color);margin-top:6px}
    </style>
    <label for="room">Room</label><select id="room"></select>
    <label for="title">Title (optional)</label><input id="title" type="text" placeholder="Coughs tonight">
    <div class="hint"></div>`;
    const select = root.getElementById("room");
    for (const r of rooms) select.append(Object.assign(document.createElement("option"), { value: r.entity, textContent: r.name }));
    if (this._config.entity && !rooms.some((r) => r.entity === this._config.entity)) {
      select.append(Object.assign(document.createElement("option"), { value: this._config.entity, textContent: `${this._config.entity} (not found)` }));
    }
    select.value = this._config.entity || "";
    select.addEventListener("change", () => this._changed({ entity: select.value }));
    const title = root.getElementById("title");
    title.value = this._config.title || "";
    title.addEventListener("change", () => this._changed({ title: title.value.trim() }));
    root.querySelector(".hint").textContent = rooms.length
      ? "Tip: show it only while the room is listening with the Visibility tab (status is not idle)."
      : "No Cough Tracker rooms yet: add one on the Cough Tracker page in the sidebar.";
  }
}

// Loaded twice (an old hand-added copy and the app's copy)? Define once.
if (!customElements.get("cough-graph-card")) {
  customElements.define("cough-graph-card", CoughGraphCard);
  customElements.define("cough-graph-card-editor", CoughGraphCardEditor);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "cough-graph-card",
    name: "Cough graph",
    description: "Live coughs per 10 minutes from Cough Tracker, time on the x-axis.",
    preview: true,
  });
  console.info(`%c cough-graph-card ${VERSION} `, "background:#ef6c00;color:#fff");
}
})();
