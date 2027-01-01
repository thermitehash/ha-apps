# Changelog

## 0.20.0

- **Ask AI** next to **Start**, when several pages need your help. One tap has the AI
  look at all of them. Each page then opens with its suggestions filled in as a draft,
  and nothing is saved until you press **Save** on that page.
- You can start right away: a page that the AI is still busy with fills in when its
  answer comes. If some fail, the button asks about those again.
- What the AI said about a page stays there when you leave it and come back.

**Addresses that are found are written properly**: "12 example street" becomes
"12 Example St", with the spelling, side and capitals of the real address.

- It applies to new calls, corrected calls and the ones you already have.
- An address that isn't found stays as it is, and so does the transcript.

## 0.19.1

- **Ask AI to sort it out** asks once more when the AI's answer comes back without
  an address, which happens now and then.
- Its note about guesses no longer ends in stray punctuation.

## 0.19.0

**Ask AI to sort it out**, a button on **Correct**, for a page that came out garbled.

- The AI gets the recording, along with what the app found first: the transcript,
  the fields, the words marked as unclear and what you already set by hand.
- It fills the form in as a draft. Each change shows what was there before, with
  **Put back** beside it. Nothing is saved until you press **Save**, and it never
  replaces something you set; it only offers to.
- It says which changes are guesses. A house number, age or level that isn't in
  its own transcript is dropped.
- Real addresses nearby with the same house number help it find the street.
- New option **AI task that can hear**, for the service that gets the recording.
  Google Gemini's AI task can hear. Without one, the AI task you have reads the
  text only, and the page says so.

## 0.18.0

- **Crossings go on the map.** "Route 9 E Oak St" is read as the place where those
  roads meet. The link opens that spot.
- A medical call without a level asks for it: tap the level, or **No EMD**. Until
  then its recording is kept.
- A unit said right after the street, such as "12 Oak Ave, Unit 30", is the room.
  Units anywhere else are still engines.
- An age that runs into the word before it ("AN89 year old") is read.

## 0.17.0

- Once the app knows the business at an address, every call there shows its name,
  earlier ones too, whatever the room. Before, only new pages looked it up.
- A name you type wins, and one you clear stays cleared.
- A slow press on **Save** no longer skips the closest matches for an address that
  isn't on the map.

## 0.16.0

- **Uncoded / No EMD** is a box under the severity levels, for a medical call that
  was dispatched without one. The app ticks it when the page says so. The call
  then says "No EMD" and stays without a color.

## 0.15.0

**A corrected address goes on the map right away.**

- **Correct** looks an address up as soon as you change it, and shows the result
  and the map right below it, before you save.
- When an address isn't on the map, the page says so and offers the closest
  matches. Tap one, tap the map, or save without a place.
- A road that runs on past the town line is followed. Address lists go by post
  office, so houses in your own area can be listed under the next town. Calls
  you corrected before are placed too, and keep your wording.
- Fixing the call's address in the transcript now fixes the address as well.
- **Play near here** starts at the right spot. It skips the tones and silence
  in a recording and uses the pauses to find each sentence.

## 0.14.2

- A call card mentions your home only when there is a possible risk to it.
- A call that can't be placed on the map says "Unknown location", also on the
  dashboard card.

## 0.14.1

- A suggested road name keeps the "Rd." or "Street" after it.

## 0.14.0

**Fix a transcript one word at a time, and the app learns from it.**

- Correct shows the whole transcript in three colors: certain, corrected by the
  app (blue, dotted line) and needs help (orange, wavy line).
- Tap a word to pick a suggestion, type what was said, mark it as right, undo
  the app's correction or remove it. Each fix is saved right away.
- "Play near here" plays the recording from about that word. "Edit as text"
  still opens the whole transcript.
- The app keeps a list of what is often misheard, from your fixes and from the
  calls you corrected before. New pages use it. The list is in Settings, where
  each entry can be removed.

## 0.13.0

**Three quick stats at the top of Calls.**

- Time since the last call, with its severity or type.
- Time since the last First Alarm. It says so when that was mutual aid.
- Calls saved in the past 7 days. After about 5 weeks of calls it also says
  whether that is quieter or busier than usual.
- One calm row, with color only as a small dot beside the word.

