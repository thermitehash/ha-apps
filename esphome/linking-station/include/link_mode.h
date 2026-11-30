// Linking station mode logic: Kroger mode, link mode and the "already in
// stock" session started by the printed mode card.
//
// Pure C++17 with no ESPHome dependencies, so the behaviour is unit-tested on
// the host (tests/test_link_mode.cpp). kroger-scanner.yaml includes it
// (esphome: includes:) and its lambdas only call into this class.
//
//   Kroger mode ──double-click──▶ link mode ──scan IN-STOCK card──▶ link mode
//        ▲                         (blue pulse)  ◀──scan card again── + in-stock
//        └── double-click / 60 s idle ──────────────────────────────  (amber pulse)
//
//   Kroger mode ──"Unload on/off"────▶ Unload (slow green pulse)
//               ──"Stock-take on/off"▶ Stock-take (slow amber pulse)
//               ──"Link tags on/off"─▶ link mode (blue pulse)
//        ▲
//        └── single press (fixed) / the same action again / idle / hub "off"
//
// Button gestures (0.5.0) are user-selectable: six gestures (single, double,
// triple, quadruple press, short hold, long hold), each mapped to one of
// nine actions (ButtonMap). Gestures are recognized by Buttons (press /
// release / tick, host-tested) and resolved by resolve(): a single press
// inside Unload / Link / Stock-take always leaves it, whatever it's mapped to.
//
// In Unload and Stock-take every product barcode goes to Pantry Hub
// (pantry_hub/linking/<station>/scan); nothing is added to the Kroger cart.
//
// The in-stock session ends whenever link mode ends, and every barcode linked
// while it is active is published with "in_stock": true.
//
// Counted session (Pantry Hub "Just bought" → Tag them): the hub publishes
// linking/<station>/start {"barcode", "count"}; the station enters link mode
// (same blue pulse) and scans one tag per tap until the hub's result says
// remaining = 0, or reports a timeout / error. Scanning a barcode, leaving
// link mode, or the 60 s idle timeout ends it.
#pragma once

#include <cstdint>
#include <string>

namespace link_mode {

// QR payload printed on docs/mode-card-in-stock.{png,pdf}.
constexpr const char *IN_STOCK_CARD = "PANTRY-HUB:IN-STOCK";

enum class ScanKind { PRODUCT, IN_STOCK_CARD, IGNORED };

struct Scan {
  ScanKind kind = ScanKind::IGNORED;
  std::string code;  // digits only, for PRODUCT
};

// What the firmware should do with a scan.
enum class Action {
  KROGER_SCAN,        // Kroger mode: kroger_restock.scan_upc
  LINK_BARCODE,       // link mode: publish barcode (+ in_stock if session)
  SESSION_ON,         // card scanned in link mode: session started
  SESSION_OFF,        // card scanned again: session ended
  CARD_OUTSIDE_LINK,  // card scanned in Kroger mode: ignored (amber blink)
  UNLOAD_BARCODE,     // Unload mode: publish to Pantry Hub, never the cart
  STOCKTAKE_BARCODE,  // Stock-take mode: publish to Pantry Hub, never the cart
  IGNORED,            // QR on packaging, too short, … (amber blink)
};

struct Rgb {
  float r, g, b;
  bool on;
  bool slow = false;  // slow pulse (Unload, Stock-take)
};

// Strip CR/LF/spaces at both ends.
inline std::string trim(const std::string &raw) {
  size_t a = 0, b = raw.size();
  while (a < b && (raw[a] == '\r' || raw[a] == '\n' || raw[a] == ' ')) a++;
  while (b > a && (raw[b - 1] == '\r' || raw[b - 1] == '\n' || raw[b - 1] == ' ')) b--;
  return raw.substr(a, b - a);
}

inline bool iequals(const std::string &a, const char *b) {
  size_t i = 0;
  for (; i < a.size() && b[i] != '\0'; i++) {
    char x = a[i], y = b[i];
    if (x >= 'a' && x <= 'z') x = static_cast<char>(x - 'a' + 'A');
    if (y >= 'a' && y <= 'z') y = static_cast<char>(y - 'a' + 'A');
    if (x != y) return false;
  }
  return i == a.size() && b[i] == '\0';
}

// Classify the bytes of one scan (as the M14 sent them).
inline Scan classify(const std::string &raw) {
  Scan scan;
  std::string text = trim(raw);
  if (iequals(text, IN_STOCK_CARD)) {
    scan.kind = ScanKind::IN_STOCK_CARD;
    return scan;
  }
  // Product codes: digits only (UPC/EAN/PLU); spaces and dashes are allowed
  // separators, anything else (QR codes on packaging) is ignored.
  for (char c : text) {
    if (c >= '0' && c <= '9') {
      scan.code += c;
    } else if (c != ' ' && c != '-') {
      scan.code.clear();
      return scan;  // IGNORED
    }
  }
  if (scan.code.size() >= 4) {
    scan.kind = ScanKind::PRODUCT;
  } else {
    scan.code.clear();
  }
  return scan;
}

// The station's modes. Kroger mode is the default; the others are entered
// by button gestures (or by Pantry Hub) and always return to Kroger mode.
enum class Mode { KROGER, LINK, UNLOAD, STOCKTAKE };

class State {
 public:
  Mode mode() const { return mode_; }
  bool link_mode() const { return mode_ == Mode::LINK; }
  bool unload() const { return mode_ == Mode::UNLOAD; }
  bool stocktake() const { return mode_ == Mode::STOCKTAKE; }
  bool in_stock() const { return link_mode() && in_stock_; }

