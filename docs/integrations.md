# Integration settings

Open **Integrations** in CROCKS. Choose the WhatsApp, Notion, or Google Calendar
tab. **Save changes** saves only that tab. Switching tabs keeps unsaved edits
in the open panel; it does not save them or connect to any account.

## WhatsApp

- **Automatic (recommended)** uses an open, logged-in browser first, then
  Desktop when available.
- **Browser — WhatsApp Web** uses your selected WhatsApp browser tab first.
- **Desktop app** uses the installed application.
- **Business API (advanced)** shows Meta credential fields for Business API users.

Select **Check connection** to verify the selected route. **Task automation
(optional)** contains monitoring and saving tasks to Notion. **Background
access (optional)** contains the separate Web login; it is not required simply
because you use WhatsApp in your normal browser. **Advanced options** contains
the monitoring interval.

For automatic task capture, enable task automation, enter the exact names of
the groups/chats separated by commas, then save and restart CROCKS. The first
check establishes a baseline and skips old messages; new messages are checked
at the selected interval. A successful check appears in the activity log.

## Notion

Choose Automatic, Browser sign-in, or Integration token. Browser users can
click **Sign in**, then **Check connection**. The optional workspace URL is in
**Browser options**. Token users enter the integration token and choose their
destination page. Existing tokens and destinations remain stored when hidden.

## Google Calendar

Click **Connect Google**, sign in, then **Check connection**. Enable **Add
reminders to my Google Calendar** and **Automatically remind me about WhatsApp
tasks with clear deadlines** if you want both Calendar events and desktop
assistant reminders. Developer OAuth configuration is
under **Advanced setup**; see [reminder setup](reminders.md).

Saving settings is separate from checking a connection. Changing connection
fields clears the previous connection result. If settings change while a check
is running, check again to verify the new values.