## 0.12.0

**Room numbers, possible repeat patients and earlier calls to an address.**

- A call has a **Room**, read from the recording and shown with the address:
  "Room 29" or "Apt 4". Correct it on the Correct page. Saved calls get theirs
  when the transcript says one.
- A medical call to the same address and room as another in the 12 months before
  says **Possible repeat patient**, with the earlier call, unless age or sex
  don't fit. It is on the call, the dashboard card and the alert.
- The dashboard card lists **recent calls to the same address**. The current
  call has the space first; on a wall screen only as many show as fit. Turn it
  off in the card's settings.

## 0.11.0

**The dashboard card for everyone, and for a wall screen.**

- Everyone signed in to Home Assistant sees calls on the card, not only
  administrators. Opening the app, listening to recordings, correcting and
  settings stay with administrators. Fire Pages may appear in other users'
  sidebars, where it only says that.
- **Auto zoom** fits both your home and the call on the card's map.
- **Fill the screen** makes the card a full page with larger text, for a view of
  type Panel on a wall screen.

## 0.10.1

- The dashboard card's editor has a **Map zoom** slider, from the street to the
  whole area, while its map is on.

## 0.10.0

**A dashboard card for the latest call.**

- The **Fire Pages** card shows the latest call, colored by severity or type,
  with the place, a map and a timer counting up from the first page. Its editor
  can turn off the map and the timer and hide patient details.
- A second page of the same call adds a line and what it says that is new. The
  timer keeps running from the first page.
- Two sensors, when Home Assistant has an MQTT broker: **Last call** (its time)
  and **Recent call**, to show the card only after a call. They hold no address
  or patient detail.
- **Settings** has how long a call counts as recent: 2 hours to start with.

## 0.9.0

**Calls by time of day and day of the week.**

- **History** has two new graphs. A repeat page counts once, with its first
  page, and a note says when there are too few calls to show a pattern.
- **Calls** filters the map and every graph by medical calls, by type (Still,
  Supervisory, First Alarm, or none set) or by kind.

## 0.8.0

**Calls colored by severity, and quicker corrections.**

- A call is colored by its severity, in the colors of the bar under
  **Correct**. Calls without one stay plain.
- Calls that aren't medical have a type instead: **Still**, **Supervisory** or
  **First Alarm**. It is filled in when the page says it, colors the call the
  same way, and is in the alert's text. Leave it unset for anything else.
- A **First Alarm** sends a critical alert, unless it is mutual aid. This is a
  new rule on top of **Alerts**, also when you have saved your own rules, and
  any rule can now check the type and leave out mutual aid.
- "Mutual aid from" another department no longer ticks the **Mutual aid** box,
  which is for calls where you help them.
- The address is a plain row with a pin instead of a blue bar, so the severity
  is the only strong color on a call. Tapping it still opens Google Maps.
  A known business is named above the address.
- The orange **Check** note goes away once you save a correction, and so does
  the word "corrected". **Correct** still shows what each field was before.
- The transcript can be edited under **Correct**. Only your version is
  shown then, and **Reset** brings back the original.
- **Units** is gone from the calls and from **Correct**. Units already saved
  with a call are kept, and a word in an alert rule still finds them.
- Saving a correction goes to the top of the main page, not to the call you
  corrected. **Start** still goes on to the next page that needs help, and
  does the same after the last one. **‹ Calls** without saving keeps your place.
- Going through calls with **Start** shows a bar on top with one segment per
  call, and fills it in as you finish each one.
- Recordings are kept for 7 days instead of 30, counted from when the app got
  them. A call that still needs your help keeps its recording until you're done.
- The new **Settings** tab sets the number of days and shows how much space
  recordings use. It replaces **Keep recordings for** on the Configuration tab,
  and whatever was set there no longer counts.
- **Use the address instead** saves and returns too.
- **Check** no longer lists doubts about units or departments.

## 0.7.0

**Mutual aid, and many more addresses found on the map.**

- **Correct** has a **Mutual aid** box for any kind of call. Ticking it shows a
  list of departments, and you can type one that isn't there. It is
  remembered for the next call.
- The call and its alert show the mutual aid. The box is ticked by itself when
  the page says "mutual aid".
