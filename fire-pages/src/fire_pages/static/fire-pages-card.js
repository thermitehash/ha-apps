/*
 * Fire Pages dashboard card: the latest call, how old it is, and a map.
 *
 *   type: custom:fire-pages-card
 *   show_map: true
 *   map_auto: false      # fit home and the call instead of map_zoom
 *   map_zoom: 15
 *   show_timer: true
 *   show_earlier: true   # recent calls to the same address, where there is room
 *   hide_patient: false
 *   full_height: false   # fill a panel view, for a wall screen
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
// Auto goes as far out as a distant call needs, but no closer than this.
const AUTO = { min: 2, max: 16, margin: 44 };
const TILE = 256;
const DEFAULTS = { show_map: true, map_auto: false, map_zoom: 15, show_timer: true, show_earlier: true,
  hide_patient: false, full_height: false };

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
  .map i { position: absolute; width: 18px; height: 18px;
    margin: -12px 0 0 -12px; border: 3px solid #fff; border-radius: 50%; background: #c62828;
    box-shadow: 0 1px 4px rgb(0 0 0 / .5); }
  .map svg { position: absolute; width: 20px; height: 20px; padding: 4px; margin: -14px 0 0 -14px;
    border-radius: 50%; background: #fff; fill: #1565c0; box-shadow: 0 1px 4px rgb(0 0 0 / .5); }
  .credit { font-size: 11px; padding: 2px 16px 0; text-align: right;
    color: var(--secondary-text-color); }
  .text { padding: 8px 16px 0; }
  .text p { margin: 0 0 8px; overflow-wrap: anywhere; }
  .again-patient { margin: 4px 16px; padding: 8px 12px; border-left: 4px solid #f9a825;
    background: var(--secondary-background-color); overflow-wrap: anywhere; }
  .earlier { padding: 4px 16px 0; }
  .earlier h3 { font-size: 1em; margin: 0 0 4px; }
  .earlier p { margin: 0 0 4px; overflow-wrap: anywhere; }
  .foot { padding: 8px 16px 12px; font-size: 12px; color: var(--secondary-text-color); }
  .omega, .supervisory { --level: #1565c0; } .alpha { --level: #2e7d32; }
  .bravo, .still { --level: #fbc02d; --on: #212121; } .charlie { --level: #bf4c00; }
  .delta, .first-alarm { --level: #c62828; } .echo { --level: #6a1b9a; }
  /* A wall screen: everything in view at once, with text sized to fit. */
  :host([full]) { height: 100%; }
  :host([full]) ha-card { display: block; height: 100%; box-sizing: border-box; container-type: size; }
  .full { height: 100%; display: grid; grid-template: "words" auto "map" minmax(0, 1fr) / 100%; }
  .full.plain { grid-template: "words" 100% / 100%; }
  .full .words { grid-area: words; min-width: 0; min-height: 0; overflow: hidden;
    font-size: calc(22px * var(--fit, 1)); }
  .full .side { grid-area: map; min-height: 0; display: flex; flex-direction: column; }
  .full .map { flex: 1; height: auto; min-height: 0; }
  .full .band { padding: .7em 1em; }
  .full .top, .full .again, .full .muted { font-size: .85em; }
  .full h2 { font-size: 1.7em; } .full .timer { font-size: 3.2em; line-height: 1.1; }
  .full .age { font-size: 1.2em; }
  .full .place { padding: .6em 1em; font-size: 1.2em; }
  .full .place svg { width: 1.3em; height: 1.3em; }
  .full .text, .full .earlier { padding: .5em 1em 0; } .full .again-patient { margin: .4em 1em; }
  .full .earlier p { font-size: .9em; } .full .foot { padding: .7em 1.43em; font-size: .7em; }
  .full .none-yet { height: 100%; display: grid; place-content: center; text-align: center;
    padding: 1em; box-sizing: border-box; font-size: 28px; }
  @container (min-aspect-ratio: 1/1) {
    .full:not(.plain) { grid-template: "words map" 100% / 46% 54%; }
  }
  @container (max-width: 600px) { .full .words { font-size: calc(16px * var(--fit, 1)); } }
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

const icon = (size, d) => {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  for (const [name, value] of Object.entries({ viewBox: "0 0 24 24", width: size, height: size,
    "aria-hidden": "true" })) svg.setAttribute(name, value);
  const path = document.createElementNS(svg.namespaceURI, "path");
  path.setAttribute("d", d);
  svg.append(path);
  return svg;
};

// A place on the world map, both ways from 0 to 1.
const onMap = (latitude, longitude) => ({ x: (longitude + 180) / 360,
  y: (1 - Math.asinh(Math.tan(latitude * Math.PI / 180)) / Math.PI) / 2 });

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
  if (answer.status === 403) throw Object.assign(new Error("Refused"), { code: "unauthorized" });
  if (!answer.ok) throw new Error(`HTTP ${answer.status}`);
  return answer.json();
}

