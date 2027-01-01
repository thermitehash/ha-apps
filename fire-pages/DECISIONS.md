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
9. **Recordings stay out of backups**, so none outlives its time there.
10. **Audio sources are pluggable** (`AudioSource` in `sources.py`), ready
    for a radio receiver. None is built yet.
11. **Leaflet and its heat layer are bundled** (THIRD_PARTY_NOTICES.md)
    rather than loaded from a CDN.

## 0.2.0

1. **Page numbers only show gaps.** The app never tries to fetch a missing
   page: it can't know the recording's name, and it doesn't guess.
2. **The number is read only from its place in the alert**, and dropped when
   two readings differ. The count is assumed to restart at midnight.
3. **A repeat needs the same address and kind within an hour.** Anything less
   certain stays a call of its own, so a second emergency isn't folded away.
4. **Repeats still alert** by the same rules: a repeat often means more help
   is needed.

## 0.3.0

1. **Only times shown in the picture are fetched.** The PAGE CALL time in the
   History list is the time in the recording's name. Both readings of the
   picture must agree and the PAGE AUDIO row must fit, or the page is left out
   and named. The app never tries nearby seconds.
   Page numbers count down the list, so a number that goes up means a date
   heading was missed, and the rows after it aren't used without their date.
2. **Old pages from a list don't alert** (over 30 minutes), so filling in last
   week can't set off a critical alert. A single alert you send still does.
3. **Old pages run one at a time**, to stay light on Home Assistant and on the
   recordings' server. A new page skips that line.
4. **The year is the last time that date came around**, because the list
   doesn't show one.
5. **Different rooms at one address are different calls.** Care homes and
   apartments can have two emergencies within an hour.

## 0.4.0

1. **The app asks only about what matters**: address, place, nature and kind.
   A severity that wasn't said isn't a question, because often none is given.
2. **Each question is asked once.** "I can't tell" is an answer.
3. **Saving doesn't confirm a doubtful address.** It takes the tick or a
   change, because a wrong "sure" could show "no risk to home".
4. **Severity is only what was said.** The AI's answer counts only if that word
   is in the transcript, and two different levels leave it unset. Lift assists
   count as medical.
5. **An address found by pattern in the transcript is always doubtful.**

## 0.5.0

1. **Suggestions come from saved calls**, not a separate address book, so a
   corrected or deleted call changes them too. Only addresses nobody doubts
   count.
2. **Named places come with the monthly road list** from OpenStreetMap. Still
   only home's rounded coordinates are sent. Places without a town are left
   out, because a wrong town is a wrong address.
3. **A known business never replaces an address that was heard.** It fills in a
   blank one, and a mismatch becomes a question. A match counts as sure,
   because the name and the address were heard separately.
4. **A place set by hand beats the address lookup** for the same address. The
   number, side, type and town must all match.
5. **Severity colors run from blue to purple** in the order of the levels. MPDS
   has no official colors, so each level also shows its name.
6. **Unsaved typing stays in the browser tab** (session storage) until it is
   saved or discarded. It isn't sent anywhere.
7. **Only the names and numbers of the MPDS cards are used**, shortened from
   public lists (San Bernardino County EMS policy, Wikipedia). The questions
   and determinant texts are licensed. Lift assists aren't a card, so they
   keep plain words.
8. **Saved calls aren't renamed.** Their old wording stays until a card is
   chosen, except on a call that had no nature at all.

## 0.6.0

1. **The age is read by fixed rules, not by the AI**, so it is never guessed.
   Two different ages in one page leave it blank.
2. **Saved medical calls are renamed** on Heather's request, replacing 0.5.0's
   decision 8. Hand-made corrections stay, and the old wording can be put back.
3. **A call without a severity shows none** in the list, rather than "Not set".

## 0.7.0

1. **The departments are an option**, not part of the app, because this
   repository is public and the list shows where the user lives.
2. **The app never fills in the department.** "Mutual aid" in a page can mean
   giving or getting help, and the names said may be of others on the call.
3. **The saved address list comes before the Census lookup.** It has the
   buildings, not ranges along a street, and then the address isn't sent
   anywhere.
4. **An address is placed only when all that fits is one place**: the same
   number, road and town, one side and type of road, within 0.2 miles. A
   business is placed by its address, because its own pin can be streets off.
5. **pyarrow reads the list's files**, one short process per file, so its
   memory (about 110 MB) is returned. It adds about 200 MB to the app's disk
   space. The download waits when less than 300 MB of memory is free and is
   tried at most once a day.

