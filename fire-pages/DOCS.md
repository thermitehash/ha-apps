# Fire Pages

**A convenience, never the alert itself.** Machine transcripts can be wrong,
and this app depends on your network, Home Assistant and several services.
Always respond to your official alert.

## Setup

In the **Configuration** tab:

| Option | What to enter |
|---|---|
| Department folder | The part after `ftrpage.com/` in your own department's recording links, such as `ftr000a`. Links for any other folder are refused. |
| Town and state | Such as `Springfield, IL`. Added to addresses. |
| Speech-to-text entity | Such as `stt.home_assistant_cloud`, or a local Whisper entity to keep the audio at home. |
| AI task entity | Picks out address, nature and details from the text. Without one you get the transcript and a kind of call worked out from its words. |
| AI task that can hear | Optional. Gets the recording when you tap **Ask AI to sort it out**. See [Asking AI](#asking-ai-to-sort-a-page-out). |
| Phones to notify | Such as `notify.mobile_app_my_phone`. |
| Departments you give mutual aid to | The list to choose from when a call is mutual aid. |
| Look up addresses | Places calls on the map. Needed for the heat map, risk to home and road-name matching. |

Restart the app after a change. Then open **Alerts** and send a test at each
level. For critical alerts on an iPhone, allow **Critical Alerts** for Home
Assistant in the iPhone's notification settings.

## Sending it a page

- **On the page**: paste the alert's text or link, or **Choose screenshots**.
  A screenshot can show one alert, FireTextResponse's **Details** screen, or
  its **History** list.
- **Share sheet**: share the alert's text or link to the Home Assistant app.
- **Shortcut for screenshots**: create this script in Home Assistant, then a
  Shortcut that gets the latest screenshot, uses **Extract Text from Image**,
  and calls the script with Home Assistant's **Perform action**.

```yaml
alias: Send fire page
fields:
  text:
    required: true
    selector:
      text:
sequence:
  - event: fire_pages_submit
    event_data:
      text: "{{ text }}"
```

The app can't see FireTextResponse's notifications by itself, because iPhone
apps can't read each other's notifications. It fetches only the recording
named in the alert and never guesses other names.

## Adding pages from the History list

Take a screenshot of **History** in FireTextResponse and choose it on the
page; you can choose several at once. The app gets each page in it that it
doesn't have yet, oldest first and one at a time.

- Each page needs its **PAGE CALL** row and the date above it in the picture.
  The time in that row names the recording. A **PAGE AUDIO** time doesn't.
- The app names any page it couldn't read for certain. Scroll so the page is
  clear of the tab bar and take another screenshot.
- Pages over 30 minutes old don't alert.
- The list shows no year or department. The app uses the last time that date
  came around, and the department folder from its settings.

## Missed and repeat pages

The number in an alert, such as `#5`, counts your department's pages that
day. The app uses it to list the numbers that aren't in the app. It can't see a
page after the newest one you sent it, and a recording link by itself has no
number, so send the whole alert or a screenshot.

A number may be a repeat page for the same emergency. A page with the same
address and kind of call within an hour, and no different room or apartment
number, is shown inside the first call, and
History counts them once. Repeats still alert, marked **Repeat page**. If the
app got it wrong, use **Correct** and change **This page is**.

## History

**History** shows where calls were and graphs them by time of day, day of the
week and month. **Period** and **Calls** apply to the map and every graph;
**Calls** picks medical calls, a type or a kind. Tap a bar for its numbers.
Times are your department's local time.

## Quick stats

The top of **Calls** shows the time since the last call, the time since the last
First Alarm (mutual aid included and named) and the calls saved in the past 7
days. A repeat page counts once, with its call. Only pages sent to the app count.

The 7 days are compared with the weekly average of up to 12 weeks before, once
there are 4. "Busier" is at least half again as many and 2 calls more; "quieter"
is at most half as many and 2 calls fewer.

## Transcript colors and learning

On **Correct**, each word of the transcript is certain (plain), corrected by the
app (blue, dotted line) or in need of help (orange, wavy line). Tap any word to
fix it. "+ Word before" and "+ Word after" take a neighbor along.

Home Assistant's speech-to-text gives only text, without how sure it is of each
word. So the orange words come from the AI's reading, from an address that isn't
sure, and from what was misheard before. A wrong word can still look certain.
"Play near here" starts just before the word. The app works out the time from the
pauses in the recording, so it can be a second or two off.

Each fix goes on the **Often misheard** list in Settings:

- On a new page, the app corrects an entry by itself only when a word next to it
  is the same as in a call you fixed. Otherwise the word turns orange, with the
  fix as a suggestion.
- Numbers are never learned. Severity, sex and words such as "not" are only ever
  suggested, because a wrong guess would change the call.
- Marking a word as right, or undoing the app's correction, makes it more careful
  with that word.
- Saved calls never change by themselves.

The list stays in the app. Up to 40 entries go to your AI entity with each new
transcript, to help it pick out the details.

## Dashboard card

Edit a dashboard, choose **Add card** and pick **Fire Pages**. The app makes the
card available by itself; after installing, reload the browser or the Home
Assistant app once. Nothing is put on a dashboard for you.

The card shows the latest call. While the call is recent it has the color of its
severity or type and a timer. After that it is plain and says how long ago the
call was. A repeat page adds a line and never restarts the timer. Tap the
address or the map for Google Maps. The card's editor has:

- **Show the map**, with **Auto zoom** to fit both your home and the call, or
  **Map zoom** from the street (17) to the whole area (10)
- **Show a timer counting up**
- **Show recent calls to the same address**, from the 12 months before, when
  there is space below the current call
- **Hide patient details**, for a screen others can see. It hides the age,
  complaint and details; the address stays.
- **Fill the screen**, for a wall screen. Use it as the only card in a view of
  type **Panel**. The text is larger and shrinks to fit long details, so nothing
  scrolls, and a tap opens nothing. Between calls it shows the last call and how
  long ago it was.

Everyone signed in to Home Assistant sees calls on the card. The app itself, with
recordings, corrections and settings, is for administrators.

To show the card only after a call, open its **Visibility** tab and add the
condition **Entity state**: `binary_sensor.fire_pages_recent_call` is **On**. It
turns off a set time after the first page, 2 hours unless you change it in the
app's **Settings**. `sensor.fire_pages_last_call` has the time of the last call,
for automations. A repeat page or an old page added later doesn't move either.
Both need an MQTT broker, such as the Mosquitto app; the card works without.

## Rooms and repeat patients

The app reads a room or apartment number from the page and shows it with the
address. When two different numbers are heard it leaves the room blank. "Unit 30"
counts only right after the street; anywhere else it is an engine or ambulance.

A medical call is marked **Possible repeat patient** when an earlier medical call
in the 12 months before was to the same address and room. An age more than about
2 years off, or the other sex, means no mark. Rooms change hands and can be
misheard, so it is only a hint. A repeat page of the same call doesn't count.

## Recordings

**Settings** in the app shows how many recordings are kept and the space they
use, and sets how many days to keep them: 7 to start with. The days count from
when the app got the recording. A call that still needs your help, or that
failed, keeps its recording until that is settled. The call and its transcript
always stay.

## Alerts

The first rule that fits a call decides how it alerts. Out of the box:

1. **First Alarm, not mutual aid**: critical. A page that names both a first
   alarm and another type counts as a first alarm. When the page doesn't
   clearly say that you are giving mutual aid, it alerts.
2. **Risk to my home**: critical.
3. **Fire or hazard that may be near**: time-sensitive. It includes calls
   whose risk is unknown.
4. **Every other call**: normal.

A rule can check the kind of call, its type, mutual aid, the risk to home, the
distance and a word in the page. Tapping an alert opens the address in Google Maps.

## Risk to home

Uses Home Assistant's home location, the kind of call and the straight-line
distance:

| Kind | Possible risk within | Near home within |
|---|---|---|
| Structure fire | 0.25 mi | 1 mi |
| Grass or field fire, gas or hazmat | 1 mi | 3 mi |
| Vehicle fire | 0.1 mi | 0.5 mi |
| Lines down | 0.1 mi | 0.25 mi |

A call card shows the risk only when there may be one. A call that can't be placed
says "Unknown location" instead. The rules in **Alerts** still know the difference
between no risk and unknown.

Other kinds never count as a risk. When the address is unclear, wasn't found, or its
road name was matched by sound, a call that doesn't look close shows
**unknown**, never "no risk". Wind, terrain and how a fire is spreading are
**not** considered. Don't use this to decide whether to leave.

## Road names

Speech-to-text writes a road the way it sounds, so "Smyth Road" may come out
as "Smith Road". When a road doesn't exist near your home but exactly one real
road sounds like it, the app uses the real one and shows both. If two fit, or
none, it leaves the words alone. House numbers are never changed. A road you
corrected by hand is remembered.

The lists of roads and named places (about 12 miles around home) come from
OpenStreetMap (© OpenStreetMap contributors) once a month.

## Finding an address on the map

The app keeps its own list of house numbers within about 12 miles of home and
looks there first. If the address isn't in it, the app asks the US Census
Bureau's free service, which only knows ranges of numbers along a street and
misses some streets. An address that could be two places, such as "7 Example
Street" where there is a 7 North and a 7 South, stays off the map until you
answer.

Address lists go by post office. When a road runs on from your town into the
next one's, a house past the line is found too, as long as no town was said and
the road has listed houses in your town within a mile of it.

A place where two roads meet, such as "Route 9 E Oak St", is looked up with
the Census Bureau's service. If it could be two places, it stays off the map
until you answer.

On **Correct**, a changed address is looked up right away. Below it you see how
far it is from home, or the closest matches: the same number on a road of that
name or sound, then houses within 100 numbers. A match with the same number
replaces the address; another house only lends its spot, and the address stays
as you typed it. Fixing the call's address in the transcript does the same as
typing it. Corrections never send an alert.

The list comes from the Overture Maps Foundation, once a month. In the US its
addresses are the National Address Database's. Reading it takes a few minutes
and about 110 MB of memory in the background, and waits while less than
300 MB is free. The file server can tell roughly where home is, but never
learns anything about a call.

## Helping with a page

When the app isn't sure about something, the call says what it needs: the
address, its place on the map, what happened, the kind of call or a medical
call's level. **Help with this** opens the call with its recording on top. When several pages need help,
**Start** at the top of **Calls** goes through them one by one, with a bar on
top that fills in a segment for each call you finish.

An address the app doubts stays doubtful until you tick **Yes, this address is
right** or change it. **I can't tell** stops the question and saves anything
else you typed.

## Asking AI to sort a page out

**Ask AI to sort it out** on **Correct** is for a page that came out garbled. The
AI gets what the app found first: the transcript, the fields, what it marked as
unclear, what you set by hand, the words that are often misheard, and real
addresses nearby with the same house number.

With an **AI task that can hear**, it also gets the recording. Home Assistant's
Google Gemini integration can take one; its Claude and OpenAI integrations can't.
To use Gemini, add the integration with a key from Google AI Studio and enter its AI
task entity here. Turn on billing for that key: on Google's free tier, what you send
may be used to improve its products. Without such an entity, or once the
recording is deleted, the AI reads the text only, and the page says so.

The answer fills in the form as a draft, with what was there before and
**Put back** next to each change. It can be wrong, so listen and check before you
press **Save**. Something you set by hand isn't replaced; **Use** takes the
suggestion. Nothing is saved, learned or alerted until you save, and **Reset** still
brings back the original transcript.

When several pages need your help, **Ask AI** next to **Start** asks about all of
them at once. Each then opens with its suggestions already filled in. You can start
while it is still working.

## Businesses and known places

**Business or building** and **Address** suggest places as you type: first
those in your past calls, then named places within about 12 miles from
OpenStreetMap (© OpenStreetMap contributors) and the Overture Maps Foundation
(overturemaps.org). Picking one fills in both fields.

When a page names a business the app knows at one address, that address is
filled in if none was heard. If the page gives the same address, it counts as
sure; if it gives another, the app asks you and changes nothing.

The name also goes on every other call at that address, past or new, whatever the
room. A name you typed wins over one heard on a page, and that over the map's.
When different businesses share the address, the app leaves the name out. A name
you clear on a call stays cleared.

An address that is found is written the way the address list has it, such as
**12 N Example St**. One that isn't found stays as it was heard or typed.

If the lookup can't find an address, tap the spot once under **Correct**. Every
call at that address, past or new, then uses it.

## Nature of medical calls

A medical call's nature is one of the MPDS chief complaint cards, such as
"Falls" or "Chest Pain". The app picks the card that fits what was said, which
may differ from the one the dispatcher used. When it can't tell, it asks you.
Under **Correct** you choose from the whole list. Lift assists and all other
kinds keep a nature in plain words.

The title is the patient's age and that card: "83 yo, Breathing
Problems". The age comes from the words said and is left out when none, or more
than one, was heard.

## Mutual aid

Tick **Mutual aid** under **Correct** when you are helping another department,
then choose which one, or **Not in this list…** to type it. Departments you
helped before come first. The app ticks the box itself when the page says
"mutual aid", and leaves the department for you to choose.

## Severity and type

Medical calls have a severity: Omega, Alpha, Bravo, Charlie, Delta or Echo,
the levels dispatchers use (MPDS). The app fills it in only when a level is
said, such as "Charlie response", and never judges it from the symptoms.
Tap a level to set it, and tap it again to clear it. The colors are the app's
own; MPDS doesn't define any.

Tick **Uncoded / No EMD** below the levels when the call was dispatched without
one. The app ticks it only when the page says so, such as "no EMD" or "uncoded".
A level that just wasn't heard stays unset, and the app asks for it. When a later page of the same call
has a level, that one shows.

Other calls have a type instead: Still, Supervisory or First Alarm. It works the
same way, and stays unset when the page names none of them. It doesn't change the
risk to home.

## Corrections

**Correct** opens a call on its own page, with its recording on top. It
changes any field, and can set the place on a map. The
map, trends and risk are worked out again. The app remembers what each field
was before, and **Put back** returns it. The transcript can be edited too, and
**Reset** brings back the original. That doesn't change the other fields. Once you save, the orange **Check** note about
the app's own doubts goes away. Correcting a call never sends a new alert.

## Automations

`fire_pages_page_ready` fires after each page with `key`, `status`, `source`
and `alert` only. Call details stay out of the event bus and the log.

## When something goes wrong

- **"The recording isn't on the server"**: recordings appear up to a minute
  after the alert, and the app keeps trying for a while. Use **Try again**.
- **No address on the map**: the lookup accepts only one exact match. Use
  **Correct** to pick a close match, fix the address or tap the place.
- **No critical sound**: check Critical Alerts in the iPhone's settings and
  send a test from **Alerts**.
