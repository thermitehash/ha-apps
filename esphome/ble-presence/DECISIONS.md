# Decisions (BLE room presence)

- 2026-12-06: ATOM Lite proxies use esp-idf and scan interval/window 320/300 ms,
  the Bermuda wiki's recommendation for Wi-Fi boards (1:1 only on Ethernet).
- 2026-12-06: Shared config ships as a remote package with a per-room stub,
  matching the linking station, so tuning changes reach every room on reinstall.
- 2026-12-06: Status LED forced off (bedroom proxies), button exposed but unused.
- 2026-12-06: IRK capture uses DerekSeaman/irk-capture on one ATOM Lite that is
  then reflashed as a proxy (the package can't proxy at the same time), rather
  than buying a dedicated board.
- 2026-12-06: Area is set per device in ESPHome (`esphome: area:`), so Bermuda
  sees the proxy's room without manual assignment in HA.