## 0.8.0

1. **Units are hidden, not deleted.** They are still picked out of new pages,
   because otherwise they would end up in the details, and alert rules look
   for words in them.
2. **Editing the transcript doesn't pick the details out again.** That would
   undo fields the user has just corrected.
3. **Saving settles the app's doubts; "I can't tell" doesn't.** A road matched
   by sound keeps its note until the address is confirmed, because the map
   and the risk to home depend on it.
4. **The type of a call that isn't medical is separate from its severity**, and
   doesn't change the risk to home. "Still" is also an everyday word, so it
   counts only where it names the call, such as "still alarm".
5. **A doubt about a First Alarm alerts.** It wins when two types are heard,
   it counts even if the page was taken for a medical call, and only words for
   giving mutual aid hold the critical alert back. It is an ordinary rule, so
   it can be changed or removed, and it is added once to rules saved earlier.
6. **The days recordings are kept are set in the app**, beside the space they
   use, because the Configuration tab can't show live values. It starts at 7
   for everyone. If the saved number can't be read, nothing is deleted for a
   year rather than too early.

## 0.9.0

1. **One filter for the map and all graphs**, so they always show the same
   calls. The bars stay split by kind, in the same colors as before.
2. **Hours and days are the department's own time**, as the page gave them, not
   the time zone of the phone or browser.
3. **Under 20 calls, History says a pattern may be chance.**

## 0.10.0

1. **The card reads the call from the app**, with the login of whoever is
   looking. An entity would put addresses and patient details in Home
   Assistant's recorded history.
2. **A call's time is its first page's.** Repeats fill in what the first page
   left blank; corrections always win. Two calls at one address stay two calls
   unless the app matched the second page as a repeat.
3. **A page still being read isn't shown as a new call**, since it may turn out
   to be a repeat. The card says that a page is being read.
4. **A Recent call sensor beside the time**, because a visibility rule can check
   a state but can't work out how old a time is.
5. **The app adds the card's code to the dashboard resources, never the card to
   a dashboard.** The code is stored inline, so the app needs no access to Home
   Assistant's config folder.

## 0.10.1

1. **The card's map zoom is a slider from 10 to 18, 15 to start with**, the zoom
   0.10.0 always used. Each card has its own.

## 0.11.0