  // MQTT name of the mode (pantry_hub/linking/<station>/mode_state).
  const char *mode_name() const {
    switch (mode_) {
      case Mode::LINK: return "link";
      case Mode::UNLOAD: return "unload";
      case Mode::STOCKTAKE: return "stocktake";
      case Mode::KROGER:
      default: return "kroger";
    }
  }

  void enter_link() {
    mode_ = Mode::LINK;
    in_stock_ = false;
  }
  void enter_unload() { set_scan_mode(Mode::UNLOAD); }
  void enter_stocktake() { set_scan_mode(Mode::STOCKTAKE); }
  // Back to Kroger mode from anywhere (double-click, click, idle timeout).
  // Always ends the in-stock and counted sessions.
  void exit_link() {
    mode_ = Mode::KROGER;
    in_stock_ = false;
    counted_ = 0;
    resume_ = Mode::KROGER;
  }

  // Pantry Hub's mode command: "unload", "stocktake" or "off".
  // Returns whether the mode changed.
  bool set_mode_from_hub(const std::string &name) {
    Mode before = mode_;
    if (name == "unload") {
      enter_unload();
    } else if (name == "stocktake") {
      enter_stocktake();
    } else if (name == "off") {
      if (mode_ == Mode::UNLOAD || mode_ == Mode::STOCKTAKE) exit_link();
    }
    return mode_ != before;
  }

  // Counted session started by the hub. Enters link mode; count < 1 ignored.
  // From Unload / Stock-take it returns there when the session ends.
  // Returns whether a session is now running.
  bool start_counted(int count) {
    if (count < 1) return false;
    if (mode_ == Mode::UNLOAD || mode_ == Mode::STOCKTAKE) resume_ = mode_;
    if (!link_mode()) {
      bool keep = in_stock_;
      enter_link();
      in_stock_ = keep;
    }
    counted_ = count;
    return true;
  }
  bool counted() const { return link_mode() && counted_ > 0; }
  int counted_remaining() const { return counted() ? counted_ : 0; }

  // A hub result arrived. Returns true when the station should scan for the
  // next tag (counted session still running), false when it is over.
  bool on_result(const std::string &status, int remaining) {
    if (!counted()) return false;
    bool tap_ok = status == "linked" || status == "tag_already_linked";
    if (!tap_ok || remaining < 1) {
      counted_ = 0;
      if (resume_ != Mode::KROGER) {
        mode_ = resume_;  // back to Unload / Stock-take
        resume_ = Mode::KROGER;
      }
      return false;
    }
    counted_ = remaining;
    return true;
  }
  // Double-click. Returns the new link-mode state.
  bool toggle_link() {
    if (link_mode()) {
      exit_link();
    } else {
      enter_link();
    }
    return link_mode();
  }

  // "Unload on/off" / "Stock-take on/off": enter the mode, or leave it when
  // already there. Returns whether the mode is on afterwards.
  bool toggle_unload() {
    if (mode_ == Mode::UNLOAD) {
      exit_link();
      return false;
    }
    enter_unload();
    return true;
  }
  bool toggle_stocktake() {
    if (mode_ == Mode::STOCKTAKE) {
      exit_link();
      return false;
    }
    enter_stocktake();
    return true;
  }
  // Any of Unload / Link / Stock-take (a single press leaves them).
  bool in_mode() const { return mode_ != Mode::KROGER; }

