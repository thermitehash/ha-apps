// Host unit tests for the 0.5.0 button gestures, mapping and fixed rules.
//   g++ -std=c++17 -Wall -Wextra -Werror -I../include test_buttons.cpp && ./a.out
#include <cassert>
#include <cstdio>
#include <string>
#include <vector>

#include "link_mode.h"

using namespace link_mode;

// Drive a Buttons recognizer with a press/release script, ticking every
// 10 ms like the firmware's interval, and collect what it reports.
struct Sim {
  Buttons b;
  uint32_t now = 1000;
  std::vector<ButtonEvent> events;
  void tick_for(uint32_t ms) {
    for (uint32_t i = 0; i < ms; i += 10) {
      now += 10;
      add(b.tick(now));
    }
  }
  void add(ButtonEvent e) {
    if (e.kind != ButtonEvent::NONE) events.push_back(e);
  }
  void press(uint32_t hold_ms) {
    add(b.on_press(now));
    tick_for(hold_ms);
    add(b.on_release(now));
  }
  std::vector<Gesture> gestures() const {
    std::vector<Gesture> out;
    for (auto &e : events)
      if (e.kind == ButtonEvent::GESTURE) out.push_back(e.gesture);
    return out;
  }
  std::vector<HoldStage> stages() const {
    std::vector<HoldStage> out;
    for (auto &e : events)
      if (e.kind == ButtonEvent::STAGE) out.push_back(e.stage);
    return out;
  }
};

static std::vector<Gesture> taps(int n, uint32_t press_ms, uint32_t gap_ms) {
  Sim s;
  for (int i = 0; i < n; i++) {
    s.press(press_ms);
    if (i + 1 < n) s.tick_for(gap_ms);
  }
  s.tick_for(1000);
  return s.gestures();
}

