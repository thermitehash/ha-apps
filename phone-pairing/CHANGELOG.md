# Changelog

## 0.1.0

**First release: name captured phones and link them to people on one page.**

- **New**: devices just added to Private BLE Device, newest first, with the
  time they were paired. Name + person (or Nobody) + **Save** renames the
  device and sets the person's tracked devices in one step.
- **Tracked**: named devices with who carries them and home/away; **Edit**,
  and **Remove** for replaced phones (unlinks and deletes the Private BLE
  Device entry).
- Warning when a person is linked to more than one tracked device.
- Ingress only, CSRF-protected writes, light and dark, 390 px wide and up.
