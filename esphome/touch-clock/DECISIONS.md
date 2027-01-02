# Decisions (touch clock)

- 2027-01-02: Braille wheels turned by servos, rather than moving pins, a
  vibration code or speech. The time is always there to feel, with nothing to
  press, count or hear. Refreshable braille cells are faster but cost much
  more and need high voltage.
- 2027-01-02: One servo drives each wheel directly. Twelve flats at 15 degrees
  use 165 of the servo's 180 degrees, so there are no gears, motors to home or
  position sensors.
- 2027-01-02: 12-hour time, no AM/PM, no number sign: fewer shapes to feel.
- 2027-01-02: Dots larger than standard braille, for people new to it.
- 2027-01-02: Numerals are printed on the wheels instead of adding a screen, so
  eye and finger can't disagree and nothing glows at night.
- 2027-01-02: AtomS3 Lite plus a PCA9685 board: no soldering, and both are
  supported by ESPHome itself. M5's Atomic Motion Base was passed over because
  it contains a lithium battery and has no documented way to switch servos off.
- 2027-01-02: The wheels move every minute by default. "Move only when touched"
  is off, because a wheel that turns under your finger is harder to read.
- 2027-01-02: The wheels hold still under a hand for at most 30 seconds, so a
  badly set touch threshold can't stop the clock.
- 2027-01-02: The clock's C++ stays inside the package YAML. ESPHome looks for
  include files beside the device's own config, not in a remote package. The
  test pulls the lambdas out of the YAML.
- 2027-01-02: Made for a beginner braille reader. Wheel numerals went from 6.2
  to 7.5 mm, black on white. That is about the limit: each flat is 9 mm tall,
  so bigger numerals need bigger wheels and a bigger case.
- 2027-01-02: A practice card carries the same dots as the clock, so the digits
  can be learned, and the dot size judged, before building anything.
