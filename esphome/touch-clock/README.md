# Touch clock

The time as raised braille on three wheels, so you can read it with one
fingertip in the dark. Printed numerals beside the dots show it by day. The
time comes from Home Assistant.

![Model of the clock showing 10:08](images/clock.png)

**Status: designed, not built yet.** The firmware compiles and its logic is
tested, and the 3D model has no colliding parts. No real clock has been
printed, wired or read by hand. Have someone who knows 3D printing and small
electronics look over the design before you rely on it.

It is 145 mm wide, 100 mm deep and 83 mm tall: nightstand size, not pocket size.

## Reading it

Slide a finger along the top face, left to right: hours, a raised bar where a
clock has its colon, tens of minutes, minutes. Hours are 1 to 12 with no AM or
PM. One-digit hours use the right-hand cell.

Braille digits only use the top four dots, so there are ten shapes to learn:

![Large chart of the digits 1 to 0 with their braille dots](images/digits.png)

The same in words:

- **1**: top left
- **2**: both on the left
- **3**: both on top
- **4**: all but bottom left
- **5**: top left, bottom right
- **6**: all but bottom right
- **7**: all four
- **8**: all but top right
- **9**: bottom left, top right
- **0**: all but top left

So 10:08 feels like 1, 0, bar, 0, 8. There is no number sign, because everything on the
clock is a number.

**Practice card.** Print [practice-card.stl](case/practice-card.stl) first. It has
the same dots as the clock under raised numerals 21 mm tall, and its cut corner
goes at the top right. Use white filament and change to black at 2.4 mm.
Print it flat with 0.12 mm layers and no supports.

