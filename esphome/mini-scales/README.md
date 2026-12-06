# Mini Scales (M5Stack U177)

ESPHome package for the M5Stack Unit Mini Scales (5 kg load cell with its
own STM32 + HX711, I2C 0x26) on an ATOM's Grove port. No soldering.

| File | What it is |
|---|---|
| `mini-scales.yaml` | The scale package (sensors, Tare, Calibrate) |
| `scale-stub.example.yaml` | ESPHome Builder device: ATOM room proxy + scale |

The package adds only the scale; the board, Wi-Fi and API come from the
device it is added to. The example stub uses the BLE room proxy
([`../ble-presence/`](../ble-presence/)) as that host, so one ATOM is both a
room proxy and a scale. ATOM Lite by default; the stub lists the lines to
uncomment for an AtomS3 Lite.

## Entities

`<scale_name> weight` (g), **Tare**, **Calibrate**, **Calibration weight**,
calibration factor, firmware, raw ADC (disabled by default).

Weight publishes on any 1 g change, and at least every 5 minutes.

## Calibrate (once)

1. Empty the platform → press **Tare**.
2. Put a known weight on it (a 500 g bag of something with an accurate label
   works).
3. Set **Calibration weight** to that weight in grams → press **Calibrate**.

The calibration is stored in the scale itself and survives power cuts. The
tare is not: the scale zeros itself at power-up, so after an outage re-tare
with the platform empty (Tare in HA, or the button on the scale).
