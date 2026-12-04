<<<<<<< HEAD
# Daily Assistant

A mobile-first workspace for one creative team: a director's private activity timeline, notes and reminders, team assignments, delivery review, and a confirmation-based assistant. Built with Next.js App Router, TypeScript, Tailwind CSS, PostgreSQL, Prisma, Auth.js, and Zod. All persistent application records live in PostgreSQL.

See [IMPLEMENTATION.md](IMPLEMENTATION.md) for the detailed voice/agent architecture, in-app notifications, desktop companion, reviewed hours, dynamic charts, and what still needs live credentials or real-device testing.

Latest verification (4 December 2026): 7 database/audio tests, 3 browser workflows (including the real five-minute reminder), 2 Python companion tests, lint, TypeScript, and production build passed. The one-time Windows collector check passed. macOS collection and real phone/multilingual speech remain unverified. The app, database GUI, and mock reminder worker are running for the local demo.

## Run locally

Requires Node.js 22.12+ (Node 24 recommended). On this machine, Node 24 is installed but the default `node`/`npm` launcher has no active version. In **each PowerShell terminal**, use:

```powershell
cd 'D:\PERSONAL AGENT'
$env:PATH='C:\Users\baran\AppData\Local\Author Software\nvm\installs\v24.14.0;'+$env:PATH
```

Dependencies, `.env`, migrations, and demo records have already been prepared in this workspace. Start the database in one terminal:

```powershell
npm run db:local
```

Start the app in another:

```powershell
npm run dev
```

Open **http://localhost:3000**. The local PostgreSQL process binds only to `127.0.0.1:54329`; its persistent data is under the ignored `.postgres/` directory. Keep its terminal running. Ctrl+C stops it without deleting data. The bundled database is for local development; use a managed, stable PostgreSQL service for deployment.

For automatic local reminder delivery, open a third terminal with the same PATH setup and run `npm run reminders:watch`. It checks every 15 seconds. The default mock sender writes a local receipt and never sends a real email.

If Next reports that this workspace already has a server at port 3000, use that server instead of starting a second one. On Windows, `prisma generate` cannot replace its engine DLL while a running app has loaded it. Generation is only needed after dependency/schema changes; stop the app before generating in that case. The combined-action demo below needs no new database migration. Database startup now prints diagnostic logs instead of hiding the reason for a failed start.

## First demo: review and a five-minute reminder

1. Sign in at `http://localhost:3000/login` with `owner@demo.local` / `DemoStudio!2026`.
2. On Today, enter: **I reviewed the Gandhari first cut. Remind me in five minutes to send feedback.**
3. Press Preview. One editable dialog shows **Log the review** and **Schedule a reminder**. Scroll within the dialog on a small phone screen. Both the activity and reminder fields can be edited.
4. Check the resolved calendar date/time in Asia/Kolkata, then press **Confirm & save both**. The review appears immediately under What I Did. Open Reminders to see the scheduled reminder.
5. Ask **What did I do today?** and press Preview. The recap reads saved activities; reminder instructions are not included in the activity description.
6. Leave `npm run reminders:watch` running. After five minutes, refresh Reminders to see Sent. The mock sender records a single `EmailReceipt` for that reminder.

Relative deadlines are computed once when the server creates the preview, not again on confirmation or retry. One transaction saves every action and the confirmation result. Retrying the same proposal ID returns the same record IDs; if any action fails, none of its changes commit. Editing a reminder to a time that has already passed is rejected. Single-action previews created before this update remain supported. Newly submitting the same text creates a new preview; idempotency applies to retries of an existing confirmation, not to deliberately creating another request.

The worker compares timestamps explicitly in UTC even when PostgreSQL's configured timezone is Asia/Calcutta. This fixes an early-delivery bug from comparing UTC timestamp columns with a local-time `NOW()` value. To inspect clock configuration without exposing credentials, run `npx tsx scripts/check-clock.ts`.

For a fresh checkout:

```powershell
npm ci
Copy-Item .env.example .env
# Replace AUTH_SECRET and CRON_SECRET with random secrets; keep these server-side.
# Start npm run db:local in a second terminal before the following commands.
npx prisma generate
npm run db:migrate
npm run db:seed
npm run dev
```

Generate each secret with `node -e "console.log(require('crypto').randomBytes(32).toString('hex'))"`. Do not commit `.env` or database files. The seed is idempotent and refuses to run unless `DEMO_MODE=true`.

| Local account | Role | Password |
| --- | --- | --- |
| `owner@demo.local` | Owner (Arjun) | `DemoStudio!2026` |
| `barani@demo.local` | Employee | `DemoStudio!2026` |
| `meera@demo.local` | Employee | `DemoStudio!2026` |

Use separate browser profiles or private windows to test two accounts together. These are fake demo identities, not production accounts. The seed includes Gandhari, private activities for today and yesterday, a private note, a Barani task ready for review, and a Meera assignment.

## Workflows

- **Today:** select a local day; log an activity with the time it happened. Completed tasks are shown separately. Pending items and delegations are explicitly current, across all dates.
- **Team tasks / My tasks:** the owner assigns work; an employee starts it and submits an HTTP(S) delivery URL; the owner marks it Done or returns it to In Progress. Reopening clears `completedAt`.
- **Notes:** project filtering; private by default. Only the author can explicitly share or make a note private again. Shared notes are visible to this one team.
- **Reminders:** private to the signed-in account, with pending, processing, sent, and failed states. A worker is required for delivery.
- **Capture:** type or record, edit the transcript, preview the resolved action, edit fields, then confirm. Preview records expire after 30 minutes. Repeated confirmation of the same proposal returns the existing result, even across concurrent requests. A matching review-ready task is only suggested when its full meaningful title occurs in an activity; completing it requires a separate action.

The stored `User.timeZone` drives day boundaries and display (default `Asia/Kolkata`). Timed values are stored in UTC. A date-only task deadline uses a separate field and never implies midnight or a time the user did not give. A request for yesterday's recap includes yesterday's activities/completions and clearly separate **currently pending** and **all-date delegated** lists, with task/activity links.

## Assistant and voice providers

The default mock is deterministic and does not call an LLM. Supported examples:

```text
I reviewed the Gandhari first cut this morning.
I reviewed the Gandhari first cut. Remind me in five minutes to send feedback.
Save this idea for Gandhari. Open with the dialogue before the title card.
Remind me to review the poster tomorrow at 5 PM.
Assign the Gandhari dialogue reel to Barani by Friday at 5 PM.
Assign the Gandhari poster to Meera by Friday.
What did I do yesterday, and what's still pending?
```

Mock parsing supports today, yesterday, tomorrow, weekdays, ISO dates, AM/PM, and 24-hour `HH:mm` times. Unsupported requests produce guidance; ambiguous names and reminder times produce clarification without a write. Choose a full employee name and resubmit or use the manual form. Weekdays resolve to the next occurrence including the current day; the exact resolved date appears in the editable preview. Past reminder times are rejected.

For live interpretation set `ASSISTANT_PROVIDER=openai`, `LLM_API_KEY`, `LLM_MODEL`, and optionally `LLM_BASE_URL` for an OpenAI-compatible chat-completions endpoint. LLM output is validated with Zod. It supplies literal names and date phrases, never trusted database IDs. Application code resolves identities and rechecks permissions on confirmation. Recaps are deterministic renders of authorized database records, preventing invented history.

For live transcription set `STT_PROVIDER=openai`, `STT_API_KEY`, `STT_MODEL`, and optionally `STT_BASE_URL`. Audio travels through the authenticated server route; keys never reach the browser. Supported audio containers are WebM, MP4, Ogg, and WAV. Uploads are bounded to 5 MB, the client stops at 59 seconds, and server-side ffprobe measures actual packets to enforce 60 seconds. Clips remain in process memory and are not saved to disk. Live providers may retain data according to their own settings.