int main() {
  // Defaults.
  ButtonMap m;
  assert(m.get(Gesture::SINGLE) == ButtonAction::STATUS);
  assert(m.get(Gesture::DOUBLE) == ButtonAction::UNLOAD);
  assert(m.get(Gesture::TRIPLE) == ButtonAction::LINK);
  assert(m.get(Gesture::QUADRUPLE) == ButtonAction::PRINT_INSTRUCTIONS);
  assert(m.get(Gesture::SHORT_HOLD) == ButtonAction::PRINT_LIST);
  assert(m.get(Gesture::LONG_HOLD) == ButtonAction::STOCKTAKE);

  // Any gesture can take any action; duplicates allowed; reset restores.
  m.set(Gesture::QUADRUPLE, ButtonAction::UNLOAD);
  m.set(Gesture::LONG_HOLD, ButtonAction::EVENT);
  assert(m.get(Gesture::DOUBLE) == m.get(Gesture::QUADRUPLE));
  m.reset();
  assert(m.get(Gesture::QUADRUPLE) == ButtonAction::PRINT_INSTRUCTIONS);
  assert(ButtonMap::default_for(Gesture::SHORT_HOLD) == ButtonAction::PRINT_LIST);

  // Keys and labels both parse; unknown text leaves the value alone.
  ButtonAction a = ButtonAction::NOTHING;
  assert(parse_action("print_list", &a) && a == ButtonAction::PRINT_LIST);
  assert(parse_action("Sync Kroger cart now", &a) && a == ButtonAction::SYNC);
  assert(!parse_action("Make coffee", &a) && a == ButtonAction::SYNC);
  for (int i = 0; i < ACTION_COUNT; i++) {
    auto x = static_cast<ButtonAction>(i);
    ButtonAction y;
    assert(parse_action(action_key(x), &y) && y == x);
    assert(parse_action(action_label(x), &y) && y == x);
  }
  Gesture g = Gesture::SINGLE;
  assert(parse_gesture("long_hold", &g) && g == Gesture::LONG_HOLD);
  assert(parse_gesture("Quadruple press", &g) && g == Gesture::QUADRUPLE);
  assert(!parse_gesture("quintuple", &g));

  // Fixed rule: a single press inside a mode always leaves it.
  ButtonMap d;
  for (Mode mode : {Mode::UNLOAD, Mode::LINK, Mode::STOCKTAKE}) {
    Resolved r = resolve(Gesture::SINGLE, mode, d);
    assert(r.exit_mode && r.action == ButtonAction::NOTHING);
    // Even when single press is mapped to that mode's own action.
    ButtonMap x;
    x.set(Gesture::SINGLE, ButtonAction::UNLOAD);
    assert(resolve(Gesture::SINGLE, mode, x).exit_mode);
    // Other gestures do what they're mapped to.
    Resolved dbl = resolve(Gesture::DOUBLE, mode, d);
    assert(!dbl.exit_mode && dbl.action == ButtonAction::UNLOAD);
  }
  Resolved normal = resolve(Gesture::SINGLE, Mode::KROGER, d);
  assert(!normal.exit_mode && normal.action == ButtonAction::STATUS);

  // Mode actions toggle: "Unload on/off" twice → back to normal; a single
  // press leaves; switching between modes works.
  State st;
  assert(st.toggle_unload() && st.in_mode());
  assert(st.toggle_stocktake() && st.stocktake());
  assert(!st.toggle_stocktake() && !st.in_mode());

  // Thresholds: defaults 2 s / 5 s; long always ≥ short + 1 s.
  Thresholds t;
  assert(t.short_s == 2.0f && t.long_s == 5.0f);
  t = with_short(t, 4.5f);
  assert(t.short_s == 4.5f && t.long_s == 5.5f);  // long pushed up
  t = with_long(t, 3.0f);
  assert(t.long_s == 3.0f && t.short_s == 2.0f);  // short pulled down
  t = with_long(t, 1.0f);  // below the minimum: clamped, gap kept
  assert(t.long_s >= t.short_s + HOLD_GAP_S && t.short_s >= SHORT_HOLD_MIN_S);
  assert(t.short_s == 1.0f && t.long_s == 2.0f);
  t = with_short(t, 9.0f);  // above max: clamped to 5
  assert(t.short_s == 5.0f && t.long_s == 6.0f);
  t = with_long(t, 99.0f);
  assert(t.long_s == 15.0f);

  // Multi-press: 1–4 quick presses → single … quadruple (typical and slow
  // human timing), exactly one gesture each.
  for (uint32_t press : {60u, 120u, 200u, 350u}) {
    for (uint32_t gap : {80u, 150u, 250u, 350u}) {
      for (int n = 1; n <= 4; n++) {
        auto got = taps(n, press, gap);
        assert(got.size() == 1);
        assert(got[0] == static_cast<Gesture>(n - 1));
      }
    }
  }
  // Single press fires GAP_MS after release (not slower).
  {
    Sim s;
    s.press(100);
    uint32_t released = s.now;
    while (s.gestures().empty()) s.tick_for(10);
    uint32_t delay = s.now - released;
    assert(delay >= GAP_MS && delay <= GAP_MS + 20);
  }
  // Quadruple fires on the 4th release, without waiting.
  {
    Sim s;
    for (int i = 0; i < 4; i++) {
      s.press(100);
      if (i < 3) s.tick_for(150);
    }
    assert(s.gestures().size() == 1 && s.gestures()[0] == Gesture::QUADRUPLE);
  }
  // A gap longer than the window splits presses: two singles.
  {
    auto got = taps(2, 100, GAP_MS + 50);
    assert(got.size() == 2 && got[0] == Gesture::SINGLE && got[1] == Gesture::SINGLE);
  }
  // Five quick presses: a quadruple, then a single (never lost or merged).
  {
    auto got = taps(5, 100, 150);
    assert(got.size() == 2 && got[0] == Gesture::QUADRUPLE && got[1] == Gesture::SINGLE);
  }
  // Bounce shorter than the debounce time is ignored.
  {
    Sim s;
    s.press(10);
    s.tick_for(1000);
    assert(s.gestures().empty());
  }

  // Holds with the default thresholds (2 s / 5 s).
  {
    Sim s;  // released before the short-hold time: nothing (fixed rule)
    s.press(1500);
    s.tick_for(1000);
    assert(s.gestures().empty() && s.stages().empty());
  }
  {
    Sim s;  // between short and long: white at 2 s, short hold on release
    s.press(3000);
    s.tick_for(1000);
    assert(s.stages().size() == 1 && s.stages()[0] == HoldStage::SHORT);
    assert(s.gestures().size() == 1 && s.gestures()[0] == Gesture::SHORT_HOLD);
  }
  {
    Sim s;  // past long: white, then amber, long hold on release
    s.press(6000);
    s.tick_for(1000);
    auto st2 = s.stages();
    assert(st2.size() == 2 && st2[0] == HoldStage::SHORT && st2[1] == HoldStage::LONG);
    assert(s.gestures().size() == 1 && s.gestures()[0] == Gesture::LONG_HOLD);
  }
  {
    Sim s;  // stage colours appear at the configured times
    s.b.set_thresholds(with_long(with_short(Thresholds{}, 1.0f), 3.0f));
    s.b.on_press(s.now);
    uint32_t start = s.now;
    uint32_t white = 0, amber = 0;
    for (int i = 0; i < 400; i++) {
      s.now += 10;
      ButtonEvent e = s.b.tick(s.now);
      if (e.kind == ButtonEvent::STAGE && e.stage == HoldStage::SHORT) white = s.now - start;
      if (e.kind == ButtonEvent::STAGE && e.stage == HoldStage::LONG) amber = s.now - start;
    }
    assert(white >= 1000 && white <= 1010);
    assert(amber >= 3000 && amber <= 3010);
    assert(s.b.on_release(s.now).gesture == Gesture::LONG_HOLD);
  }
  {
    Sim s;  // a tap then a hold: only the hold counts
    s.press(100);
    s.tick_for(150);
    s.press(2500);
    s.tick_for(1000);
    assert(s.gestures().size() == 1 && s.gestures()[0] == Gesture::SHORT_HOLD);
  }
  {
    Sim s;  // millis() wrap-around
    s.now = 0xFFFFFF00u;
    s.press(100);
    s.tick_for(1000);
    assert(s.gestures().size() == 1 && s.gestures()[0] == Gesture::SINGLE);
  }

  // Mapping JSON (retained MQTT message).
  ButtonMap j;
  j.set(Gesture::LONG_HOLD, ButtonAction::EVENT);
  std::string json = mapping_json(j, Thresholds{}, true, "0.5.0");
  assert(json ==
         "{\"single\":\"status\",\"double\":\"unload\",\"triple\":\"link\","
         "\"quadruple\":\"print_instructions\",\"short_hold\":\"print_list\","
         "\"long_hold\":\"event\",\"short_hold_s\":2.0,\"long_hold_s\":5.0,"
         "\"rfid\":true,\"version\":\"0.5.0\"}");
  assert(fmt1(2.5f) == "2.5" && fmt1(15.0f) == "15.0");

  assert(&buttons_map() == &buttons_map() && &buttons() == &buttons());

  std::puts("button tests passed");
  return 0;
}