- The list comes from a new option, **Departments you give mutual aid to**.
- A medical call the app can't match to an MPDS card is titled "Medical call"
  with the age, and asks you what happened.
- Addresses are found in a list of the house numbers near home first, then
  with the Census lookup, which misses some streets. The list is open data
  from the National Address Database by way of Overture Maps, downloaded once
  a month. Calls that weren't on the map are placed when it arrives.
- **Business** and **Address** suggest many more places near home.
- "12 Example Ave" and "12 N Example Ave" for the same business no longer
  count as two different addresses.

## 0.6.0

**Simpler call list, and medical titles by age and card.**

- Medical calls are titled by the patient's age and MPDS card, such as
  "83 yo, Breathing Problems", in the list, on the map and in alerts.
  What isn't known is left out.
- The list shows only the severity that is set, in its color. The whole bar is
  under **Correct**.
- **Age** is a field of its own, filled in only when one age was said.
- Medical calls you already have get their age and card on the first start.
  Their old wording is kept under **Correct**, with **Put back**. A nature you
  corrected yourself doesn't change.

## 0.5.0

**Business names, suggestions while you type, and corrections that stay put.**

- Calls have a **Business or building**, filled in when the page names one.
- **Business** and **Address** suggest places from your past calls as you type,
  then named places near home from OpenStreetMap. Picking one fills in both.
- A new page that names a place the app knows gets its address. If the page
  gives a different address, the app asks you about it.
- A place you set on the map once is used for every call at that address,
  including ones the address lookup can't find.
- The **Nature** of a new medical call is an MPDS chief complaint card, such as
  "Breathing Problems", chosen from a list under **Correct**. Calls you already
  have keep their wording until you choose a card.
- Severity is a color-coded bar, Omega to Echo. Tap a level to set it, tap it
  again to clear it.
- **I can't tell** saves what you typed instead of dropping it.
- What you type is kept if the page reloads or you go back before saving.
- After a save, the page says that it moved on to the next call.
- Each corrected field shows what it was **Before**, with **Put back**.
- Calls that the AI task once returned nothing for are tried again on start.

## 0.4.0

**The app asks for help when it isn't sure, and medical calls have a severity.**

- Pages with a missing or doubtful address, no place on the map, or no nature
  or kind of call now ask you about it. **Start** goes through them one by one.
- **Correct** is a page of its own, with the recording on top so you can listen
  again while you type.
- Medical calls have a **Severity** list, Omega to Echo. It starts on the level
  the dispatcher said, and stays "Not set" when none was said. Alerts show it.
- Calls you already have get their severity, and a missing address, from their
  transcripts.
- When the AI task finds nothing, the app asks it once more, then looks for a
  street address in the transcript itself.
- **Check** lists fewer doubts about set phrases, such as the page's sign-off.

## 0.3.0

**Add a whole list of pages from one screenshot.**

- **Choose screenshots** now reads FireTextResponse's **History** list and gets
  every page in it that isn't in the app yet. You can choose several
  screenshots at once. The **Details** screen works too.
- Pages from the list that are over 30 minutes old don't alert, and are done
  one at a time so a new page never waits for them.
- A row that can't be read for certain is named and left out.
- Two rooms or apartments at one address are no longer joined as a repeat.

## 0.2.0

**The app notices missed pages and keeps repeat pages together.**

- Reads the page number (`#5`) from the alert or screenshot. It counts the
  department's pages that day, so gaps show which pages aren't in the app: on
  the page, and in the alert for the newest one.
- A page for the same address and kind of call within an hour joins the
  earlier call instead of counting twice. It still alerts, marked "Repeat
  page". **Correct** can join or separate pages, and fix a page number.

## 0.1.0

**First release: page recordings become call details.**

- Paste or share a FireTextResponse alert, or choose a screenshot; the app
  gets that recording, transcribes it with your speech-to-text entity and
  picks out the details with your AI task entity.
- Alerts by rules you can edit, up to critical; tapping opens Google Maps.
- Risk to home by kind of call and distance; unclear is always "unknown".
- Misheard road names matched by sound to real roads nearby, showing both.
- History with a heat map and kinds of call by month.
- Recordings playable for 30 days; every field can be corrected.