1. **Everyone signed in sees the card** (Heather's decision). The app's panel is
   no longer admin only, because Home Assistant would then refuse the card too.
   The app checks the user the ingress proxy names: other users may read only the
   latest call, and a request that names nobody gets nothing. The cost is a
   Fire Pages item in other users' sidebars that only shows a notice.
2. **Auto zoom centers between home and the call** and goes no closer than 16.
   Home is marked only then. It is off to start with, so existing cards don't
   change.
3. **On a wall screen nothing is a link**, because a kiosk has no way back, and
   long details get smaller text instead of a scroll bar.

## 0.12.0

1. **Two different rooms heard means no room**: a blank is better than a wrong
   repeat patient. "Unit" isn't read as a room, because it names engines.
2. **A possible repeat patient needs the same address and room.** Age may differ
   by 2 years after allowing for the time between, for birthdays and mishearing.
   Age or sex that wasn't said doesn't rule a match out.
3. **"Recent" is 12 months**, and at most 5 calls (3 on an ordinary card). The
   call flagged as the repeat patient isn't listed twice.
4. **The flag isn't part of the list's on/off setting.** Hiding patient details
   hides it.
5. **A room said in the address is moved out of it**, unless the address was
   corrected by hand, so the address still matches the map.

## 0.13.0

1. **The third quick stat is calls in the past 7 days.** It stays without a color
   until 4 earlier weeks can say what is usual.
2. **A First Alarm given as mutual aid counts**, and the tile says so. When a
   repeat page raises a call to a First Alarm, the time counts from that page.
3. **Color is only a dot**, next to a word that says the same. Three filled tiles
   competed with the call cards' own colors.
4. **Times are sent with the house's time zone**, so they are right on a phone in
   another one.

## 0.14.0

1. **Doubt comes from the AI, not from the speech service.** Home Assistant's
   speech-to-text result holds only the text, so there is no confidence per word
   and no time per word. "Play near here" estimates the time.
2. **A learned fix needs the same neighbor word.** One fix is then enough, and
   "Amazon" outside "Amazon Fire" stays as it is. Two different meanings that
   both fit are left to the user.
3. **Words that change the call are only suggested**: severity, sex, negations.
   Numbers aren't learned at all.
4. **Each word fix is saved at once**, apart from the form's Save button, so
   leaving the page loses nothing. It doesn't mark the call as checked.
5. **Fixing a word doesn't run the AI again.** The fields are on the same page,
   and a new answer could change ones that were right.
6. **Calls from before this version are only marked, never corrected.** The first
   start learns from the corrections already made in them.
7. **A removed entry stays removed** until the same fix is made in another call.

## 0.15.0

1. **A road is followed over the town line only from houses in town.** Without
   that, "6 Main Street" missing from the list here would land in the next town.
   A mile is the limit, and a town that was said is always believed.
2. **Nothing close is ever chosen by the app.** Closest matches are only offered,
   because a guess must not decide the risk to home.
3. **A neighbor's house lends its spot, not its number**, so the address stays
   what was said.
4. **Save waits once when an address isn't found.** The second tap saves it
   without a place, and the app doesn't ask again until the address changes.
5. **A spot set by hand belongs to its address.** Another address drops it.
6. **An address fixed in the transcript counts as confirmed**, but only the one
   the call has. Other addresses in the text change nothing.
7. **Word times are worked out from the recording's pauses.** The speech service
   gives none, and a model that does needs far more memory than the app may
   take. Playing starts 1.5 seconds early to make up for what is left.

## 0.16.0

1. **"No EMD" is a box, not a seventh level**, so the bar keeps its width on a
   phone and the levels stay the ones dispatchers use.
2. **"No code" doesn't tick it**, because on a medical page that can be about
   resuscitation.
3. **Alerts don't mention it.** They still name a level when there is one.

## 0.17.0

1. **A filled-in name is marked as the app's own**, so it follows when the name is
   corrected on another call, and never counts as proof of itself.
2. **At one address, "The Lodge" and "Lodge Senior Living" are one business.** Names
   with no such overlap are two, and then none is filled in, unless one was typed.
3. **Two businesses on the map at one address stop it altogether**, even when a
   name was typed on one call: the next page can be for the other.

## 0.18.0

1. **A crossing keeps the words that were said**, but its link opens the spot. The
   lookup finds crossings past the town line, and the name alone may not.
2. **The app asks for a missing level rather than guessing** what "still to respond"
   was, because a level is never made up. "I can't tell" ends the question.
   Lift assists aren't asked about.
3. **"Unit" is a room only right after a street**, and not when it is responding.

## 0.19.0

1. **The AI that hears is its own option**, so new pages keep going to the AI task
   already chosen, and a recording goes to another company only when that is set up
   and the button is pressed.
2. **Suggestions fill the form but are never saved by themselves.** Anything set by
   hand is left alone and only offered a change.
3. **A number or a level must be in the AI's own transcript**, or it is dropped
   without a word. "Still to respond" can become Delta only when the AI writes that
   it was said, and the user still checks it.
4. **The recording is lent through Home Assistant's media folder**, the only place an
   AI task takes files from. It has a random name in a folder Home Assistant doesn't
   list, and is deleted as soon as the AI answers, or at the next start after a crash.
5. **Words learned from a suggestion count only once it is saved**, like any other
   correction.

## 0.19.1

1. **One more try when an answer has no address**, as new pages already get. On a
   real page Claude lost the address in one answer and gave it in the next. A page
   that truly has none costs a second question and a longer wait, and the rest of
   the first answer is kept.

## 0.20.0

1. **Ask AI next to Start only prepares drafts.** Every page is still opened, checked
   and saved by a person, one by one.
2. **It doesn't open the first page by itself when it is done.** That takes a minute
   or so, and a page that changes while someone is reading is worse than a tap on Start.
3. **Three pages at a time**, so six take about as long as two without flooding the AI
   service. A page that already has an answer isn't asked about again from there.
4. **Answers stay in the browser tab**, like drafts, and go away when the page is saved,
   the draft is discarded or the tab is closed.
5. **A found address is saved in its proper form**, not only shown that way, so the
   list, the card, alerts and the map link all agree. Road types and sides are short,
   as the post office writes them.
6. **The spelling changes only to a listed address at the very spot that was found**,
   with the same number and a name that sounds the same. Otherwise only capitals and
   the type change. Capitals inside a name, as in McExample, come from OpenStreetMap.
7. **Saved calls are rewritten too, corrected ones included.** What was there before a
   correction is kept for **Put back**, and no alert is sent.
