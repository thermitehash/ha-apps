/*
 * Fire Pages dashboard card: the latest call, how old it is, and a map.
 *
 *   type: custom:fire-pages-card
 *   show_map: true
 *   map_zoom: 15
 *   show_timer: true
 *   hide_patient: false
 *
 * The app adds this file to the dashboard resources when it starts. Calls come
 * straight from the app, so no call detail is stored in Home Assistant.
 */
(() => {
const SLUG = "__SLUG__";
const SENSORS = ["sensor.fire_pages_last_call", "binary_sensor.fire_pages_recent_call"];
const REFRESH = 30000;
// Map zoom: a whole area, up to single houses.
const ZOOM = { min: 10, max: 18 };
const DEFAULTS = { show_map: true, map_zoom: 15, show_timer: true, hide_patient: false };

const STYLE = `
  :host { display: block; }
  ha-card { overflow: hidden; color: var(--primary-text-color); }
  a { color: inherit; text-decoration: none; }
  a:focus-visible { outline: 3px solid var(--primary-color); outline-offset: -3px; }
  .band { padding: 12px 16px; border-bottom: 1px solid var(--divider-color); }
  .band.now { background: var(--level, var(--secondary-background-color));
    color: var(--on, #fff); border: 0; }
  .band.now.none { color: var(--primary-text-color); }
  .top { display: flex; justify-content: space-between; gap: 10px; font-size: 14px; }
  .top b { font-weight: 700; }
  h2 { font-size: 20px; line-height: 1.3; margin: 2px 0 0; overflow-wrap: anywhere; }
  .timer { font-size: 34px; line-height: 1.2; font-weight: 600; margin-top: 4px;
    font-variant-numeric: tabular-nums; }
  .age { font-size: 16px; font-weight: 600; margin-top: 2px; }
  .again { font-size: 14px; margin-top: 4px; }
  .place { display: flex; align-items: center; gap: 10px; min-height: 48px; padding: 8px 16px; }
  .place svg { flex: none; fill: var(--secondary-text-color); }
  .place div { flex: 1; min-width: 0; overflow-wrap: anywhere; }
  .place strong { display: block; font-weight: 600; }
  .muted { color: var(--secondary-text-color); font-size: 14px; }
  .map { display: block; position: relative; height: 180px; overflow: hidden;
    background: var(--secondary-background-color); }
  .map img { position: absolute; width: 256px; height: 256px; max-width: none; }
  .map i { position: absolute; left: 50%; top: 50%; width: 18px; height: 18px;
    margin: -12px 0 0 -12px; border: 3px solid #fff; border-radius: 50%; background: #c62828;
    box-shadow: 0 1px 4px rgb(0 0 0 / .5); }
  .credit { font-size: 11px; padding: 2px 16px 0; text-align: right;
    color: var(--secondary-text-color); }
  .text { padding: 8px 16px 0; }
  .text p { margin: 0 0 8px; overflow-wrap: anywhere; }
  .foot { padding: 8px 16px 12px; font-size: 12px; color: var(--secondary-text-color); }
  .omega, .supervisory { --level: #1565c0; } .alpha { --level: #2e7d32; }
  .bravo, .still { --level: #fbc02d; --on: #212121; } .charlie { --level: #bf4c00; }
  .delta, .first-alarm { --level: #c62828; } .echo { --level: #6a1b9a; }
`;

const el = (tag, props = {}, ...kids) => {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...kids.filter(Boolean));
  return node;
};
const clock = (date) => date.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
const day = (date) => date.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" });
const many = (n, unit) => `${n} ${unit}${n === 1 ? "" : "s"}`;
const ordinal = (n) => {
  const tens = n % 100;
  return `${n}${tens > 10 && tens < 14 ? "th" : { 1: "st", 2: "nd", 3: "rd" }[n % 10] || "th"}`;
};

function ageInWords(ms) {
  const minutes = Math.floor(ms / 60000);
  if (minutes < 1) return "Less than a minute ago";
  if (minutes < 60) return `${many(minutes, "minute")} ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${many(hours, "hour")}${minutes % 60 ? ` ${minutes % 60} min` : ""} ago`;
  return `${many(Math.floor(hours / 24), "day")} ago`;
}

function countUp(ms) {
  const seconds = Math.max(0, Math.floor(ms / 1000));
  const two = (n) => String(n).padStart(2, "0");
  const [h, m, s] = [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60];
  return h ? `${h}:${two(m)}:${two(s)}` : `${m}:${two(s)}`;
}

// The app's page uses the same login: one session for all cards.
let session;
let address;
async function load(hass, patient, retry = true) {
  if (!session) {
    session = Promise.all([
      hass.callWS({ type: "supervisor/ingress/info", slug: SLUG }),
      hass.callWS({ type: "supervisor/ingress/session", slug: SLUG }),
    ]).then(([info, { session: id }]) => {
      address = info.ingress_url;
      document.cookie = `ingress_session=${id};path=/api/hassio_ingress/;SameSite=Strict`
        + (location.protocol === "https:" ? ";Secure" : "");
    });
    session.catch(() => { session = undefined; });
  }
  await session;
  const answer = await fetch(`${address.replace(/\/$/, "")}/api/current?patient=${patient ? 1 : 0}`);
  if (answer.status === 401 && retry) {
    session = undefined;
    return load(hass, patient, false);
  }
  if (!answer.ok) throw new Error(`HTTP ${answer.status}`);
  return answer.json();
}

class FirePagesCard extends HTMLElement {
  setConfig(config) {
    this._config = { ...DEFAULTS, ...config };
    const zoom = Math.round(Number(this._config.map_zoom)) || DEFAULTS.map_zoom;
    this._config.map_zoom = Math.min(ZOOM.max, Math.max(ZOOM.min, zoom));
    if (!this.shadowRoot) {
      this.attachShadow({ mode: "open" }).append(
        el("style", { textContent: STYLE }), document.createElement("ha-card"));
    }
    this._data = null;
    this._drawn = "";
    this._refresh();
    this._draw();
  }

  set hass(hass) {
    const first = !this._hass;
    const states = SENSORS.map((id) => hass.states[id]?.state).join();
    this._hass = hass;
    if (first || states !== this._states) this._refresh();
    this._states = states;
  }

  connectedCallback() {
    this._refresh();
    this._poll = setInterval(() => this._refresh(), REFRESH);
    this._ticker = setInterval(() => this._tick(), 1000);
  }

  disconnectedCallback() {
    clearInterval(this._poll);
    clearInterval(this._ticker);
  }

  getCardSize() { return this._config?.show_map ? 6 : 3; }

  getGridOptions() { return { columns: 12, min_columns: 6, rows: "auto" }; }

  static getStubConfig() { return { ...DEFAULTS }; }

  static getConfigForm() {
    const names = { show_map: "Show the map", map_zoom: "Map zoom", show_timer: "Show a timer counting up",
      hide_patient: "Hide patient details" };
    const help = {
      map_zoom: "Higher is closer: 17 shows the street, 15 the neighborhood, 12 the town and 10 the whole area.",
      show_timer: "Counts from the first page while the call is recent. Without it, the card says how long ago the call was.",
      hide_patient: "For shared screens. Hides the age, complaint and details. The address stays.",
    };
    return {
      schema: Object.keys(names).map((name) => ({ name,
        ...(name === "map_zoom" ? {
          default: DEFAULTS.map_zoom,
          visible: { field: "show_map", operator: "not_eq", value: false },
          selector: { number: { ...ZOOM, step: 1, mode: "slider" } },
        } : { selector: { boolean: {} } }) })),
      computeLabel: ({ name }) => names[name],
      computeHelper: ({ name }) => help[name],
    };
  }

  async _refresh() {
    if (!this._hass || !this._config || !this.isConnected || this._loading) return;
    this._loading = true;
    const config = this._config;
    try {
      const data = await load(this._hass, !config.hide_patient);
      if (config !== this._config) return;
      // The app's clock counts, in case this screen's is off.
      this._offset = new Date(data.now) - Date.now();
      this._data = data;
      this._problem = "";
    } catch (err) {
      this._problem = err?.code === "unauthorized" ? "unauthorized" : "unreachable";
    } finally {
      this._loading = false;
      if (config !== this._config) this._refresh();
    }
    this._draw();
  }

  _elapsed() { return Date.now() + (this._offset || 0) - new Date(this._data.call.started); }

  _tick() {
    const node = this.shadowRoot?.querySelector(".timer, .age");
    if (!node || !this._data?.call) return;
    const text = node.className === "timer" ? countUp(this._elapsed()) : ageInWords(this._elapsed());
    if (node.textContent !== text) node.textContent = text;
  }

  _draw() {
    if (!this.shadowRoot) return;
    // Redraw only for something new, so the map doesn't flicker.
    const { now, ...rest } = this._data || {};
    const shown = JSON.stringify([rest, this._problem, this._config]);
    if (shown === this._drawn) return;
    this._drawn = shown;
    this.shadowRoot.querySelector("ha-card").replaceChildren(...this._parts());
    this._tick();
  }

  _parts() {
    const note = (textContent) => el("div", { className: "foot", textContent });
    const trouble = {
      unauthorized: "Only Home Assistant administrators can see fire calls.",
      unreachable: "Fire Pages can't be reached.",
    }[this._problem];
    if (!this._data) return [note(trouble || "Loading the latest call…")];
    const { call, recent, reading } = this._data;
    if (!call) return [note(trouble || (reading ? "A page is being read…" : "No calls yet."))];
    const started = new Date(call.started);
    const level = call.level ? call.level.toLowerCase().replace(" ", "-") : "none";
    const parts = [el("div", { className: `band ${recent ? "now" : ""} ${level}` },
      el("div", { className: "top" },
        el("span", { textContent: recent ? `Paged ${clock(started)}`
          : `Last call · ${day(started)}, ${clock(started)}` }),
        call.level && el("b", { textContent: call.level })),
      el("h2", { textContent: call.failed ? "This page couldn't be read" : call.title }),
      el("div", recent && this._config.show_timer
        ? { className: "timer", role: "timer" } : { className: "age" }),
      ...call.repeats.map((at, i) => el("div", { className: "again",
        textContent: `${ordinal(i + 2)} page, ${clock(new Date(at))}` })))];
    if (reading) parts.push(note("Another page is being read…"));
    if (trouble) parts.push(note(`${trouble} This may be out of date.`));
    if (call.maps_url) parts.push(this._place(call));
    if (this._config.show_map && call.latitude !== null) parts.push(...this._map(call));
    const lines = [call.maps_url ? "" : call.business,
      call.cross_streets && `Cross streets: ${call.cross_streets}`,
      call.mutual_aid && `Mutual aid${call.aid_to ? ` to ${call.aid_to}` : ""}`, ...call.details];
    if (lines.some(Boolean)) {
      parts.push(el("div", { className: "text" },
        ...lines.filter(Boolean).map((textContent) => el("p", { textContent }))));
    }
    parts.push(note("From a machine transcript. Your official alert comes first."));
    return parts;
  }

  _link(call, className, ...kids) {
    return el("a", { className, href: call.maps_url, target: "_blank",
      rel: "noopener noreferrer" }, ...kids);
  }

  _place(call) {
    const pin = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    for (const [name, value] of Object.entries({ viewBox: "0 0 24 24", width: 22, height: 22,
      "aria-hidden": "true" })) pin.setAttribute(name, value);
    const path = document.createElementNS(pin.namespaceURI, "path");
    path.setAttribute("d", "M12 2a7 7 0 0 0-7 7c0 5.2 7 13 7 13s7-7.8 7-13a7 7 0 0 0-7-7Z"
      + "m0 9.5a2.5 2.5 0 1 1 0-5 2.5 2.5 0 0 1 0 5Z");
    pin.append(path);
    const address = call.address || "Place set by hand";
    return this._link(call, "place", pin,
      el("div", {}, call.business && el("strong", { textContent: call.business }),
        el(call.business ? "span" : "strong", { textContent: address }),
        !call.address_sure && el("div", { className: "muted",
          textContent: "The address may be misheard." })),
      el("span", { className: "muted", textContent: "Map ›" }));
  }

  _map(call) {
    const zoom = this._config.map_zoom;
    const size = 2 ** zoom;
    const lat = call.latitude * Math.PI / 180;
    const x = (call.longitude + 180) / 360 * size;
    const y = (1 - Math.asinh(Math.tan(lat)) / Math.PI) / 2 * size;
    const map = this._link(call, "map");
    map.setAttribute("aria-label", "Open the map");
    for (let col = Math.floor(x) - 3; col <= Math.floor(x) + 3; col += 1) {
      for (let row = Math.floor(y - 0.4); row <= Math.floor(y + 0.4); row += 1) {
        const tile = el("img", { alt: "", loading: "lazy",
          referrerPolicy: "strict-origin-when-cross-origin" });
        tile.style.left = `calc(50% + ${Math.round((col - x) * 256)}px)`;
        tile.style.top = `calc(50% + ${Math.round((row - y) * 256)}px)`;
        tile.src = `https://tile.openstreetmap.org/${zoom}/${col}/${row}.png`;
        map.append(tile);
      }
    }
    map.append(document.createElement("i"));
    return [map, el("div", { className: "credit" }, "© ", el("a", {
      href: "https://www.openstreetmap.org/copyright", target: "_blank",
      rel: "noopener noreferrer", textContent: "OpenStreetMap" }))];
  }
}

if (!customElements.get("fire-pages-card")) {
  customElements.define("fire-pages-card", FirePagesCard);
  window.customCards = window.customCards || [];
  window.customCards.push({ type: "fire-pages-card", name: "Fire Pages",
    description: "The latest fire call, how old it is, and a map." });
  console.info("fire-pages-card __VERSION__");
}
})();
