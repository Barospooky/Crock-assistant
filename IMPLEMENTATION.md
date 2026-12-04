# Personal agent implementation

This guide explains the actual implementation, including the boundary between working local features and integrations that still need live credentials or device testing.

## What is running

- Web application: `http://localhost:3000`
- Database GUI: `http://localhost:5555`
- PostgreSQL: local port 54329, persistent `.postgres/` data.
- Reminder worker: `npm run reminders:watch`, checking every 15 seconds.
- Desktop companion: a separate **visible, opt-in** Python program. It is not installed or started automatically on anyone's laptop.

Use the owner account `owner@demo.local`, or an employee account `barani@demo.local` / `meera@demo.local`. Demo password: `DemoStudio!2026`. Use separate browser profiles for owner and employee.

## The architecture

```mermaid
flowchart TD
  Input[Typed request or tap-to-speak] --> Transcript[Editable text]
  Transcript --> Interpret[Server interpreter: mock or configured LLM]
  Interpret --> Resolve[Validate action, resolve names and dates]
  Resolve --> Preview[Editable preview and confirmation]
  Preview --> Transaction[Authorized database transaction]
  Transaction --> PG[(PostgreSQL)]
  PG --> UI[Today, Inbox, tasks, recap and charts]
  Worker[Scheduled reminder worker] --> PG
  Companion[Visible desktop companion] --> Samples[Application name and active/idle intervals]
  Samples --> PG
  PG --> Review[Employee reviews task attribution]
  Review --> Hours[Reported task hours]
  Hours --> UI
```

The AI interprets requests. Application code controls authorization, database reads/writes, scheduling, and calculations. A model response cannot grant permissions or choose arbitrary trusted database IDs.

## Voice and language

`src/components/workspace.tsx` handles the mic UI and `src/lib/browser-speech.ts` detects browser speech support. There are two paths:

1. With `STT_PROVIDER=openai` and `STT_API_KEY`, the browser records a short clip and uploads it to `/api/transcribe`. The server enforces upload and duration limits, passes the selected language (`en`, `hi`, `ta`, or automatic detection) to the configured transcription provider, and returns editable text. Audio is not stored on disk by this app.
2. Without those credentials, the browser's speech recognition service is used where supported. The selected locale is `en-IN`, `hi-IN`, or `ta-IN`. Unsupported browsers, permission denials, network errors, or missing services show an error and leave text input available. **No fake transcript is substituted.** The browser may send audio to its own speech service.

Speech recognition and understanding a request are separate. Hindi/Tamil speech may produce a transcript, but the local deterministic interpreter still only supports its English command patterns. General Hindi/Tamil and mixed-language understanding needs `ASSISTANT_PROVIDER=openai` and `LLM_API_KEY`. The live interpreter is instructed to preserve message/body language, normalize date phrases, and match transliterated names against current team names only when unambiguous. Server-side name resolution still checks the result.