The fake microphone transcript has been removed. Without configured server speech credentials, the mic uses browser speech recognition if available; otherwise it explains the problem and preserves text input. English, Hindi, and Tamil can be selected. Browser recognition may send audio to the browser vendor's speech service and is not supported uniformly across browsers. For reliable mixed-language capture, configure server transcription and select Auto / mixed. This does not enable an always-listening Alexa wake word. A phone requires HTTPS (localhost is exempt on a desktop); set `AUTH_URL` to that exact public origin. Live phone speech and multilingual accuracy require real-device testing.

## Reminder delivery

Run one dispatch pass:

```powershell
npm run reminders
```

For an active local demo, run this loop in a separate terminal:

```powershell
npm run reminders:watch
```

Create a reminder a minute or two in the future, then leave the loop running. With `EMAIL_PROVIDER=mock`, `EmailReceipt` stores one receipt per reminder; no real email is sent. Inspect with `npx prisma studio`, or check the Sent state in the UI.

For live delivery use `EMAIL_PROVIDER=resend`, `EMAIL_API_KEY`, and a verified `EMAIL_FROM`. The server submits plain-text email with the reminder ID as the provider idempotency key. In deployment, schedule an HTTPS **POST** to `/api/cron/reminders` every minute with `Authorization: Bearer <CRON_SECRET>`, or run the CLI with the same database/environment. Never expose that secret to clients.

The worker claims batches with `FOR UPDATE SKIP LOCKED`. Overlapping runs cannot claim the same active reminder. Stale processing leases recover after ten minutes. Failures back off exponentially, up to five attempts; details appear in the UI. Mock receipts use a unique reminder ID, and live requests reuse the same idempotency key. As with any external mail system, crash recovery beyond the provider's idempotency retention cannot guarantee exactly-once delivery indefinitely; investigate exhausted failures rather than creating a second reminder blindly.

## WhatsApp adapter

The live `/api/whatsapp` endpoint intentionally returns 503. No setting enables unauthenticated provider traffic. Before implementing a real adapter, verify a message from the client's **exact existing group** and confirm the provider supplies account, group, sender, message, and mention identifiers. Then implement the provider's signature/authenticity verifier at the boundary, normalize the event, and call `handleAssignment`.

The provider-independent handler accepts only the configured group and approved sender IDs, ignores non-`TASK` chat, maps a provisioned identity to an employee, and deduplicates `(provider, accountId, messageId)` under a PostgreSQL transaction lock. Unknown mentions or unclear deadlines are recorded as `UNMATCHED` and shown to the owner in Team tasks. It never guesses a person. The seeded identity is explicitly **sample/local**, not a verified real WhatsApp identity.

An owner can POST a sample through `/api/app` while `DEMO_MODE=true` (session cookie and matching Origin required):

```json
{
  "kind": "whatsapp-sample",
  "event": {
    "groupId": "demo-creative-team",
    "senderId": "demo-owner",
    "messageId": "demo-assignment-001",
    "mentionId": "demo-barani-identity",
    "text": "TASK @Barani — Revise the Gandhari poster | Due: Friday 5 PM"
  }
}
```

This entry point forces `provider=sample` and `accountId=local`. Sending it twice creates one task. The integration test runs this concurrently and also tests unknown mentions and unapproved senders. Live WhatsApp group delivery has not been tested.

## Accounts and authorization

There is no public registration or role selection. Create employee accounts explicitly:

```powershell
$env:PROVISION_PASSWORD='a-unique-long-password'
npm run provision -- 'Employee Name' 'employee@example.com'
Remove-Item Env:PROVISION_PASSWORD
```

Provision the initial production owner through a trusted database administration process with a bcrypt password hash; never use the demo seed for production. `User.timeZone` can be set there to a valid IANA zone. Auth.js uses signed/encrypted JWT sessions and re-fetches the acting user from the database on every application request. Client-supplied roles or author IDs are ignored. Credentials are bcrypt-hashed. Deploy behind HTTPS and use platform-level login/API rate limiting before exposing it publicly.

