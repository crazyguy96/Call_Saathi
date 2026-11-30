# CallSaathi frontend context

This handoff describes the current CallSaathi owner workspace in [../frontend](../frontend). It covers the React app that runs with the FastAPI backend in the same folder. Use the [PRD](PRD.md) for product requirements and [UI-UX.md](UI-UX.md) for design decisions and planned flows.

## What the app does

CallSaathi is an owner workspace for reviewing calls, reading recaps, managing follow-ups, and changing how incoming calls are routed. There are two AI experiences. **AI Assistant** answers the owner’s questions about the workspace and can propose task completion or a new reminder. **Simulate a call** opens a separate conversation where the tester plays the caller and the AI acts as the receptionist.

| Mode | What runs |
| --- | --- |
| **Live AI** | The backend uses the configured AI provider for conversation and Groq Whisper for audio transcription. The owner signs in with a private backend-issued token. The current local app is at [port 3001](http://127.0.0.1:3001/#assistant). |
| **Key-free demo** | The backend uses scripted responses and a separate SQLite database with fictional records. The default local demo is at [port 3000](http://127.0.0.1:3000). |

Phone calls are simulated in both modes. The Jio guide in onboarding explains how forwarding would work once an Indian destination number is connected. The current app uses on-screen verification and in-app notifications. Carrier call handling, SMS verification, and operating-system push notifications are future work.

The live simulator uses the caller pipeline from the first multilingual archive. The backend carries language tags across turns and can keep regional wording as evidence while resolving supported task deadlines for the frontend. Spoken replies depend on the browser’s available voices.

## Screens and navigation

The app uses URL hashes and React state. The first completed setup opens **Call History**. Returning users can follow a direct link to a tab or call record.

| Screen | Route | Current behavior |
| --- | --- | --- |
| First-run setup | Startup gate on a fresh browser origin | Collect name and phone number, display a six-digit code that expires after five minutes, and ask the user to choose Student, Businessperson, Business owner, or Individual. Includes the optional iPhone and Jio forwarding guide. |
| Call History | `#calls` | Search and filter the call log, grouped by date in the workspace timezone. Rows show caller, route, urgency, and recording availability. Launch the simulator or jump to tasks. |
| Call detail | `#calls/<call_id>` | Read the recap, transcript, evidence, extracted facts, and related tasks. Open the recording on demand, delete the recording after confirmation, mark the call reviewed, or ask the assistant about it. |
| Messages | `#messages` | Show call recaps from the inbox and open their source calls. Reviewing a call updates the recap’s review state. |
| Notifications | `#notifications` | Show urgent reports and pending high-priority tasks due today, followed by tasks, due reminders, and the reminder list. `#notifications/tasks` jumps to the task panel. Task cards and reminder dialogs link back to the call where available. |
| Settings | `#settings` | Manage unknown-caller handoff, the one-hour Busy mode shortcut, contact routing and retention, typed or dictated smart rules, business profile and approved public answers, preferred language, and a downloadable bug report. |
| AI Assistant | `#assistant` | Open in Voice by default or switch to Text. See call counts, ask general or workspace questions, follow source links, and review proposed changes. |

**Owner access**, related-task and reminder details, and the call simulator are dialogs managed by the app shell. Settings contact editing, rule preview, and reporting have their own UI state.

## User flows

### Owner Assistant

1. Voice and Text share one conversation. The app sends each question to `POST /api/assistant/chat` and keeps the returned `conversation_id` for follow-ups. **New conversation** clears the current frontend conversation. In Text, Enter sends and Shift+Enter adds a line.
2. The dashboard shows total saved calls, calls handled by AI or message-taking, and high-urgency calls. These dashboard totals cover the returned call log. A question about **today’s** calls uses the backend’s date-scoped count, which can distinguish call volume from distinct identified callers.
3. The backend can retrieve workspace records and answer from recaps, transcripts, tasks, reminders, and inbox items. It can transcribe a specific saved recording when asked. Named-caller questions produce a short answer from the matching date and call records. The frontend renders the reply and uses returned call and task IDs for links in Text.
4. Task completion and reminder creation through the assistant return a preview with a `pending_confirmation_id`. **Confirm change** or **Cancel** sends a decision with the same conversation and proposal ID. The server checks that the proposal is current and applies a confirmed change once. A new question supersedes the pending preview. Spoken or typed confirmation commands also work. Direct actions in the Tasks panel use the task API. Routing proposals use the separate preview and confirmation flow in Settings.

### Voice and audio

- In **Live AI**, the owner assistant captures microphone audio with `MediaRecorder`, posts it to the backend transcription endpoint, then submits the returned text as a chat turn. In the **key-free demo**, the assistant can use the browser’s speech-recognition service where available. Text input provides a fallback.
- The blue waveform uses microphone levels for live capture and browser events for demo speech detection and playback. The app supports stopping, finishing capture, replaying, and previewing a voice. Reply speech uses the browser’s available English or Hindi voices, with a language match when available. The selected voice is stored in the browser. The app can resume listening after a spoken turn and pauses after an action preview.
- Switching to Text stops microphone capture and playback while preserving the conversation. Reduced-motion preferences turn off waveform animation. Owner dictation and receptionist audio use distinct authorization contexts.

### Simulated receptionist call

1. From Call History, select **Simulate a call**. Choose a saved contact in live mode, use a demo caller in scripted mode, or enter a number. The backend selects owner ringing, AI answering, message-taking, or blocking.
2. An eligible unknown caller can ring first. With handoff enabled, the simulator shows the backend-provided countdown, normally eight seconds. The tester can answer as owner during the countdown or let the call reach the AI.
3. For an AI session, the caller can type in either mode, use the sample audio in scripted mode, or record a microphone reply in live mode. The UI displays recording consent. It requests recording storage only for eligible post-consent audio.
4. End the call or let the backend close it. The UI distinguishes a ready recap, pending or failed analysis, a call saved without a recap, and a discarded call. Eligible saved calls open in Call History. Retry controls handle failed finalization or analysis when the caller token is still usable.

## Code map

| File | Responsibility |
| --- | --- |
| [index.html](../frontend/index.html) and [main.tsx](../frontend/src/main.tsx) | HTML entry, React mount, onboarding gate, hash navigation, app shell, owner authentication, cross-screen state, data refresh, and assistant conversation state. |
| [Onboarding.tsx](../frontend/src/Onboarding.tsx) | First-run steps, verification challenge, category selection, local profile, and forwarding guide. |
| [Assistant.tsx](../frontend/src/Assistant.tsx) and [useBrowserVoice.ts](../frontend/src/useBrowserVoice.ts) | Voice and Text UI, waveform, quick questions, chat source links, action previews, and browser speech recognition. |
| [Records.tsx](../frontend/src/Records.tsx) | Call log and detail, recording playback and deletion, evidence links, inbox, tasks, alerts, and reminders. |
| [Settings.tsx](../frontend/src/Settings.tsx) and [BusinessProfile.tsx](../frontend/src/BusinessProfile.tsx) | Routing and contact controls, rule preview and confirmation, preferences, downloaded reports, and approved answers for the receptionist. |
| [Simulator.tsx](../frontend/src/Simulator.tsx) | Caller simulation, routing countdown, consent, chat and audio turns, and call finalization. |
| [api.ts](../frontend/src/api.ts) | Typed health, owner, and caller operations, bearer headers, JSON and audio payloads, errors, and date formatting. |
| [ui.tsx](../frontend/src/ui.tsx) | Shared loading, empty, error, urgency and dialog components, resource fetching, recording, and speech playback hooks. |
| [style.css](../frontend/src/style.css) and [logo](../frontend/src/assets/callsaathi-mark.png) | Shared black-and-blue theme, responsive layouts, motion and focus rules, and the branded ribbon mark. |

## Architecture, state, and API

- **Stack** uses React 18, TypeScript, Vite, Lucide icons, and plain CSS. State lives in React hooks. Navigation uses hash changes without a router package.
- **Browser storage** keeps the setup name, last four phone digits, and category under `callsaathi.owner-setup.v1`. It keeps the voice preference under `callsaathi.assistantVoice`. The private owner token and the assistant’s on-screen conversation live in React memory. Reloading may prompt for owner access again. Browser storage is scoped to the origin, so the live and demo ports have separate setup state.
- **Backend state** holds the business profile, call history, recordings, tasks, reminders, settings, routing rules, and assistant follow-up context. The owner credential accesses workspace endpoints. The scoped caller credential lets the simulator continue its current call. Provider keys stay on the backend.
- **Refresh behavior** uses a shared version counter after relevant writes. `useResource` aborts superseded reads and skips scheduled polling while the page is hidden. Health polls every 15 seconds. Inbox, reminders, and open call details poll every five seconds. Settings polls contacts and rules every 12 seconds.
- **Transport** defaults to same-origin `/api`. Vite proxies to `CALLSAATHI_API_TARGET`, defaulting to local port 8000. Container builds serve static assets through Nginx and proxy to the API service. `VITE_API_BASE_URL` is an optional public build-time base URL for a split frontend and API.

| Area | Main endpoints |
| --- | --- |
| Startup and preferences | `GET /api/health`, `GET/PUT /api/profile`, `GET/PUT /api/settings` |
| Call History and audio | `GET /api/calls`, `GET/PATCH /api/calls/{id}`, `GET/DELETE /api/calls/{id}/audio` |
| Assistant and follow-ups | `POST /api/assistant/chat`, `GET /api/inbox`, `GET /api/reminders`, `GET /api/tasks`, `PATCH /api/tasks/{id}` |
| Contacts and routing | `GET/PUT /api/contacts`, `GET/PUT /api/rules`, `POST /api/rules/parse` |
| Simulated calls and speech | `POST /api/calls/start`, `POST /api/calls/resolve-ringing`, `POST /api/calls/message`, `POST /api/calls/end`, `POST /api/audio/transcribe` |

See the [API contract](API_CONTRACT.md) and [OpenAPI schema](openapi.json) for request shapes, authorization, and response states. Audio playback is fetched with authorization and exposed through a local object URL that is revoked when the clip is replaced or the view unmounts.

## Design and local verification

The page background is near black `#080B10`, panels are blue-black `#101620`, and the primary action and waveform use `#80B6FF`. The shared ribbon mark appears in setup and navigation. Desktop uses a sidebar. At widths up to 790 px it changes to a fixed bottom navigation bar with safe-area padding. The UI uses status and alert announcements, visible keyboard focus, and separate loading, empty, failure, and success states.

From the project root, run `./run.sh demo` for the scripted stack. For live mode, follow the [local startup instructions](../README.md#run-locally) to start the backend on port 8001 and preview on port 3001. From the frontend directory, `npm run build` runs TypeScript checking and produces `dist/`. Use `npm run dev` for editing with a running backend.

For a frontend smoke check, open a saved call and its recording, run a simulated customer call, and confirm the recap appears in Messages. In AI Assistant, ask for today’s count and a reminder, confirm the preview appears in both conversation modes, then cancel and check that no reminder was added. Check navigation at desktop and phone widths and use a supported browser for microphone and voice playback.
