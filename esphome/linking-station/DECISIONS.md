# Linking station firmware: decisions

Decisions made without asking, newest first.

## 0.5.1: Motion sensitivity (2026-12-12)

Request (Heather): the wall scanner's light and laser come on too often
from motion; require more motion before it activates.

- **Lever: the M14's own motion-detection sensitivity** (`21 61 44 LL`,
  levels 1–5, higher = more sensitive, factory default 3), taken from
  M5Stack's M14 driver (uiflow-micropython `qrcode_m14.py`,
  `set_motion_sensitivity`). The light and laser are switched by the M14
  itself in motion-sensing mode; the ESP32 never drives them, so this is
  the only setting that changes when it wakes.
- **Default 2, not 1.** One step below the factory 3 reduces false wakes
  without risking missed scans. Level 1 is one tap away in HA if 2 is not
  enough.
- **A Home Assistant number, not only a substitution.** Tuning it needs no
  reflash; the value is restored after reboots (`restore_value`). The
  substitution only sets the first-boot value, so the Woodbine device config
  needs no change.
- **Sent in every scan mode.** The M14 ignores it outside motion sensing;
  skipping it would only add a branch.
- **Not changed:** the trigger decode delay (`21 61 85`, delay before the
  M14 re-arms after a read) and continuous decode delay (`21 61 8C`, how
  long it keeps the light on after waking). Their factory values are not
  documented, and they change how long the light stays on, not what wakes
  it. Candidates if sensitivity alone isn't enough.
