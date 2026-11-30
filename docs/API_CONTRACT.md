# CallSaathi API contract v1

The [frontend mocks](frontend_mocks.json) contain labelled examples of this contract. The JSON file contains explicitly labelled examples, including request bodies, path/query parameters, status codes, responses and alternate cases for the frontend. The server implements the 29 operations below. The FastAPI server serves Swagger UI at `/docs` and OpenAPI at `/openapi.json`. Announce any incompatible schema changes before frontend adoption.

## Transport and authorization

- Local base URL will be `http://127.0.0.1:8000`. Configure the Vite origin in backend CORS. Requests and responses use UTF-8 JSON unless specified. A 204 has an empty body.
- **Public** requires no token. **Owner** uses `Authorization: Bearer <demo-owner-token>`. This fixed credential is for a single fictional demo owner and is for local demo authentication. Keep provider keys server-side. **Caller** uses `Authorization: Bearer <call_token>`, an opaque token scoped to the active simulated call ID. Call tokens have no owner privileges, expire when the call is finalized and are never written to logs. The owner can use the transcription endpoint for their own voice.
- IDs are opaque strings. `ISODateTime` means RFC 3339 with an offset. Use Asia/Kolkata for interpreting owner-local reminder dates. Durations such as `latency_ms` are nonnegative integer milliseconds measured by the backend. `?field` means optional, `T|null` means nullable, and `[T]` means array. Required keys appear even if their value is null.
- The error body is always `{"error":{"code":"invalid_request","message":"Explain what to correct"}}`. The shared fixture has examples. Use 400 for a semantically invalid request, 401 for missing/invalid credentials, 403 for valid credentials lacking permission, 404 for a missing resource in scope, 409 for a state conflict, 413 for oversize audio, 415 for unsupported audio, 422 for malformed fields or unclear audio, 501 for an unfinished operation and 503 for a temporarily unavailable provider. Provider bodies and validation input values stay out of client errors.
- The table names the exact JSON fixture keys. Each entry has `mock: true` alongside its request, status and response, so fixture data can be presented as simulated. Public/owner/caller permissions are defined per row.

## Operations

| Operation | Auth | Request | Success |
| --- | --- | --- | --- |
| `GET /api/health` | Public | None | 200 `Health` |
| `GET /api/profile` | Owner | None | 200 `Profile` |
| `PUT /api/profile` | Owner | `ProfileInput` | 200 `Profile` |
| `POST /api/calls/start` | Owner | `{caller_number: string, simulate_ringing?: boolean}` | 200 `CallStart` |
| `POST /api/calls/resolve-ringing` | Owner | `{call_id: ID, answered: boolean}` | 200 `CallStart` |
| `POST /api/calls/message` | Caller | `{call_id: ID, text: string}` | 200 `CallTurn` |
| `POST /api/calls/end` | Caller | `{call_id: ID}` | 200 `CallEnd` |
| `GET /api/calls` | Owner | Optional query `q: string` | 200 `{items: [CallRow]}` |
| `GET /api/calls/{id}` | Owner | Path call ID | 200 `CallDetail` |
| `PATCH /api/calls/{id}` | Owner | Path call ID, `{reviewed: boolean}` | 200 `CallRow` |
| `POST /api/calls/{id}/recording` | Caller | Path call ID and one raw audio clip after consent | 204 |
| `GET /api/calls/{id}/audio` | Owner | Path call ID | 200 audio bytes with the saved media type |
| `DELETE /api/calls/{id}/audio` | Owner | Path call ID, query `confirm=true` | 204 |
| `DELETE /api/calls/{id}` | Owner | Path call ID, query `confirm=true` | 204 |
| `GET /api/inbox` | Owner | None | 200 `{items: [Notification]}` |
| `POST /api/assistant/chat` | Owner | `{text: string, conversation_id?: ID, confirmation_id?: ID}` | 200 `AssistantTurn` |
| `GET /api/tasks` | Owner | Optional query `status: pending\|completed` | 200 `{items: [Task]}` |
| `PATCH /api/tasks/{id}` | Owner | Path task ID, `{status?: pending\|completed, due_at?: ISODateTime\|null}` with at least one field | 200 `Task` |
| `GET /api/reminders` | Owner | None | 200 `{items: [Reminder]}` |
| `POST /api/reminders` | Owner | `{title: string, due_at: ISODateTime, call_id?: ID, task_id?: ID}` | 201 `Reminder` |
| `POST /api/reminders/{id}/trigger` | Owner | Path reminder ID | 200 `{reminder: Reminder, notification: Notification}` |
| `GET /api/contacts` | Owner | None | 200 `{items: [Contact]}` |
| `PUT /api/contacts` | Owner | `ContactInput` | 200 `Contact` |
| `POST /api/rules/parse` | Owner | `{text: string}` | 200 `{rules: Rules, requires_confirmation: true, explanation: string, mode: Mode}` |
| `GET /api/rules` | Owner | None | 200 `Rules` |
| `PUT /api/rules` | Owner | `{rules: Rules, confirmed: true}` | 200 `Rules` |
| `POST /api/audio/transcribe` | Caller or Owner | Raw MediaRecorder blob with media type header. Caller query `call_id: ID`, `save_recording?: boolean = false`. Owner requests omit both. | 200 `Transcription` |
| `GET /api/settings` | Owner | None | 200 `Settings` |
| `PUT /api/settings` | Owner | `{preferred_language?: Language, unknown_ai_fallback?: boolean}` with at least one value | 200 `Settings` |

