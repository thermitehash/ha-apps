# Vestaboard family location

A Home Assistant automation that briefly takes over a **Vestaboard Note**
(3 rows × 15) to show where two family members are, then lets the board go
back to whatever it showed before (weather, moon, …).

![Board mockups](screenshots/board-mockups.png)

## What it shows

- Row 1: what just happened: `ALEX LEFT`, `ALEX ARRIVED`, `ALEX IS HOME`.
- Rows 2 and 3: each person in their colour tile, with `HOME`, a short zone
  name (`SCHOOL`, `GROCER`), or `AWAY` when they're outside every zone.

## When it shows

Only for these changes, and only once the change has held for 2 minutes (so
GPS flicker at a zone edge doesn't post):

| Change | Board |
|---|---|
| Leaves home | `NAME LEFT` |
| Arrives at a named zone | `NAME ARRIVED` |
| Gets home | `NAME IS HOME` |

It does **not** post when:

- the same person was shown in the last 15 minutes,
- it's between 10 PM and 6:30 AM,
- nobody is home to see it,
- the board is claimed by something more important (trash night, a hazard
  alert, baseball, power outage, Ninja mode) or by another temporary message
  (DoorDash),
- the person arrives at a zone listed in `hidden_zones` (such a zone always
  reads `AWAY`).

The message is sent with `duration: 300`, so the Vestaboard integration puts
the previous board back after 5 minutes by itself. Nothing else needs to
restore it.

## Install

1. Create two **Date and time** helpers (Settings → Devices & services →
   Helpers → Create helper → Date and/or time → Date and time), one per
   person, named so their entity ids match the `shown:` lines in the YAML
   (for example `input_datetime.vestaboard_family_alex_shown`).
2. Settings → Automations → Create automation → ⋮ → Edit in YAML, paste
   [`automation.yaml`](automation.yaml), and change the person entities,
   names, colour tiles, `short_names`, `hidden_zones` and the Vestaboard
   device id.
3. If you don't have the pause helpers it checks (`vestaboard_trash_active`,
   `vestaboard_alert_active`, `vestaboard_baseball_active`,
   `vestaboard_power_active`, `ninja_mode`), remove them from that condition.

Needs the Vestaboard custom integration with the `duration` option on
`vestaboard.message` (temporary messages) and the
`binary_sensor.<board>_temporary_message` entity.

## Short names

Each location gets `14 − name length − 1` cells. List long zone names under
`short_names`; anything not listed is upper-cased, stripped of punctuation and
cut to fit.

## Privacy

Nothing leaves Home Assistant except the board text, which goes to the
Vestaboard through its integration. Zones in `hidden_zones` are never written
to the board.

See [DECISIONS.md](DECISIONS.md) for why it works this way.