  Action on_scan(const Scan &scan) {
    switch (scan.kind) {
      case ScanKind::IN_STOCK_CARD:
        if (!link_mode()) return Action::CARD_OUTSIDE_LINK;
        in_stock_ = !in_stock_;
        return in_stock_ ? Action::SESSION_ON : Action::SESSION_OFF;
      case ScanKind::PRODUCT:
        // Unload / Stock-take never reach the Kroger cart.
        if (mode_ == Mode::UNLOAD) return Action::UNLOAD_BARCODE;
        if (mode_ == Mode::STOCKTAKE) return Action::STOCKTAKE_BARCODE;
        if (!link_mode()) return Action::KROGER_SCAN;
        counted_ = 0;  // a barcode starts a normal link (hub replaces the session)
        resume_ = Mode::KROGER;
        return Action::LINK_BARCODE;
      case ScanKind::IGNORED:
      default:
        return Action::IGNORED;
    }
  }

  // Idle LED: off in Kroger mode; dim blue pulse in link mode (amber with an
  // in-stock session); slow green pulse in Unload; slow amber pulse in
  // Stock-take.
  Rgb idle_color() const {
    switch (mode_) {
      case Mode::LINK:
        if (in_stock_) return {1.0f, 0.55f, 0.0f, true};
        return {0.0f, 0.2f, 1.0f, true};
      case Mode::UNLOAD: return {0.0f, 1.0f, 0.2f, true, true};
      case Mode::STOCKTAKE: return {1.0f, 0.45f, 0.0f, true, true};
      case Mode::KROGER:
      default: return {0.0f, 0.0f, 0.0f, false};
    }
  }

  // Back to Kroger mode after this long without activity (0: never).
  uint32_t idle_timeout_ms() const {
    switch (mode_) {
      case Mode::LINK: return 60000;
      case Mode::UNLOAD:
      case Mode::STOCKTAKE: return 180000;
      case Mode::KROGER:
      default: return 0;
    }
  }

 private:
  void set_scan_mode(Mode m) {
    mode_ = m;
    in_stock_ = false;
    counted_ = 0;
    resume_ = Mode::KROGER;
  }

