# Privacy policy: Pantry Hub

**Effective date: 29 November 2026**

This policy covers:

- **Pantry Hub**, the Home Assistant app in this repository (`pantry-hub/`),
  and the ESPHome firmware for its linking station (`esphome/`), and
- **the Pantry Hub iOS app**, which is planned and not released yet. This
  policy describes how it will work; it will be updated before the app is
  released if anything changes.

"We" means the developer, thermitehash.

## The short version

**We collect nothing.** There are no accounts, no analytics, no tracking, no
advertising and no crash reporting in Pantry Hub or in the planned iOS app.
We run no servers that your data goes to. Everything stays on equipment you
control: your Home Assistant, the RFID reader on your home network, and your
Grocy.

## Where your data lives

- **Your Home Assistant.** Pantry Hub runs as an app inside it. Its own
  database (tags, links, presence, the queue of changes for Grocy) is stored
  in the app's data folder on your Home Assistant host.
- **Your RFID reader.** The Chainway UR4 reader sits on your local network.
  Pantry Hub talks to it directly; nothing about the reader leaves your
  network.
- **Your Grocy.** Products, stock, locations and expiry dates are kept in
  your Grocy, which is the source of truth. Product pictures Pantry Hub
  fetches are saved there too.
- **The planned iOS app** will talk only to your Home Assistant, at the
  address you give it (on your home network, or your own remote address
  such as Home Assistant Cloud if you set one up). It will not talk to any
  server of ours.

## What Pantry Hub handles

To keep track of your pantry, Pantry Hub handles:

- pantry items (Grocy products: names, brands, sizes, pictures),
- quantities and locations,
- expiry (best-before) dates,
- RFID tag IDs (EPCs) and which product each tag is linked to,
- when tagged items arrive in and leave the pantry,
- product barcodes you scan,
- shopping lists, where the planned iOS app shows the ones you keep in
  Grocy.

This information is processed on your Home Assistant and stored in your
Home Assistant and your Grocy. We never receive it.

## Kroger data (only with Kroger Restock)

If you also run the separate **Kroger Restock** integration in your Home
Assistant, Pantry Hub uses it to look up products and to list your Kroger
deliveries ("Just bought"):

- To look up a product, Pantry Hub sends **only the barcode** to Kroger
  Restock in your Home Assistant, which asks Kroger. Pantry Hub then
  downloads the product picture from the address Kroger returns, directly
  from your Home Assistant; that image server sees your home internet
  address, as any download would.
- Delivered items (names, sizes, quantities, prices, order references) come
  from Kroger Restock and are stored in Pantry Hub's database for up to
  30 days.

Kroger Restock's privacy policy is at
<https://github.com/thermitehash/ha-kroger-restock/blob/main/PRIVACY.md>, and
Kroger's terms and privacy policy apply to your Kroger account and to the
data Kroger provides. If you
don't install Kroger Restock, nothing goes to Kroger.

## Other services you may have set up

- **Grocy's barcode lookup plugin**: if you've configured one in Grocy,
  Pantry Hub may ask Grocy to look up an unknown barcode, and Grocy contacts
  the service you configured. That is governed by your Grocy settings and
  that service's terms.
- **AI features**: Pantry Hub has none today. If AI features are added to
  Pantry Hub or the iOS app, they will use the AI provider you've configured
  in your own Home Assistant (if any), under that provider's terms, and only
  when you use them. We will never send your data to an AI service of our
  choosing.
- **Installing and updating**: the Pantry Hub app image is downloaded from
  GitHub's container registry (`ghcr.io`), and this repository is hosted on
  GitHub. GitHub's privacy statement applies to those downloads. The iOS app
  will be distributed by Apple (see below).

The Pantry Hub web page you open in Home Assistant loads nothing from the
internet: no fonts, scripts or trackers from other sites. The phone barcode
scanner reads barcodes on your phone and sends only the number to Pantry
Hub; camera images never leave your phone.

## Planned iOS app: permissions and why

The iOS app will ask for these permissions, only when you first use the
feature that needs them. You can turn each off in iOS Settings at any time.

- **Camera**: to scan product barcodes, and to take a product photo if you
  choose to. Barcode scanning happens on the phone; only the barcode number
  is sent to your Home Assistant. A photo you take is sent only to your
  Home Assistant / Grocy, as the product's picture.