## Call and voice schemas

```text
Mode = live | scripted_demo
Language = BCP-47 string (e.g. en-IN, hi-IN) or mixed
Route = ai_handle | take_message | ring_owner | block
Health = {status: "ok", mode: Mode, telephony: "simulated"}
ProfileInput = {display_name: string, business_name: string,
                approved_business_facts: Record<string, string>}
Profile = ProfileInput + {owner_id: ID, timezone: "Asia/Kolkata"}
CallStart = {call_id: ID, route: Route, call_token: string|null,
             greeting: string|null, language: Language|null, mode: Mode, telephony: "simulated",
             ringing_seconds: integer|null}
CallTurn = {call_id: ID, text: string, language: Language|null, consent: boolean,
            closed: boolean, latency_ms: integer, mode: Mode}
CallEnd = {call_id: ID, status: completed|discarded,
           analysis_status: ready|pending|failed|skipped}
CallRow = {call_id: ID, caller_display: string|null, route: Route, occurred_at: ISODateTime,
           summary: string|null, urgency: Priority|null, reviewed: boolean, has_audio: boolean}
CallDetail = CallRow + {transcript: [TranscriptTurn], analysis: CallAnalysis|null,
                        analysis_status: ready|pending|failed|skipped, tasks: [Task]}
TranscriptTurn = {turn_index: integer, role: user|assistant, content: string}
Transcription = {text: string, language: Language|null, saved: boolean, mode: Mode}
AssistantTurn = {conversation_id: ID, text: string, language: Language|null,
                 related_call_ids: [ID], related_task_ids: [ID], pending_confirmation_id: ID|null,
                 latency_ms: integer, mode: Mode}
```

- A non-null `pending_confirmation_id` identifies an unsaved assistant proposal. Send `text: "Confirm"` or `text: "Cancel"` with the same `conversation_id` and the proposal ID. The server validates the current proposal and consumes it on a successful decision. Typing or speaking a confirmation command in the conversation also works without the ID. Another question supersedes the proposal.
- `ring_owner` and `block` return null `call_token`, `greeting` and `language`. They create no AI session. `ring_owner` is a simulator routing result. `take_message` uses the AI session with message-collection behavior. Contact overrides take precedence over group rules, then active busy mode, then the default route.
- An explicit contact `call_handling` choice takes precedence over the routing rules. Contacts include the current `effective_route` for showing their switch state. Simulated calls follow the saved contact, group, busy, and default routes. When an unknown caller is routed to the owner with `simulate_ringing: true` and `unknown_ai_fallback` enabled, the result also has `ringing_seconds: 8`. Send `answered: true` if the owner picks up or `answered: false` when the timer expires. The backend verifies the time. An on-time answer retains owner routing. A timeout starts the AI session with the same call ID.
- For an AI call, `closed: true` signals that the browser should stop taking turns and call `/end` once to finalize, including after withdrawal. `/end` is also valid when the caller hangs up independently. Finalization may return pending post-call analysis. Poll owner call details until the status becomes `ready`, `failed` or `skipped`. Duplicate finalization with the original token can return the same receipt for a short retry window without allowing further turns or audio.
- Record complete, independently decodable blobs per turn using MediaRecorder. Accepted media types are `audio/webm`, `audio/ogg`, `audio/mp4` and `audio/wav` with an optional codecs parameter. The server will cap per-request audio at 10 MiB, validate content and reject silent or unrecognizable audio with 422. Use browser speechSynthesis with the returned language when a voice is available.
- Pre-consent audio is transient and may be sent to the transcription provider. Send `save_recording=false` for every clip recorded before affirmative consent, including the consent utterance. Start a fresh recording after consent. For eligible clips, the API rechecks current consent and call state when committing storage under the call ID. Owner dictation is transcribed without saving the recording. The browser simulator submits caller and receptionist clips in playback order through `POST /api/calls/{id}/recording` after consent, independently of transcription. The playback endpoint serves the saved call recording. A single saved clip plays in its original format. Multiple saved clips play as one WAV assembled in submission order.
- Denial or withdrawal discards the conversation and removes its recordings. Owner audio deletion retains the consented transcript and removes the recording. Complete call deletion removes the recording, transcript, recap and linked tasks/notifications/reminders. Local deletion cannot guarantee deletion by an external AI provider. Nonconsented caller dialogue is excluded from persistent records, including the greeting and grant exchange used to establish consent.