  Mode mode_ = Mode::KROGER;
  bool in_stock_ = false;
  int counted_ = 0;  // units still to tag in a counted session
  Mode resume_ = Mode::KROGER;  // mode to return to after a counted session
};

// ---------------------------------------------------------------------------
// Button gestures and actions (0.5.0)
// ---------------------------------------------------------------------------

enum class Gesture { SINGLE = 0, DOUBLE, TRIPLE, QUADRUPLE, SHORT_HOLD, LONG_HOLD };
constexpr int GESTURE_COUNT = 6;

enum class ButtonAction {
  NOTHING = 0,
  STATUS,              // flash green / red: Wi-Fi, HA, MQTT, Kroger Restock
  UNLOAD,              // Unload on/off
  LINK,                // Link tags on/off (needs the RFID reader)
  STOCKTAKE,           // Stock-take on/off
  PRINT_LIST,          // kroger_restock.print_list on the receipt printer
  PRINT_INSTRUCTIONS,  // how-to sheet with the current button settings
  SYNC,                // kroger_restock.sync + check_stock now
  EVENT,               // HA event esphome.kroger_scanner_button {gesture}
};
constexpr int ACTION_COUNT = 9;

// MQTT / JSON keys, and the names shown in Home Assistant (select options).
inline const char *gesture_key(Gesture g) {
  static const char *const keys[] = {"single", "double", "triple", "quadruple", "short_hold", "long_hold"};
  return keys[static_cast<int>(g)];
}
inline const char *gesture_label(Gesture g) {
  static const char *const names[] = {"Single press", "Double press", "Triple press",
                                      "Quadruple press", "Short hold", "Long hold"};
  return names[static_cast<int>(g)];
}
inline const char *action_key(ButtonAction a) {
  static const char *const keys[] = {"nothing", "status", "unload", "link", "stocktake",
                                     "print_list", "print_instructions", "sync", "event"};
  return keys[static_cast<int>(a)];
}
inline const char *action_label(ButtonAction a) {
  static const char *const names[] = {"Nothing", "Status check", "Unload on/off", "Link tags on/off",
                                      "Stock-take on/off", "Print grocery list", "Print instructions",
                                      "Sync Kroger cart now", "Send event to HA"};
  return names[static_cast<int>(a)];
}
// Key or label → action; false when unknown (the mapping is left unchanged).
inline bool parse_action(const std::string &text, ButtonAction *out) {
  for (int i = 0; i < ACTION_COUNT; i++) {
    auto a = static_cast<ButtonAction>(i);
    if (text == action_key(a) || text == action_label(a)) {
      *out = a;
      return true;
    }
  }
  return false;
}
inline bool parse_gesture(const std::string &text, Gesture *out) {
  for (int i = 0; i < GESTURE_COUNT; i++) {
    auto g = static_cast<Gesture>(i);
    if (text == gesture_key(g) || text == gesture_label(g)) {
      *out = g;
      return true;
    }
  }
  return false;
}

// Which action each gesture runs. Duplicates are allowed.
struct ButtonMap {
  ButtonAction actions[GESTURE_COUNT];
  ButtonMap() { reset(); }
  void reset() {
    actions[0] = ButtonAction::STATUS;              // single
    actions[1] = ButtonAction::UNLOAD;              // double
    actions[2] = ButtonAction::LINK;                // triple
    actions[3] = ButtonAction::PRINT_INSTRUCTIONS;  // quadruple
    actions[4] = ButtonAction::PRINT_LIST;          // short hold
    actions[5] = ButtonAction::STOCKTAKE;           // long hold
  }
  static ButtonAction default_for(Gesture g) { return ButtonMap().get(g); }
  ButtonAction get(Gesture g) const { return actions[static_cast<int>(g)]; }
  void set(Gesture g, ButtonAction a) { actions[static_cast<int>(g)] = a; }
};

// What a recognized gesture does in the current mode. Fixed rule: a single
// press inside Unload / Link / Stock-take always leaves it (cyan flash).
struct Resolved {
  bool exit_mode = false;
  ButtonAction action = ButtonAction::NOTHING;
};
inline Resolved resolve(Gesture g, Mode mode, const ButtonMap &map) {
  Resolved r;
  if (g == Gesture::SINGLE && mode != Mode::KROGER) {
    r.exit_mode = true;
    return r;
  }
  r.action = map.get(g);
  return r;
}

// Hold thresholds: short 1–5 s, long 2–15 s, long always > short + 1 s.
constexpr float SHORT_HOLD_MIN_S = 1.0f, SHORT_HOLD_MAX_S = 5.0f;
constexpr float LONG_HOLD_MIN_S = 2.0f, LONG_HOLD_MAX_S = 15.0f;
constexpr float HOLD_GAP_S = 1.0f;
constexpr float DEFAULT_SHORT_HOLD_S = 2.0f, DEFAULT_LONG_HOLD_S = 5.0f;

struct Thresholds {
  float short_s = DEFAULT_SHORT_HOLD_S;
  float long_s = DEFAULT_LONG_HOLD_S;
};
inline float clampf(float v, float lo, float hi) { return v < lo ? lo : (v > hi ? hi : v); }
// Apply a new short-hold time: the long-hold time moves up if needed.
inline Thresholds with_short(Thresholds t, float short_s) {
  t.short_s = clampf(short_s, SHORT_HOLD_MIN_S, SHORT_HOLD_MAX_S);
  if (t.long_s < t.short_s + HOLD_GAP_S) t.long_s = t.short_s + HOLD_GAP_S;
  return t;
}
// Apply a new long-hold time: the short-hold time moves down if needed.
inline Thresholds with_long(Thresholds t, float long_s) {
  t.long_s = clampf(long_s, LONG_HOLD_MIN_S, LONG_HOLD_MAX_S);
  if (t.short_s > t.long_s - HOLD_GAP_S) t.short_s = clampf(t.long_s - HOLD_GAP_S, SHORT_HOLD_MIN_S, SHORT_HOLD_MAX_S);
  if (t.long_s < t.short_s + HOLD_GAP_S) t.long_s = t.short_s + HOLD_GAP_S;
  return t;
}

// Multi-press timing. A tap is a press released within TAP_MAX_MS; the next
// tap must start within GAP_MS of the last release. GAP_MS is the delay a
// single press waits for (it can't fire before a double is ruled out); the
// fourth tap fires at once (nothing longer exists). Measured presses run
// ~80–180 ms with 120–300 ms gaps when pressing four times quickly, so
// 400 ms leaves room without making a single press feel slow.
constexpr uint32_t TAP_MAX_MS = 500;
constexpr uint32_t GAP_MS = 400;
constexpr uint32_t DEBOUNCE_MS = 25;  // presses shorter than this are bounce

// What the LED shows while the button is held: white once the short-hold
// time is reached, amber at the long-hold time. The colour on release is
// the gesture taken.
enum class HoldStage { NONE, SHORT, LONG };

struct ButtonEvent {
  enum Kind { NONE, GESTURE, STAGE } kind = NONE;
  Gesture gesture = Gesture::SINGLE;
  HoldStage stage = HoldStage::NONE;
  static ButtonEvent none() { return {}; }
  static ButtonEvent of(Gesture g) {
    ButtonEvent e;
    e.kind = GESTURE;
    e.gesture = g;
    return e;
  }
  static ButtonEvent at(HoldStage s) {
    ButtonEvent e;
    e.kind = STAGE;
    e.stage = s;
    return e;
  }
};

// Gesture recognizer: feed press / release edges and call tick() often
// (every 10–25 ms). Times are millis(); wrap-safe.
class Buttons {
 public:
  void set_thresholds(Thresholds t) { t_ = t; }
  Thresholds thresholds() const { return t_; }
  bool pressed() const { return down_; }

