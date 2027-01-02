"""Runs the clock's own C++ (the lambdas in touch-clock.yaml) against stand-ins
for the ESPHome objects. Needs g++ and PyYAML: python3 tests/test_tick.py"""

import pathlib
import subprocess
import tempfile

import yaml

HERE = pathlib.Path(__file__).resolve().parent


class Loader(yaml.SafeLoader):
    pass


Loader.add_constructor("!secret", lambda loader, node: node.value)
config = yaml.load((HERE.parent / "touch-clock.yaml").read_text(), Loader)
tick = next(s for s in config["script"] if s["id"] == "tick")["then"][0]["lambda"]
strip = next(s for s in config["sensor"] if s.get("id") == "strip_signal")["lambda"]
value = next(g for g in config["globals"] if g["id"] == "wheel_value")["initial_value"]

PROGRAM = """
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <functional>
#include <optional>
#include <string>
#define id(x) x
#define CHECK(c) do { if (!(c)) { printf("FAIL line %d: %s\\n", __LINE__, #c); fails++; } } while (0)
int fails = 0;
uint32_t clock_ms = 1000;
uint32_t millis() { return clock_ms; }
struct State { float state; };
struct Switch { bool state; };
struct Hand { bool state; void publish_state(bool s) { state = s; } } hand{false};
struct Select { std::string option; std::string current_option() { return option; } } line_up{"Show the time"};
struct Now { int hour, minute; bool valid; bool is_valid() const { return valid; } };
struct Time { Now t; Now now() { return t; } } ha_time{{0, 0, false}};
struct Strip { float value; float get_value() { return value; } } strip{0};
State touch_threshold{3}, travel{100};
Switch quiet{false}, reversed{false};
int want_hours = -1, want_tens = 6, want_ones = 10, shown_hours = -1, shown_tens = -1, shown_ones = -1;
bool touch_served = false;
uint32_t touch_start = 0, strip_since = 0;
float strip_rest = 0;
struct Mover {
  bool running = false; int starts = 0;
  bool is_running() { return running; }
  void execute() { starts++; finish(); }
  void finish() {
    if (running) return;
    shown_ones = want_ones; shown_tens = want_tens; if (want_hours >= 0) shown_hours = want_hours;
  }
} move_wheels;
std::function<float(int, float)> wheel_value = VALUE;
void tick() { TICK }
std::optional<float> sense() { STRIP }
void at(int h, int m) { ha_time.t = {h, m, true}; }
bool shows(int h, int t, int o) { return shown_hours == h - 1 && shown_tens == t && shown_ones == o; }
int main() {
  // No time yet: dashes, and the hours wheel stays put.
  tick();
  CHECK(shown_hours == -1 && shown_tens == 6 && shown_ones == 10);
  // Every minute of the day, in 12-hour form.
  for (int m = 0; m < 1440; m++) {
    at(m / 60, m % 60); clock_ms += 60000; tick();
    const int h = m / 60 % 12 == 0 ? 12 : m / 60 % 12;
    CHECK(shows(h, m % 60 / 10, m % 10));
  }
  // The wheels hold still under a reading finger, then catch up.
  at(10, 8); tick(); hand.state = true; tick();
  at(10, 9); clock_ms += 20000; tick(); CHECK(shows(10, 0, 8));
  hand.state = false; tick(); CHECK(shows(10, 0, 9));
  // A hand that never leaves can't stop the clock for more than 30 s.
  hand.state = true; tick(); at(10, 10); clock_ms += 31000; tick(); CHECK(shows(10, 1, 0));
  hand.state = false; tick();
  // Move only when touched.
  quiet.state = true; at(10, 11); tick(); CHECK(shows(10, 1, 0));
  hand.state = true; tick(); CHECK(shows(10, 1, 1));
  at(10, 12); clock_ms += 5000; tick(); CHECK(shows(10, 1, 1));
  hand.state = false; tick(); CHECK(shows(10, 1, 1));
  // A touch that lands while the wheels turn is still served.
  move_wheels.running = true; hand.state = true; tick(); CHECK(shows(10, 1, 1));
  move_wheels.running = false; clock_ms += 1000; tick(); CHECK(shows(10, 1, 2));
  hand.state = false; tick();
  // Quiet or not, dashes go as soon as there is a time.
  want_tens = shown_tens = 6; want_ones = shown_ones = 10; tick(); CHECK(shows(10, 1, 2));
  // No pointless moves.
  const int starts = move_wheels.starts; tick(); tick(); CHECK(move_wheels.starts == starts);
  // Line-up settings show the first, middle and last flats.
  line_up.option = "1:00"; tick(); CHECK(shown_hours == 0 && shown_tens == 0 && shown_ones == 0);
  line_up.option = "7:35"; tick(); CHECK(shows(7, 3, 5));
  line_up.option = "12:59"; tick(); CHECK(shown_hours == 11 && shows(12, 5, 9));

  // Servo positions: 15 degrees a flat, always inside -1..1.
  CHECK(std::fabs(wheel_value(6, 0) - wheel_value(5, 0) - 15.0f / 90) < 1e-5);
  CHECK(std::fabs(wheel_value(0, 0) + wheel_value(11, 0)) < 1e-5);
  travel.state = 108; CHECK(wheel_value(11, 0) < 1 && wheel_value(0, 0) > -1); travel.state = 100;
  const float a = wheel_value(2, 4); reversed.state = true; CHECK(std::fabs(a + wheel_value(2, 4)) < 1e-5);

  // The strip: a touch, slow drift, and a level that stays high.
  strip.value = 100000; sense(); CHECK(!hand.state);
  strip.value = 108000; clock_ms += 250; sense(); CHECK(hand.state);
  strip.value = 100000; clock_ms += 250; sense(); CHECK(!hand.state);
  for (int i = 0; i < 4000; i++) { strip.value += 5; clock_ms += 250; sense(); CHECK(!hand.state); }
  strip.value *= 1.1f;
  for (int i = 0; i < 245; i++) { clock_ms += 250; sense(); }
  clock_ms += 250; sense(); CHECK(!hand.state);
  puts(fails ? "FAILED" : "OK");
  return fails != 0;
}
"""

with tempfile.TemporaryDirectory() as folder:
    source = pathlib.Path(folder, "test.cpp")
    source.write_text(PROGRAM.replace("VALUE;", value + ";").replace("TICK }", tick + "\n}").replace("STRIP }", strip + "\n}"))
    binary = pathlib.Path(folder, "test")
    subprocess.run(["g++", "-std=c++20", "-Wall", "-o", binary, source], check=True)
    raise SystemExit(subprocess.run([binary]).returncode)
