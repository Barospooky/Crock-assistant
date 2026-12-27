# CROCKS reminders

Restart CROCKS after updating. Use **REMINDERS** in the bottom dock to add a
one-time reminder, edit its message/time, snooze for 10 minutes, mark it
complete, cancel it, or retry a pending sync. Select a reminder before changing
it. The destination selector applies to new reminders; cancel and recreate to
change a destination. Existing legacy reminders and recurring routines are not
migrated or deleted.

The editor starts with **In… 2 minutes**. Choose **Date & time** for an exact
appointment. The preview shows both the due clock time and the remaining delay;
relative delays start when you save, not when the panel was opened. Clear English
phrases such as “Remind me in 2 mins to call mom” or “Call mom in two hours” also
set the delay and remove the timing phrase from the saved title. Combined or
ambiguous durations require explicit input. Google actions are under **Settings**.
Editing, snoozing and cancellation controls appear only after selecting a reminder.

For voice/tool calls, use `delay_minutes` for relative timing instead of guessing
an absolute date/time. Existing incorrectly timed reminders are not automatically
changed: select one, choose **In…**, enter the desired minutes, and Save changes.

Voice/text examples:

- “Remind me tomorrow at 6 PM to submit my report.”
- “Show my reminders.”
- “Move the report reminder to tomorrow at 7 PM.”
- “Cancel the report reminder.”
- “Snooze the report reminder for 10 minutes.”

The tool lists reminders to resolve their IDs before changing one. Ambiguous
contacts/titles or times should trigger a clarification, not a guessed ID/time.

## Google setup

Open **Setup → Integrations → Google Calendar**. Click **Connect Google**,
sign in in the browser, then **Check connection**. Enable automatic
copying and Save if new voice reminders should default to Both. Otherwise
choose Desktop, Google Calendar, or Both per reminder in the manager.

For a development build without a configured Google OAuth client:

1. In Google Cloud, enable the Google Calendar API and configure the OAuth
   consent screen. Add your account as a test user if the app is in testing.
2. Create an OAuth client of type **Desktop app** and download its JSON.
3. In CROCKS, enable **Advanced Google setup**, click **Choose Google client
   JSON**, select the file, Connect, and Save settings.
4. For a distributed build, the application developer can supply
   `config/google_calendar_client.json`. Do not distribute a user's token.

Google authorization must be completed by the user. A “copy reminders” toggle
alone does not connect the account. Refreshable credentials continue to use
the existing protected `~/.jarvis/calendar.oauth` store. Google production
consent/verification requirements must be addressed before general distribution.

References: [desktop OAuth](https://developers.google.com/identity/protocols/oauth2/native-app),
[Calendar events](https://developers.google.com/workspace/calendar/api/v3/reference/events/insert).

## Behaviour and storage

- New managed reminders are stored in `memory/reminders.sqlite3`, with their
  absolute time/UTC offset, task ID, Calendar event ID, revision and sync status.
- Windows Task Scheduler shows the desktop popup even while CROCKS is closed,
  provided Windows is running and the user is signed in. A powered-off machine
  cannot show a popup at the due time. The task requests a missed alert when
  Windows next makes it available.
- Focus Mode suppresses CROCKS speech and popup sound, not the popup itself.
  Google Calendar's sounds and phone notification permissions are separate.
- Due means the scheduled time has passed; it does not claim the user saw the
  alert or completed the task. Complete is an explicit user action.
- Calendar sync is outbound from CROCKS only. Editing directly in Google is
  not imported. Retry sends the saved CROCKS version to its linked event.
- Calendar create retries use a stable event ID. Only events tagged with the
  matching CROCKS reminder ID are edited/deleted. Reconnecting to a different
  Google account cannot silently create a replacement for a linked event.
- Cancelling/completing disables future desktop alerts immediately in the
  saved record, then removes the Windows task and Calendar copy. If cleanup or
  network access fails, the record reports pending work and supports Retry.
  A notification already displayed cannot be recalled.
- Old script revisions check saved state before displaying, preventing an old
  time from firing after an edit. Spoken copies check the same revision.
- The managed desktop lifecycle currently targets Windows. Existing macOS and
  Linux one-time creation retains its legacy path. Recurring reminders remain
  in the existing routines system.

## Manual checks

1. Add a Desktop reminder a few minutes ahead. Verify it appears under Upcoming.
2. Move it later. The original time must produce no alert. Then cancel it and
   verify it appears under Cancelled and produces no future alert.
3. Add another; enable Focus Mode. At its time, expect a silent popup. The
   manager shows it under Due until you Complete or Snooze it.
4. After Google sign-in, add Both. Verify the same title/time in Google. Edit
   through CROCKS and verify the same event changes. Cancel and verify removal.
5. With Google offline, create Both: desktop should remain scheduled and Google
   should say pending. Restore connectivity and Retry; only one event should exist.

Offline regression tests: `.\.venv\Scripts\python.exe -B -m unittest discover -s tests -q`.
The optional `tools/check_reminder_scheduler.py` creates, runs, and removes a
disposable Windows task that writes a test marker; it sends no notifications.