- **Notifications**: to remind you about items that are about to expire or
  running low. They are **local notifications**, created on your phone by
  the app from your own Home Assistant data; nothing is sent through a
  server or Apple's push service. Remote push would need a relay server
  that sends through Apple's push service; if that is ever added, this
  policy will name the relay and what it handles before the feature ships.
- **Local network**: to find your Home Assistant on your home network and
  connect to it.

The app will store your Home Assistant address and its access token on the
phone, in the iOS Keychain.

### Apple

The iOS app will be distributed through Apple's **TestFlight** (beta) and
then the **App Store**. Apple's privacy policy applies to those services.
The app itself will contain no analytics or crash-reporting code. Apple may
offer the developer crash reports and usage statistics that **you** choose
to share with app developers in iOS Settings, and TestFlight passes on the
beta feedback (comments, screenshots) you decide to send. We use these only
to fix problems.

## Deleting your data

- **Pantry Hub app**: uninstall it in Home Assistant (Settings → Apps →
  Pantry Hub → Uninstall). Its database is deleted with it. See
  "Uninstall" in the [README](README.md#uninstall) for what stays behind.
- **Grocy data**: products, stock and the pictures Pantry Hub saved
  (`pantryhub_<id>.jpg`) stay in your Grocy; delete them there if you want.
- **iOS app** (when released): log out in the app, or delete the app. To be
  sure its access token can't be used again, revoke it in Home Assistant
  (your profile → Security). The Keychain entry can remain on the phone
  after deleting the app until it's overwritten or the phone is reset; a
  revoked token no longer works.
- **Us**: we hold no data about you, so there is nothing for us to delete.
  If you open a GitHub issue, you can edit or delete what you wrote there.

## Phone Pairing

The **Phone Pairing** app (`phone-pairing/`) stores nothing of its own and
sends nothing anywhere. Through the Supervisor it reads your Home Assistant's
device, entity and label registries, people and states, and changes only a
device's name, its kind label (Phone, Work phone, Watch or Tablet) and owner label
(`Owner: <name>`), each created the first time it's needed, a person's tracked devices, and (when you press Remove) deletes a
Private BLE Device entry. When the pairing station captures a phone's
Bluetooth identity key, the app hands it straight to Private BLE Device; it
never logs, stores or displays it.

## Fire Pages

Fire Pages keeps recordings (7 days by default) and call details in its own
data folder on your Home Assistant. Recordings stay out of backups; call
details are included in backups. The optional
sensors hold only the time of the last call, never an address or a detail. We
receive nothing. These services receive only
what they need, and only when you set them up or leave the lookup on:

- **The recording's own server** (ftrpage.com), over plain HTTP: the request
  for that one recording.
- **The speech-to-text entity you choose**: the audio. A cloud entity sends
  it to that company; a local one keeps it at home.
- **The AI task entity you choose**: the transcript, which can include an
  address and medical information.
- **The AI task that can hear, if you choose one**: a call's recording, its
  details and real addresses nearby with the same house number, only when you
  tap **Ask AI to sort it out**. Without one, the AI task above gets the text.
  The recording passes through Home Assistant's media folder and is deleted
  from there as soon as the AI answers.
- **US Census Bureau geocoder**: the address of a call. Off with **Look up
  addresses**.
- **OpenStreetMap map tiles**: the browser loads the squares of map around the
  calls shown on **History** and around the last call on the dashboard card,
  which has a switch to leave the map out.
- **OpenStreetMap (Overpass)**: your home's location rounded to about half a
  mile, once a month, to list nearby road names. Off with the same option.
- **OpenStreetMap map tiles**: the area you look at on the History map or
  while correcting a call, requested by your browser.
- **Apple or Google push**, through the Home Assistant app: the text of each
  alert.
- **Google Maps**: the address, when you tap it.

Call details are never written to the log or to Home Assistant's event bus.
Deleting a call in the app deletes its recording and details.

## Children

Pantry Hub and the iOS app are not directed at children under 13, and we
don't knowingly collect anyone's personal information, including
children's.

## Contact

Questions about this policy: open an issue at
<https://github.com/thermitehash/ha-apps/issues>. Please don't post personal
information, API keys or tokens in an issue.

## Changes

We'll update this policy when Pantry Hub or the iOS app changes how data is
handled, and before the iOS app is released. The effective date at the top
changes with each update, and every earlier version is kept in this
repository's history:
<https://github.com/thermitehash/ha-apps/commits/main/PRIVACY.md>.