## Post-call and owner schemas

```text
Priority = low | normal | high
Evidence = {turn_index: integer, quote: string}
Finding = {text: string, evidence: [Evidence]}
Measurement = {value: string, unit: string|null, evidence: [Evidence]}
Callback = {requested: boolean, details: string|null, evidence: [Evidence]}
Urgency = {level: Priority, reason: string, evidence: [Evidence]}
ExtractedTask = {title: string, deadline: Finding|null, priority: Priority, evidence: [Evidence]}
CallAnalysis = {summary: Finding|null, important_points: [Finding], caller_name: Finding|null,
                purpose: Finding|null, quantities: [Measurement], amounts: [Measurement],
                deadlines: [Finding], callback: Callback|null, urgency: Urgency|null,
                tasks: [ExtractedTask]}
Task = ExtractedTask + {task_id: ID, call_id: ID, due_at: ISODateTime|null,
                        status: pending|completed}
Notification = {notification_id: ID, kind: call_recap|reminder, title: string,
                body: string, call_id: ID|null, reminder_id: ID|null,
                created_at: ISODateTime, reviewed: boolean, urgency: Priority|null}
Reminder = {reminder_id: ID, title: string, due_at: ISODateTime, call_id: ID|null,
            task_id: ID|null, status: scheduled|triggered}
AssistantTurn = {conversation_id: ID, text: string, language: Language|null,
                 related_call_ids: [ID], related_task_ids: [ID], latency_ms: integer,
                 mode: Mode}
ContactInput = {contact_id?: ID, name: string, number: string, group: family|customer|other,
                call_handling?: rules|ring_owner|ai_handle, keep_history?: boolean}
Contact = ContactInput with required contact_id, call_handling, keep_history and effective_route: Route
Rules = {default_route: Route, busy_until: ISODateTime|null, busy_route: Route,
         group_routes: Record<family|customer|other, Route>,
         contact_overrides: [{contact_id: ID, route: Route}]}
Settings = {preferred_language: Language, mode: Mode, timezone: "Asia/Kolkata",
            retention_days: integer, unknown_ring_seconds: integer, unknown_ai_fallback: boolean}
```

- Extracted values and evidence preserve original script and wording. Evidence indices are zero-based indices from the receptionist snapshot, starting at 3 for post-consent dialogue. Preserve those indices on the stored transcript. `CallAnalysis` is the validated analyzer output. The datastore supplies IDs and task status. Keep `due_at` null until a time is safely established. A requested delivery deadline does not set a quotation task's deadline. Newly analyzed, evidence-backed deadlines resolve from the call's original timestamp in Asia/Kolkata and are served as UTC timestamps. The application treats an explicit today/tomorrow evening deadline as 18:00 IST. Unresolved dates remain visible as their original text. A dated request supports `normal` urgency. Explicit urgency or a no-rush statement can support `high` or `low`. A completed analysis can still have null urgency when the caller provides no urgency evidence.
- `PUT /api/contacts` upserts by `contact_id` when supplied or by unique normalized number. `PUT /api/rules` replaces the complete rule set only after confirmation. Partial `group_routes` maps are permitted, and a null `busy_until` disables busy mode.
- The backend deletes calls older than 20 days on startup and hourly while running. Contacts with `keep_history: true` are exempt. Deletion also removes stored audio, transcripts, call recaps, linked tasks and reminders, and affected assistant context.
- Reminders survive restart. Scheduled reminders become inbox notifications when due. The demo trigger is idempotent and returns the existing notification if already triggered. Call review updates the associated recap notification. Sort calls, inbox and tasks newest first by their server-side creation time, and reminders earliest due first.
