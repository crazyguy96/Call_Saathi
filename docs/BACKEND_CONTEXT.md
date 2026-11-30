# CallSaathi AI backend context

The [project root](../) contains the running FastAPI backend and its paired [React frontend](../frontend/). The caller pipeline uses the first multilingual backend, integrated with the current call handoff, retention, and owner assistant. See the [API contract](API_CONTRACT.md) and [OpenAPI schema](openapi.json) for the 28-operation interface.

## Startup

Run `./run.sh live` from the project root to start port 3001 with the private backend configuration, or `./run.sh demo` to start the separate scripted database on port 3000. See the [run guide](../README.md) for setup and Docker. A single Uvicorn worker keeps caller tokens and active sessions together. SQLite persists finalized calls and owner data.

## From a simulated call to an inbox recap

1. **Start and route.** The frontend sends `POST /api/calls/start` with the owner bearer token. The backend normalizes the number and applies an explicit contact choice, a saved contact override, a group route, active busy mode, or the default route. In the integrated simulator, an unknown unblocked number can ring for eight seconds. The frontend sends the result to `POST /api/calls/resolve-ringing`, and the server enforces the timeout. AI-handled routes receive a call ID, a scoped caller token, and a greeting.
2. **Ask for consent.** The receptionist handles the consent exchange through `POST /api/calls/message`. Explicit consent is required before storage. Consent refusal or withdrawal drops the pending recording and conversation. The saved transcript begins after the greeting and consent exchange.
3. **Transcribe and converse.** With voice input, the browser sends a raw audio blob and its MIME type to `POST /api/audio/transcribe`. Caller uploads include the call ID and use its caller token. Owner dictation uses the owner token, with no call ID or save flag. PyAV checks and converts supported audio to 16 kHz mono PCM WAV for transcription. The frontend then sends the returned text to the caller or assistant endpoint. Replies include language metadata for browser speech synthesis.
4. **Finalize.** The frontend calls `POST /api/calls/end` with the caller token. The backend saves the consented transcript and any eligible audio first. It then analyzes the call and returns `ready`, `failed`, or `skipped`. While analysis runs, a separate read can see `pending`. A failed recap can be retried through the original finalization request during the short receipt window. The saved speech remains available when analysis fails.
5. **Extract and save.** The analysis contains the recap, findings, caller-only evidence, quantities, amounts, urgency, deadlines, and tasks. `post_call.py` validates the evidence and keeps each due date with the action it actually qualifies. `deadlines.py` resolves supported phrases from the original call date in India time. SQLite stores UTC timestamps. The call, tasks and recap are available in Call History, the Tasks panel and Messages after finalization.
6. **Review and follow up.** The owner can review the call, complete tasks, ask the assistant about it, or create a reminder. Creating a task and scheduling a reminder are separate operations. The backend promotes due reminders into the inbox.

## Storage, audio, and access

- **Owner access** uses a bearer token for calls, tasks, contacts, settings, inbox, reminders and assistant chat. A **caller token** is scoped to the matching simulated call and can submit turns, audio and finalization. Browser demo OTP is local onboarding and does not grant backend access or send an SMS.
- SQLite stores the owner profile, contacts, routing rules, calls, audio, tasks, notifications, reminders and assistant conversation state. Call detail includes the transcript, the analysis and the linked tasks. Task status and due times can change independently of the original extracted evidence.
- Pending audio is staged in memory after consent. A single saved clip can be played in its original format. Multiple clips are assembled into a WAV. Owner-only playback uses `GET /api/calls/{id}/audio` and the frontend creates a temporary blob URL. Audio-only deletion preserves the transcript and tasks. Full deletion removes associated records.
- The integrated backend checks its **20-day** retention policy at startup and hourly. A contact with **Keep call history** enabled is exempt. Expiry removes the call and linked recordings, recaps, tasks and reminders, and clears associated assistant context. These controls apply to CallSaathi's SQLite data. Live speech or text can be sent to configured providers for processing.
- The API is single-owner and both workspaces use simulated telephony. The onboarding forwarding guide explains a future connected-number setup. There is no inbound carrier or outbound dialing service wired to these backends.

## How the owner assistant works

`POST /api/assistant/chat` takes `text` and an optional `conversation_id`. The backend plans an intent, retrieves records or performs an allowed action, persists context, then returns text, language, and related call and task IDs. The frontend reuses the ID across voice and text follow-ups.

- **Saved records:** Pending tasks, calls, counts, briefings, reminders and routing settings are read from the database. Counts use India-local date boundaries and distinguish saved call count from identified callers. They represent the stored call log.
- **Grounded answers:** For broader questions about the workspace, the integrated assistant selects a bounded set of relevant records for the model. In live mode it can also answer general questions and keeps the last four general exchanges for context.
- **Saved audio:** An explicit request to listen to or transcribe a saved call can re-transcribe its audio when exactly one record is identified. If the recording is missing, inaccessible or unclear, the assistant reports that and can link the call for playback.
- **Writes:** The assistant previews task completion or a new reminder and requires confirmation before saving. Rule parsing only previews changes. The owner must explicitly confirm through the rules endpoint.

## Code map

| File | Responsibility |
| --- | --- |
| [api.py](../api.py) | FastAPI entry point and startup, request schemas, auth, call sessions, routing endpoints, and lifecycle tasks. |
| [storage.py](../storage.py) | SQLite schema and migrations, transactional writes, rule resolution, call queries, retention and reminder promotion. |
| [receptionist.py](../receptionist.py) | Consent, caller dialogue, and approved public facts. When a live reply selects an approved fact key, the server uses the saved answer. |
| [audio.py](../audio.py) | Format and size checks, decoding, temporary audio staging, WAV assembly and Groq Whisper requests. |
| [post_call.py](../post_call.py) and [deadlines.py](../deadlines.py) | Analysis schema, caller evidence, action-specific deadlines and India-local time handling. |
| [assistant.py](../assistant.py) | Owner intents, workspace retrieval, call counts, context, reminders and rule previews. |
| [llm_client.py](../llm_client.py) and [demo.py](../demo.py) | Provider setup, retry and optional fallback, deterministic responses and seed records for the demo. |
| [frontend/src/api.ts](../frontend/src/api.ts) | Owner and caller API clients used by the React app. |
| [multilingual.py](../multilingual.py) and [verify_multilingual.py](../tests/verify_multilingual.py) | Original multilingual language tags and evidence matching, controlled fixtures, saved-response replay, and live multilingual checks. |

## Multilingual pipeline

The backend uses the original archive’s language tags, consent and mid-call language handling, and regional recap verification. It preserves original wording and resolves supported task deadlines separately. The 30 controlled scenarios in [the regression suite](../tests/test_multilingual.py) exercise these paths with fixture responses. They do not certify live provider behavior, microphone accuracy, or browser voices. See the [implementation brief](CallSaathi-Batch6-Multilingual-Implementation-Brief.md) for scenario scope.
