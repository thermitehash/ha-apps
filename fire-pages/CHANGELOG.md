# Changelog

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