The dots are larger than paper braille (3.5 mm apart instead of 2.34 mm, 1.2 mm
high instead of 0.48 mm, [BANA sizes](https://www.brailleauthority.org/node/63))
to suit people who are new to it. A raised dash in both minute windows means the
clock has no time from Home Assistant yet; ignore the hour then.

The wheels hold still while your hand is on the copper strip below the windows
(for up to 30 seconds), and catch up when you let go.

## Parts

No soldering, as long as the servo board comes with its pins fitted.

| Part | Count | Notes |
|---|---|---|
| M5Stack AtomS3 Lite | 1 | |
| PCA9685 16-channel servo board, **pins already soldered** | 1 | 62.5 × 25.4 mm, holes 55.9 × 19 mm apart. Adafruit's own board (815) arrives with loose pins, so it needs soldering. |
| MG90S servo, **180°** | 3 | Not the continuous-rotation or 360° kind. Use the screws and two-arm horns from the bag. |
| Jumper wires, male to female, 15-20 cm | 6 | |
| Copper tape, 6 mm wide | 15 cm | Conductive glue |
| Clear tape | 15 cm | Covers the copper |
| M3 × 6 countersunk screws | 12 | Base to servo posts |
| M3 × 10 countersunk screws | 4 | Base to shell |
| M2.5 × 6 screws | 4 | Servo board |
| Stick-on rubber feet | 4 | |
| USB-C cable and a 5 V, 2 A charger | 1 | |

## Printing

Open these in Bambu Studio. PLA, about 290 g before supports.

| File | What | Settings |
|---|---|---|
| [plate-1-wheels.3mf](case/plate-1-wheels.3mf) | Three wheels | 0.12 mm layers, supports on, two colours: white wheels, black numerals |
| [plate-2-case.3mf](case/plate-2-case.3mf) | Shell and base | No supports. A dark colour makes the white windows stand out |
| [plate-3-servo-posts.3mf](case/plate-3-servo-posts.3mf) | Three servo posts | No supports |

Print one wheel first. Check that the dots feel clear and smooth, and that a
servo with its horn fits, before printing the rest. Rub the dots lightly with
fine sandpaper if they are scratchy.

If the wheel doesn't sit centred over its post, measure from the post-side edge of the
wheel to the horn and change `horn_reach` (14.1 mm) in
[generate.py](case/generate.py). That file writes the model's source for
Claude's 3D Builds.

## Firmware

1. In ESPHome Builder, create a device named `touch-clock`.
2. Replace its YAML with [touch-clock.example.yaml](touch-clock.example.yaml).
3. Add `touch_clock_api_key` and `touch_clock_fallback_password` to Builder's
   secrets.
4. Install over USB-C, then add the device in Home Assistant.

Flash the AtomS3 before anything is wired to it.

## Wiring

Unplug USB first.

| AtomS3 Lite (bottom) | Goes to |
|---|---|
| 3V3 | servo board VCC |
| G5 | servo board SDA |
| G6 | servo board SCL |
| G8 | copper strip |
| 5V | servo board V+ (the pin beside VCC) |
| GND | servo board GND |

Leave G7 and the board's OE pin empty. Check 5V and 3V3 twice: swapping them
can destroy the AtomS3.

Servo plugs, brown wire to the GND row: hours on channel 0, tens on channel 1,
minutes on channel 2.

## Building it

Do these in order. "Left" and "right" are as you face the windows.

1. Screw the servo board to its four standoffs on the base.
2. Stand each post with the longer part of its foot to the right. Push a servo
   in from the right, cable first, long end down, so its shaft points right.
   Screw its ears on.
3. Screw a two-arm horn into the slot in each wheel. Don't fit the wheels yet.
4. Wire everything, with the servos lying loose, and plug in USB.
5. In Home Assistant, set **Line up wheels** to **7:35**. All three servos go
   to the middle of their travel.
6. Screw the left post to the base from below (M3 × 6). Push on the hours wheel
   so **7** faces where the window will be, and fit the servo's centre screw
   through the hole in the wheel.
7. Do the same with the middle post and **3**, then the right post and **5**.
   This order leaves room for the screwdriver.
8. Put the AtomS3 in its tray, upside down, USB port toward the back.
9. Lay the copper tape in its groove on the shell. Tuck its left end through
   the slit and tape the G8 wire's bare pin to it inside. Cover the outside
   with clear tape, so a static shock doesn't reach the AtomS3.
10. Lower the shell over the base and fit the four M3 × 10 screws from below.
    Add the rubber feet.
11. Set **Line up wheels** to **1:00**, then **12:59**. If a wheel turns to the
    wrong numbers, switch on **Reverse wheels**. If it sits off centre, use
    that wheel's **trim**. If it is right at 7:35 but off at both ends, change
    **Servo travel**.
12. Set **Line up wheels** back to **Show the time**. It also goes back by
    itself after 30 minutes.

## Settings in Home Assistant

| Entity | What it does |
|---|---|
| Time on the wheels | What the wheels show now |
| Hand on clock | On while a hand is on the strip |
| Move only when touched | For a silent bedroom: the wheels stay put until you touch the strip, then turn once. Give them about six seconds. Off by default. |
| Line up wheels, trims, Servo travel, Reverse wheels | Setup, above |
| Touch threshold, Touch signal | If touches are missed, set the threshold to about half the signal you see while touching |

Each move should take a second or two and then the servos switch off, so the
clock makes a short whirr once a minute and nothing in between.

If Home Assistant or Wi-Fi drops, the clock keeps counting on its own. After a
power cut it shows dashes until Home Assistant answers.

## Known limits

- Servo shape, direction and travel vary by maker. The trims cover small differences.
- The wheels have no sensor for their real position. A wheel pushed hard by
  hand corrects itself at its next move.
- For a few seconds at the top of the hour, the minutes change before the hour.
- It depends on the reader knowing ten braille digits.

## Ideas this came from

- [Braille Clockwatch](https://hackaday.io/project/20264-braille-clockwatch):
  braille wheels behind finger windows. One of its lessons, a 4 printed the
  wrong way up that read as a 6, is why the
  12:59, 1:00 and 7:35 checks are part of the build.
- [UW-Madison Digital Braille Watch](https://bmedesign.engr.wisc.edu/projects/f10/drug_pump/file/view/495d69e7-0a87-4da9-a0e2-eaa83077a186/BME300DigitalBrailleWatchFinalPaper.pdf):
  servo-driven braille discs, for a client who needed it silent.
- [Tactile Clock-Thermometer](https://www.hackster.io/news/tactile-clock-thermometer-a875ddbea768):
  taps the time out. Not used here, because you have to wait and count.

## Tests

```bash
python3 tests/test_tick.py                     # clock logic, needs g++ and PyYAML
cd tests && esphome compile touch-clock-ci.yaml  # needs tests/secrets.yaml
```
