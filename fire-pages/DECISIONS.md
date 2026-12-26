# Fire Pages: decisions made without asking

## 0.1.0

1. **Speech-to-text and AI come from Home Assistant entities**, not from a
   model inside the app: the ODROID-N2 is short on memory, and Heather picks
   whether audio leaves home.
2. **One department folder only.** The server has no sign-in, so the app
   refuses links for other folders and never guesses names. It fetches one
   recording per alert.
3. **Default alerts**: risk to home is critical, a fire or hazard that is or
   may be near is time-sensitive, the rest is normal. Editable.
4. **Risk distances** (DOCS.md) are cautious round numbers, not from a
   standard. No wind or terrain. An unclear address is "unknown".
5. **An address counts only with exactly one Census match** within 75 miles
   of home. Several matches or none leave the call off the map.
6. **Road matching replaces only a road that doesn't exist nearby**, and only
   with a single best sound-alike. The result is never treated as sure, so it
   can raise the risk to home but never lower it to "none".
7. **Road names come from OpenStreetMap once a month**, with home rounded to
   two decimals. They download in the background so an alert never waits.
8. **Corrections keep the machine's original** and never send a new alert.
9. **Recordings stay out of backups**, so none outlives its 30 days there.
10. **Audio sources are pluggable** (`AudioSource` in `sources.py`), ready
    for a radio receiver. None is built yet.
11. **Leaflet and its heat layer are bundled** (THIRD_PARTY_NOTICES.md)
    rather than loaded from a CDN.
