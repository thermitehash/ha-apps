# Decisions (BLE room presence)

- 2026-12-06: ATOM Lite proxies use esp-idf and scan interval/window 320/300 ms,
  the Bermuda wiki's recommendation for Wi-Fi boards (1:1 only on Ethernet).
- 2026-12-06: Shared config ships as a remote package with a per-room stub,
  matching the linking station, so tuning changes reach every room on reinstall.
- 2026-12-06: Status LED forced off (bedroom proxies), button exposed but unused.
- 2026-12-06: IRK capture uses DerekSeaman/irk-capture on one ATOM Lite that is
  then reflashed as a proxy (the package can't proxy at the same time), rather
  than buying a dedicated board.
- 2026-12-06: Room is not set in YAML; it is picked when the device is added
  in HA (Heather's preference), so one stub fits every room.
- 2026-12-06: One proxy config for both ATOM Lite and AtomS3 Lite (board and
  pins as substitutions), so the spare AtomS3 Lites from the Nov 21 DigiKey
  order can be used as proxies too.
