# Decisions (Mini Scales)

- 2026-12-06: Mini Scales read through ESPHome `i2c_device` lambdas (no
  native component). Calibrate scales the unit's stored gap by
  measured/known, so it needs no raw-ADC bookkeeping and survives reboots.
- 2026-12-06: Scale weight publishes on a 1 g change or every 5 min, to keep
  history small while still catching items taken out.
- 2026-12-06: Own folder (moved out of ble-presence on Heather's feedback).
  The scale package has no board or Wi-Fi of its own; the example stub hosts
  it on a room-proxy ATOM, which supplies both.