Every task read and mutation is scoped on the server. Employees can access only their assignments and permitted transitions. Activities and reminders are always scoped to their author/owner; private notes to their author. Shared notes and project names belong to this single team. Do not reuse this schema as a multi-tenant service without adding team isolation.

## Environment reference

See `.env.example` for all variables. `DATABASE_URL`, `AUTH_SECRET`, `AUTH_URL`, and `CRON_SECRET` are required. `AUTH_TRUST_HOST=true` assumes a trusted reverse proxy. `DEMO_MODE` enables seeding and authenticated sample imports only; it does not bypass sign-in. Set it to false in production. Provider selection and keys are server-only. `WHATSAPP_LIVE_ENABLED` documents the disabled rollout state; it does not bypass the unimplemented authenticity boundary.

## Checks and production

```powershell
npm run lint
npm run typecheck
npm test
npm run build
# Start the app before running browser tests:
npx playwright test
# Production server (stop dev first if using port 3000):
npm start
```

`npm test` requires a migrated, seeded local demo database and mock providers. It exercises actual PostgreSQL transactions and cleans its own test records. Browser tests use installed Microsoft Edge in headless mode; set a supported browser channel in `playwright.config.ts` on another OS. They use real Auth.js sign-ins and HTTP endpoints and leave clearly labeled browser demo records. Screenshots and failure traces go into ignored `test-results/`.

The focused command `npx playwright test tests/browser/first-demo.spec.ts` runs the exact typed two-action demo and waits for the actual five-minute deadline (no clock acceleration), then verifies one mock receipt and no early delivery. It takes about five minutes and leaves the confirmed demo records in the database. `npm test` additionally covers atomic rollback, edited fields, concurrent confirmation retries, cross-midnight relative dates, private access, and future reminders staying pending. Missing speech credentials now return a clear 503 instead of a synthetic transcript. Browser tests inject a recognition event to verify UI wiring; this is not a real microphone or multilingual accuracy test.

Verified on 4 December 2026: all five database/audio tests passed, both browser tests passed, lint and TypeScript passed, and the production build succeeded. The first-demo browser test ran for 5.1 minutes, waiting for the real deadline and verifying a single mock receipt with one delivery attempt after the scheduled time. The app on port 3000 was reused; local PostgreSQL and the mock worker were started for this demo. No live LLM, speech, or email keys were configured. A physical phone microphone and real email delivery remain untested.

For deployment use a Node server with PostgreSQL, set environment variables, run `npm ci`, `npx prisma generate`, `npm run db:migrate`, `npm run build`, and `npm start`. The ffprobe binary must match the deployment OS; install dependencies on that OS. Run migrations before accepting traffic. Configure the reminder schedule separately. This app was requested in the local workspace and has not been published to a hosting service.

## Verification scope

Database tests cover local-day and DST boundaries, private record isolation, employee permissions, URL validation, status transitions, completedAt reopening, name ambiguity, recap data, double confirmation, overlapping reminder jobs, mock email receipts, duplicate WhatsApp events, device tokens, privacy-field validation, reviewed time attribution, timer concurrency, and notifications. Audio tests measure a synthetic WAV and reject overlong/corrupt clips. Browser tests cover mobile layout, capture, messages, history/Today navigation, desktop-sample review, hours charts, reminders, assignment/delivery/review, and direct HTTP access denials.

Physical phone microphone quality and live LLM, speech, email, and WhatsApp delivery require real devices/credentials. No real email or WhatsApp group message has been sent.

Verified on 2 December 2026: lint and TypeScript passed; all three automated database/audio tests passed; the mobile browser acceptance test passed (including sign-out); the production build succeeded. The core browser workflow also passed against `next start` on port 3001. Mock reminders were dispatched once under overlapping worker runs, and the reminder CLI ran successfully. The dependency audit reported zero vulnerabilities. The app and database were run for verification and stopped afterward; use the two-terminal startup above to reopen the saved workspace.
=======
# Crock-assistant
PA
>>>>>>> 22a165beed61afddcd05454fbee73577343178d4