class FirePagesCard extends HTMLElement {
  setConfig(config) {
    this._config = { ...DEFAULTS, ...config };
    const zoom = Math.round(Number(this._config.map_zoom)) || DEFAULTS.map_zoom;
    this._config.map_zoom = Math.min(ZOOM.max, Math.max(ZOOM.min, zoom));
    this.toggleAttribute("full", Boolean(this._config.full_height));
    if (!this.shadowRoot) {
      this._sizes = new ResizeObserver(() => this._resized());
      if (this.isConnected) this._sizes.observe(this);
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
    this._sizes?.observe(this);
  }

  disconnectedCallback() {
    clearInterval(this._poll);
    clearInterval(this._ticker);
    this._sizes?.disconnect();
  }

  getCardSize() { return this._config?.show_map ? 6 : 3; }

  getGridOptions() { return { columns: 12, min_columns: 6, rows: "auto" }; }

  static getStubConfig() { return { ...DEFAULTS }; }

  static getConfigForm() {
    const names = { show_map: "Show the map", map_auto: "Auto zoom", map_zoom: "Map zoom",
      show_timer: "Show a timer counting up", show_earlier: "Show recent calls to the same address",
      hide_patient: "Hide patient details",
      full_height: "Fill the screen" };
    const map = { field: "show_map", operator: "not_eq", value: false };
    const visible = { map_auto: map, map_zoom: { condition: "and",
      conditions: [map, { field: "map_auto", operator: "not_eq", value: true }] } };
    const help = {
      map_auto: "Fits both your home and the call on the map.",
      map_zoom: "Higher is closer: 17 shows the street, 15 the neighborhood, 12 the town and 10 the whole area.",
      show_timer: "Counts from the first page while the call is recent. Without it, the card says how long ago the call was.",
      show_earlier: "From the last 12 months, below the current call, when there is space.",
      hide_patient: "For shared screens. Hides the age, complaint and details. The address stays.",
      full_height: "For a wall screen: use it in a view of type Panel. Text is larger, and nothing opens on a tap.",
    };
    return {
      schema: Object.keys(names).map((name) => ({ name,
        ...(visible[name] && { visible: visible[name] }),
        ...(name === "map_zoom" ? {
          default: DEFAULTS.map_zoom,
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
    const card = this.shadowRoot.querySelector("ha-card");
    card.replaceChildren(...(this._config.full_height ? [this._full()] : this._parts()));
    this._tick();
    this._resized();
  }

  /* The same parts, the map beside or below the words. */
  _full() {
    const parts = this._parts();
    if (!this._data?.call) {
      parts[0].className = "none-yet";
      return el("div", { className: "full plain" }, ...parts);
    }
    const side = parts.filter((part) => part.matches(".map, .credit"));
    return el("div", { className: `full ${side.length ? "" : "plain"}` },
      el("div", { className: "words" }, ...parts.filter((part) => !side.includes(part))),
      side.length && el("div", { className: "side" }, ...side));
  }

  _resized() {
    const words = this.shadowRoot.querySelector(".words");
    if (words) {
      // Nobody scrolls a wall screen, so long details get smaller text.
      const full = words.parentElement;
      const fits = () => words.scrollHeight <= words.clientHeight + 1
        && words.offsetHeight <= full.clientHeight * (full.clientWidth >= full.clientHeight
          || full.classList.contains("plain") ? 1 : 0.65);
      // The current call has the space first; earlier ones get what is left.
      const earlier = words.querySelector(".earlier");
      const rows = earlier ? [...earlier.children].slice(1) : [];
      if (earlier) for (const node of [earlier, ...rows]) node.hidden = true;
      for (let size = 1; size >= 0.5; size -= 0.05) {
        words.style.setProperty("--fit", size.toFixed(2));
        if (fits()) break;
      }
      for (const row of rows) {
        earlier.hidden = row.hidden = false;
        if (fits()) continue;
        row.hidden = true;
        earlier.hidden = row === rows[0];
        break;
      }
    }
    const map = this.shadowRoot.querySelector(".map");
    if (map) this._fill(map);
  }

  _parts() {
    const note = (textContent) => el("div", { className: "foot", textContent });
    const trouble = {
      unauthorized: "Sign in to Home Assistant to see fire calls.",
      unreachable: "Fire Pages can't be reached.",
    }[this._problem];
    if (!this._data) return [note(trouble || "Loading the latest call…")];
    const { call, recent, reading } = this._data;
    if (!call) return [note(trouble || (reading ? "A page is being read…" : "No calls yet."))];
    const started = new Date(call.started);
    // "No EMD" is said in words only.
    const level = call.level && call.level !== "No EMD" ? call.level.toLowerCase().replace(" ", "-") : "none";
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
    const unknown = call.latitude === null && !call.failed;
    if (call.maps_url || unknown) parts.push(this._place(call, unknown && "Unknown location"));
    if (call.same_patient.length) {
      parts.push(el("div", { className: "again-patient" },
        el("strong", { textContent: "Possible repeat patient" }),
        el("div", { textContent: `Same room, ${this._line({ ...call.same_patient[0], room: "" })}` })));
    }
    if (this._config.show_map && call.latitude !== null) parts.push(...this._map(call));
    const lines = [!call.address && call.room,
      call.cross_streets && `Cross streets: ${call.cross_streets}`,
      call.mutual_aid && `Mutual aid${call.aid_to ? ` to ${call.aid_to}` : ""}`, ...call.details];
    if (lines.some(Boolean)) {
      parts.push(el("div", { className: "text" },
        ...lines.filter(Boolean).map((textContent) => el("p", { textContent }))));
    }
    if (this._config.show_earlier && call.earlier.length) {
      const wide = this._config.full_height;
      parts.push(el("div", { className: "earlier" },
        el("h3", { textContent: "Recent calls here" }),
        ...call.earlier.slice(0, wide ? 5 : 3).map((other) => el("p", {
          textContent: this._line(other) }))));
    }
    parts.push(note("From a machine transcript. Your official alert comes first."));
    return parts;
  }

  _line({ started, title, level, room }) {
    const at = new Date(started);
    const date = at.toLocaleDateString([], { month: "short", day: "numeric",
      ...(at.getFullYear() !== new Date().getFullYear() && { year: "numeric" }) });
    return [`${date}: ${title}`, level, room].filter(Boolean).join(" · ");
  }

  _link(call, className, ...kids) {
    // A wall screen has no way back from another page.
    if (this._config.full_height || !call.maps_url) return el("div", { className }, ...kids);
    return el("a", { className, href: call.maps_url, target: "_blank",
      rel: "noopener noreferrer" }, ...kids);
  }

  _place(call, unknown) {
    const pin = icon(22, "M12 2a7 7 0 0 0-7 7c0 5.2 7 13 7 13s7-7.8 7-13a7 7 0 0 0-7-7Z"
      + "m0 9.5a2.5 2.5 0 1 1 0-5 2.5 2.5 0 0 1 0 5Z");
    const address = [call.address || unknown || "Place set by hand",
      call.address && call.room].filter(Boolean).join(", ");
    return this._link(call, "place", pin,
      el("div", {}, call.business && el("strong", { textContent: call.business }),
        el(call.business ? "span" : "strong", { textContent: address }),
        call.address && unknown && el("div", { className: "muted", textContent: unknown }),
        call.address && !call.address_sure && el("div", { className: "muted",
          textContent: "The address may be misheard." })),
      !this._config.full_height && call.maps_url
        && el("span", { className: "muted", textContent: "Map ›" }));
  }

  _map(call) {
    const map = this._link(call, "map");
    map.setAttribute("aria-label", this._config.full_height ? "Map of the call" : "Open the map");
    if (this._config.full_height) map.setAttribute("role", "img");
    const { latitude, longitude } = this._hass?.config || {};
    const home = this._config.map_auto && Number.isFinite(latitude) && Number.isFinite(longitude);
    map.call = onMap(call.latitude, call.longitude);
    map.home = home ? onMap(latitude, longitude) : null;
    return [map, el("div", { className: "credit" }, "© ", this._config.full_height ? "OpenStreetMap" : el("a", {
      href: "https://www.openstreetmap.org/copyright", target: "_blank",
      rel: "noopener noreferrer", textContent: "OpenStreetMap" }))];
  }

  /* Draws the map for the size it has on the screen. */
  _fill(map) {
    const [width, height] = [map.clientWidth, map.clientHeight];
    if (!width || !height || map.drawn === `${width}x${height}`) return;
    map.drawn = `${width}x${height}`;
    const { call, home } = map;
    let zoom = this._config.map_zoom;
    let middle = call;
    if (home) {
      middle = { x: (call.x + home.x) / 2, y: (call.y + home.y) / 2 };
      // Each step in doubles the distance between the two on the screen.
      const room = (space, apart) => Math.log2(
        Math.max(1, space - 2 * AUTO.margin) / (Math.abs(apart) * TILE));
      const fit = Math.min(room(width, call.x - home.x), room(height, call.y - home.y));
      zoom = Math.min(AUTO.max, Math.max(AUTO.min, Math.floor(fit)));
    }
    const count = 2 ** zoom;
    const [left, top] = [middle.x * count * TILE - width / 2, middle.y * count * TILE - height / 2];
    const at = (node, place) => {
      node.style.left = `${Math.round(place.x * count * TILE - left)}px`;
      node.style.top = `${Math.round(place.y * count * TILE - top)}px`;
      return node;
    };
    const parts = [];
    for (let col = Math.floor(left / TILE); col * TILE < left + width; col += 1) {
      for (let row = Math.max(0, Math.floor(top / TILE)); row < count && row * TILE < top + height; row += 1) {
        parts.push(at(el("img", { alt: "", referrerPolicy: "strict-origin-when-cross-origin",
          src: `https://tile.openstreetmap.org/${zoom}/${((col % count) + count) % count}/${row}.png` }),
        { x: col / count, y: row / count }));
      }
    }
    if (home) parts.push(at(icon(20, "M12 3 2 12h3v8h5v-6h4v6h5v-8h3Z"), home));
    parts.push(at(document.createElement("i"), call));
    map.replaceChildren(...parts);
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