Provider references: [MDN browser speech recognition](https://developer.mozilla.org/en-US/docs/Web/API/SpeechRecognition) and [OpenAI transcription documentation](https://developers.openai.com/api/docs/guides/speech-to-text).

Configure locally in `.env`, then restart the web server:

```dotenv
ASSISTANT_PROVIDER=openai
LLM_API_KEY=your-server-side-key
LLM_MODEL=gpt-4.1-mini
STT_PROVIDER=openai
STT_API_KEY=your-server-side-key
STT_MODEL=whisper-1
```

The provider base URLs/models remain configurable. Never put these keys in browser code or a `NEXT_PUBLIC_` variable. No credentials were added during this work, so live multilingual accuracy remains unverified. There is no always-on wake-word listener; speaking starts with a deliberate mic tap. The English mock accepts an optional “Hey Alexa” or “Hey assistant” prefix after speech has already been captured.

## Requests, messages, and safe retries

`src/lib/assistant.ts` produces one or more validated actions. `src/lib/actions.ts` executes them using the current signed-in user.

Examples supported without an LLM key:

```text
I reviewed the Gandhari first cut. Remind me in five minutes to send feedback.
Assign the Gandhari dialogue reel to Barani by Friday at 5 PM.
Message Barani: Please check the new dialogue edit.
What did I do today?
Show work progress.
```

Messages go to the recipient's **in-app Inbox**, not WhatsApp or email. A preview identifies the recipient and message, and confirmation inserts a `Notification` for that recipient. Assignments and review/status changes also generate notifications. Reads and “mark read” operations are scoped to the recipient. This is one team, not a multi-tenant service.

`Proposal` stores the resolved preview. Relative deadlines are frozen at preview creation. Confirmation locks the proposal row and executes every requested action plus the saved result in one database transaction. If one action fails, none commit. A retried confirmation returns the same IDs instead of producing another message, task, or reminder. A new preview is a new request.

## Today, history, and reminders

The server returns the current day and current timestamp using the user's stored IANA timezone. Historical views say **History** and show a notice containing both the selected date and the current date. The Today navigation item and Today button clear the historical selection. A request counter prevents an older date response overwriting a newer selection. Visible pages refresh every ten seconds and when the window regains focus, including across midnight.

`src/lib/reminders.ts` claims due rows using `FOR UPDATE SKIP LOCKED`. Its comparisons explicitly use UTC, even when PostgreSQL's session timezone is Asia/Calcutta. It creates one in-app reminder notification using the reminder's unique ID, then invokes the configured email sender. Mock email creates an `EmailReceipt`; no real email is sent. Email failure does not hide an already-created in-app alert. The reminder's delivery state still describes the email/mock-sender attempt.

Inbox notifications persist while the app is closed and appear when it is reopened. A visible page updates within approximately ten seconds. This implementation does **not** provide OS push notifications while the browser is closed. Continuous delivery requires an always-running worker; deployment should supervise the worker or call the protected cron endpoint every minute.

## Laptop companion: Windows and macOS

`desktop/companion.py` uses Python's standard library, with no pip dependencies. It samples the foreground application name and idle state every 15 seconds. Idle means at least 60 seconds without input. This is approximate observation, not proof of productive work.

- Windows: `GetForegroundWindow`, process identity APIs, and `GetLastInputInfo`. The executable path is reduced immediately to its basename; only the basename is sent.
- macOS: `osascript` asks System Events for the foreground **application name only**; `ioreg` supplies idle time. macOS may request Automation permission for the terminal to access System Events. The macOS path is implemented but has not been tested on a Mac here.
- It never requests screenshots, window titles, document contents, browsing URLs, or keystrokes. It does not inspect videos or judge their quality.
- There is no hidden service, automatic startup, or remote installation. Collection runs in the visible terminal after the employee sees the scope and explicitly presses Enter. Ctrl+C stops it.
- Tokens and unsent samples are held in memory, not written to a local log. Temporary connection failures retry the same sample IDs. The bounded offline queue stops at 1000 intervals; stopping discards unsent samples. Long sleep/resume gaps over two minutes and backwards clock jumps are discarded rather than counted as work.

To use it:

1. The employee signs in on their own account and opens **Work progress**.
2. Enter a device name and click **Pair a device**. Copy the one-time token.
3. With Python 3.10+ installed, run from the project directory:

```powershell
# Windows, same computer as the app:
python desktop/companion.py --server http://localhost:3000
```

```bash
# macOS, or another employee laptop using a deployed app:
python3 desktop/companion.py --server https://your-app-domain.example
```

4. Paste the token at the hidden prompt. Read the scope notice and press Enter to start.
5. Keep the terminal visible. Return to Work progress and select the task for each active application group; click **Review & submit**.
6. Revoke the device from the web UI to block future uploads. Revocation does not delete previously reviewed time.

`localhost` on an employee's separate laptop points to that laptop, not the owner's machine. Other laptops need the deployed HTTPS app URL. The companion refuses plaintext remote URLs. This is a working CLI prototype, not a signed, packaged desktop installer.

`/api/desktop` accepts only scoped device tokens; only their SHA-256 hashes are stored. Tokens allow sample uploads, not task/private-note reads. The endpoint rejects extra fields, duplicate-ID conflicts across devices, overlapping intervals from one device, impossible or old timestamps, and revoked tokens. Retrying a sample ID for the same device is idempotent.

## Turning application time into task hours

There are three explicitly labeled sources in `TimeEntry`:

- `DESKTOP_REVIEWED`: active samples the employee explicitly assigned to one of their own tasks.
- `TIMER`: start/stop task timers, available as a fallback.
- `MANUAL`: historical time entries and corrections.

Raw desktop samples are stored separately in `DesktopSample`; they are **not automatically counted as worked hours**. An application name such as `Premiere Pro` cannot tell which of several film edits someone was working on. Idle samples cannot be submitted as work. Reviewing a sample creates the linked time entry atomically. Overlap checks prevent charging the same interval twice, including activity uploaded from two laptops. Manual corrections are limited to the employee's own entries. The owner can view reported team hours but cannot silently manufacture an employee's recorded time through the timer API.

One database-level partial unique index permits only one running timer per employee. User/task locks protect concurrent starts and status transitions. Submitting work for review or completing it closes its running timer. Review of the actual deliverable still happens through its delivery URL and the owner's decision.

## Dynamic graphs and summaries

`src/components/work-progress.tsx` renders two separate bar charts:

1. **Reported hours per task for the selected local day**. Intervals crossing midnight are clipped to the day's boundaries. Labels identify the employee and current task status. Running timers update every second using the server timestamp plus monotonic elapsed time; persisted data refreshes every ten seconds.
2. **Current task counts by status, across all dates**: To do, In progress, Ready for review, and Done.

Completion counts and hours are not conflated. Four hours in an editor does not imply a task is 50% finished. The recap's reported-hours section is calculated from authorized saved entries. It never guesses hours from task status or a finished video. The owner sees team task totals; employees see their own tasks. Raw desktop sample review remains private to its employee.

This gives an operational report of recorded effort and submitted work. Automated judgement of the final deliverable, always-listening voice, background mobile push, and live WhatsApp messaging are separate future integrations, not features claimed to work here.

## Source map and verification

| Area | Main source |
| --- | --- |
| Authentication and sessions | `src/auth.ts`, `src/lib/session.ts` |
| Agent interpretation and confirmation | `src/lib/assistant.ts` |
| Authorized writes and dashboard data | `src/lib/actions.ts` |
| Speech capture and transcription | `src/lib/browser-speech.ts`, `src/app/api/transcribe/route.ts` |
| Reminder dispatch | `src/lib/reminders.ts`, `scripts/reminders.ts` |
| Desktop ingestion and review | `src/lib/desktop.ts`, `src/app/api/desktop/route.ts` |
| Time tracking and overlap checks | `src/lib/time-tracking.ts` |
| Charts and desktop pairing UI | `src/components/work-progress.tsx` |
| Cross-platform companion | `desktop/companion.py` |
| Schema and additive migrations | `prisma/schema.prisma`, `prisma/migrations/` |

Run application checks with `npm run lint`, `npm run typecheck`, `npm test`, `npm run build`, and `npx playwright test`. The browser suite includes the real five-minute reminder wait. Run companion tests with `python -m unittest discover -s desktop -p 'test_*.py'`.

`python desktop/companion.py --check` performs one foreground-app/idle API check, sends and saves nothing, then exits. The Windows check succeeded here. Database/browser tests use synthetic samples for deterministic upload, attribution, permission, and chart checks. Browser speech tests simulate recognition events; real microphone quality and live multilingual interpretation are not validated by those tests. No Mac, production speech key, LLM key, or real email/WhatsApp credential was available.

Final verification on 4 December 2026: **7 database/audio tests, 3 browser workflows, and 2 Python companion tests passed**. Lint, TypeScript, and the production build passed. The full browser suite took 6.1 minutes, including a real five-minute reminder wait; it verified one mock receipt and one delivery attempt after the deadline. Both the application and Prisma Studio returned HTTP 200. The Windows API check returned an application basename and idle flag only. No continuous desktop collection was started automatically.