  ButtonEvent on_press(uint32_t now) {
    if (down_) return ButtonEvent::none();
    down_ = true;
    pressed_at_ = now;
    stage_ = HoldStage::NONE;
    return ButtonEvent::none();
  }

  ButtonEvent on_release(uint32_t now) {
    if (!down_) return ButtonEvent::none();
    down_ = false;
    uint32_t held = now - pressed_at_;
    if (held < DEBOUNCE_MS) return ButtonEvent::none();
    if (held <= TAP_MAX_MS) {
      taps_++;
      released_at_ = now;
      if (taps_ >= 4) {  // quadruple: nothing longer to wait for
        taps_ = 0;
        return ButtonEvent::of(Gesture::QUADRUPLE);
      }
      return ButtonEvent::none();
    }
    // A hold (taps before it are dropped). Released before the short-hold
    // time: nothing (fixed rule).
    taps_ = 0;
    HoldStage s = stage_;
    stage_ = HoldStage::NONE;
    if (s == HoldStage::LONG) return ButtonEvent::of(Gesture::LONG_HOLD);
    if (s == HoldStage::SHORT) return ButtonEvent::of(Gesture::SHORT_HOLD);
    return ButtonEvent::none();
  }

  ButtonEvent tick(uint32_t now) {
    if (down_) {
      uint32_t held = now - pressed_at_;
      if (held > TAP_MAX_MS) taps_ = 0;  // becoming a hold
      if (stage_ != HoldStage::LONG && held >= ms(t_.long_s)) {
        stage_ = HoldStage::LONG;
        return ButtonEvent::at(stage_);
      }
      if (stage_ == HoldStage::NONE && held >= ms(t_.short_s)) {
        stage_ = HoldStage::SHORT;
        return ButtonEvent::at(stage_);
      }
      return ButtonEvent::none();
    }
    if (taps_ > 0 && now - released_at_ >= GAP_MS) {
      int n = taps_;
      taps_ = 0;
      return ButtonEvent::of(static_cast<Gesture>(n - 1));  // 1→SINGLE … 3→TRIPLE
    }
    return ButtonEvent::none();
  }

 private:
  static uint32_t ms(float s) { return static_cast<uint32_t>(s * 1000.0f + 0.5f); }
  Thresholds t_;
  bool down_ = false;
  uint32_t pressed_at_ = 0;
  uint32_t released_at_ = 0;
  int taps_ = 0;
  HoldStage stage_ = HoldStage::NONE;
};

// The button mapping as one JSON object (retained on MQTT
// pantry_hub/linking/<station>/buttons): gesture keys → action keys, plus
// the thresholds and whether the RFID reader answered.
inline std::string fmt1(float v) {
  int tenths = static_cast<int>(v * 10.0f + 0.5f);
  std::string out = std::to_string(tenths / 10);
  out += '.';
  out += static_cast<char>('0' + tenths % 10);
  return out;
}
inline std::string mapping_json(const ButtonMap &map, Thresholds t, bool rfid, const char *version) {
  std::string out = "{";
  for (int i = 0; i < GESTURE_COUNT; i++) {
    auto g = static_cast<Gesture>(i);
    out += "\"";
    out += gesture_key(g);
    out += "\":\"";
    out += action_key(map.get(g));
    out += "\",";
  }
  out += "\"short_hold_s\":" + fmt1(t.short_s) + ",\"long_hold_s\":" + fmt1(t.long_s);
  out += std::string(",\"rfid\":") + (rfid ? "true" : "false");
  out += std::string(",\"version\":\"") + version + "\"}";
  return out;
}

// Shared instances (function-local statics: ESPHome globals can't hold
// custom class types).
inline ButtonMap &buttons_map() {
  static ButtonMap instance;
  return instance;
}
inline Buttons &buttons() {
  static Buttons instance;
  return instance;
}

// The station's single mode state (one instance per firmware image).
// A function-local static avoids ESPHome globals, which don't support
// custom class types.
inline State &state() {
  static State instance;
  return instance;
}

}  // namespace link_mode
