# CallSaathi AI product requirements

## Goal

Give a busy small-business owner a voice-first way to handle a simulated incoming call, recover its important details, and act on follow-ups. A judge should be able to complete the workflow locally without API keys or an external account.

## Live AI pilot

Use the Team Dominators deck’s workflow as the current product reference. In live mode, Groq GPT-OSS 120B handles conversations and Groq Whisper Large V3 transcribes voice. Gemini may be configured as a conversation fallback. The environment keeps the credentials server-side and strict live mode requires a private owner token. Live accounts start with their own empty workspace and can set the business name and approved public answers. Owner voice rules always go through preview and confirmation.

The reference acceptance path is Rahul’s Hinglish request for 100 steel-sheet units. Delivery is due the following day at 6 PM IST. The quotation is a separate undated task. Preserve the caller’s words as evidence and make the tasks available to the owner assistant. Carrier calls, production authentication, native apps, and external calendar or messaging services remain public-launch work in the deck.

## Multilingual caller backend

The integrated caller pipeline uses the first multilingual backend. Its conversation and post-call recap target the 30 scenarios in the [multilingual implementation brief](CallSaathi-Batch6-Multilingual-Implementation-Brief.md), including native scripts, Romanized text, and language changes within and between turns. Keep English, Hindi, and Hinglish as the repeatable key-free demo cases. Regional conversations use the live provider, and verification tracks provider behavior and microphone coverage explicitly.

- Preserve original caller text and citations while validating normalized quantities and task timing. Save the caller’s name in its original script. Reject unsupported or corrected facts and keep independently supported ones.
- Save a due timestamp only when the caller clearly assigns it to that task. Keep vague timing as source text. Owner-created reminders remain independent from task due dates.
- Preserve the integrated API, including timed unknown-call handoff, consent and withdrawal rules, existing SQLite records, and provider fallback. Track controlled checks, replay of original captures, and live verification separately for all 30 scenario IDs.

## Hackathon scope

- Five tabs in this order: **Call History**, **Messages**, **Notifications**, **Settings**, **AI Assistant**. Call History is the first screen. The simulator opens from Call History. See [UI-UX.md](UI-UX.md) for the visual and interaction specification.
- First-run setup collects the owner’s name and phone number, presents an expiring on-screen demo code, and asks for the owner’s category. Store only the name, category, and last four phone digits in the browser. Use the name in AI Assistant’s greeting. Offer an optional Jio forwarding guide that explains the connected-number prerequisite and lets setup continue with simulated calls. Real SMS verification remains a separate milestone.
- Simulate calls using a phone number or the existing demo contacts. Show the route returned by the backend. In AI-handled calls, support consent, caller dialogue, spoken replies, and finalization.
- Show backend-generated recaps, transcripts, evidence, tasks, and due reminders. Support task completion, call review, and authenticated playback and deletion of saved recordings.
- Use a phone-style call log grouped by owner-local date. In Notifications, show urgent caller reports and pending high-priority tasks due today in **High alerts**. Show every task in a separate **Tasks** panel, including completed tasks and tasks without a deadline. Completing a task removes its high alert while keeping any urgent caller report visible.
- Support assistant follow-ups, record links, and reminder creation. Preview the exact task or reminder change and wait for owner confirmation in the assistant before saving. Allow the owner to cancel the preview. In live mode, answer general owner questions with the configured model and keep recent general conversation for follow-ups. Answer call counts from the saved call log in the workspace timezone. For a named caller’s reason, use the requested date, combine matching calls into a brief answer, and include actionable requests and deadlines. Retrieve relevant saved records for questions about the workspace, and transcribe an identified saved recording when the owner asks to listen to it. Validate source links against the retrieved records. Treat caller content as data, with no authority to perform owner actions. Log the selected action, link counts, and latency without logging conversation or recording contents. Let owners dictate or type smart rules, preview the result, and confirm before activation.
- Use `scripted_demo` for key-free evaluation and expose the backend-reported mode and simulated telephony status. The scripted caller uses the bundled audio sample. AI Assistant can accept the owner’s voice through a compatible browser’s speech service in demo mode, or use backend transcription through optional Groq configuration in live mode. Wispr Flow works through standard owner text inputs when installed.
- An opt-in Twilio pilot rings the owner first on inbound calls to a Twilio number. An unanswered call goes through consent, AI message taking, and the existing dashboard. The pilot requires an account that permits dialing numbers and recording. SMS delivery and operating-system push alerts are outside the hackathon build.
- Let the owner switch AI answering and history retention on or off directly for each contact. With the unknown-caller handoff switch on, an unblocked unknown number rings for eight seconds in the simulator before AI takes it. With the switch off, it rings the owner. Automatic retention deletes recordings and linked call data after 20 days unless **Keep call history** is enabled for that contact. Settings offers a downloadable bug report.

## Frontend approach

The supplied project contains the backend and demo assets. Build the frontend with React, TypeScript, and Vite unless an existing frontend checkout is supplied. Add a frontend service to the existing Docker Compose project. Serve the built app locally and proxy `/api` to FastAPI so the browser can use the same origin. Keep the backend service, health check, and persistent SQLite volume. Keys stay in backend environment variables. The owner credential and active call credential are separate, and the call credential can only be used with that call. Keep it available briefly for any documented finalization retry, then clear it.

| Area | Backend operations |
| --- | --- |
| Startup and settings | `GET /api/health`, `GET /api/profile`, `GET /api/settings`, `PUT /api/settings` |
| Call simulator | `POST /api/calls/start` with owner auth. `POST /api/calls/message` and `POST /api/calls/end` with caller auth. `POST /api/audio/transcribe` uses the current context and raw audio MIME type. |
| Call History | `GET /api/calls`, `GET /api/calls/{id}`, `PATCH /api/calls/{id}`, authenticated `GET /api/calls/{id}/audio`, and `DELETE /api/calls/{id}/audio?confirm=true`. |
| Messages and Notifications | `GET /api/inbox` provides call recaps and reminder notifications. Call review updates its recap. Reminder notifications have no separate review action in the current API. `GET /api/reminders` provides reminder details. |
| Tasks and AI Assistant | `GET /api/tasks`, `PATCH /api/tasks/{id}`, `POST /api/assistant/chat`. Keep the returned conversation ID for follow-ups and use returned call and task IDs for navigation. |
| Contacts and smart rules | `GET /api/contacts`, `PUT /api/contacts`, `GET /api/rules`, `POST /api/rules/parse`, `PUT /api/rules` with the previewed rules and `confirmed: true`. |

Follow the [backend contract](API_CONTRACT.md), [frontend context](FRONTEND_CONTEXT.md), and [bundled OpenAPI](openapi.json) for request bodies, authorization, and response states. The backend determines routing, extraction, reminder scheduling, and busy-mode expiry. Refresh affected views after writes and check for due reminders while the app is active.

## Build and verify

1. Connect the API client, Call History, simulator, Messages, tasks, and AI Assistant. Verify a fresh key-free customer call from the browser through recap creation, task completion, and assistant navigation.
2. Connect Settings and Notifications, then complete voice, playback, and deletion. Verify family and customer routes after confirmation, automatic reminder delivery, consent, and recording deletion.
3. Build and launch the combined stack. Verify the documented app URL, navigation at phone and desktop widths, common failures, and persistence after recreating containers with the named volume.

## Acceptance criteria

- `docker compose up --build -d --wait` starts the complete app from the project directory with no API keys. The README gives a single judge-facing URL. The app opens on Call History and labels its mode and simulated telephony.
- A new browser completes name and phone entry, the demo code, and category selection before opening Call History. Invalid codes can be retried, and the browser retains the completed profile across reloads.
- A judge can confirm “I'm busy until tomorrow 6 PM. Handle customer calls, but let family calls through.” A family call shows that it routes to the owner. A customer call opens an AI session. Canceling a preview keeps the existing rules.
- An unknown caller can be answered by the owner during the eight-second window or automatically taken by AI when it expires. Expired calls and associated data are removed, and opted-out contacts retain their history.
- After consent, the scripted customer message “My name is Rahul Sharma. I need 100 units of steel sheets by tomorrow evening. Please ask the owner to send me a quotation.” yields a saved recap, normal urgency, 100 units, a delivery review due tomorrow at 6:00 PM IST, and a separate quotation task with no due time. Messages links to the new call, and its evidence can be found in the transcript.
- Asking AI Assistant “What tasks are pending?” returns the actual saved tasks and supports a contextual follow-up. A reminder created through AI Assistant appears in Notifications when due without the demo trigger.
- AI Assistant opens in **Voice** with real call counts and three ready-to-use questions. Selecting a question sends it immediately and reads the reply aloud where speech synthesis is available. After a microphone turn, listening can resume after playback. **Text** shares the conversation and displays silent replies, with typed entry available if microphone access fails.
- The bundled sample can be uploaded in key-free mode. Live microphone capture uses the actual MediaRecorder MIME type. Audio recorded before consent is never saved. The owner can play eligible saved audio and delete it while retaining the transcript and tasks. Consent withdrawal is handled without showing a saved recap.
- Backend, microphone, and provider failures remain understandable. Empty lists, pending analysis, absent urgency, and missing deadlines display accurately. A saved call and its tasks survive container recreation with the data volume retained.

## Real-phone pilot

Revisit pilot setup after the local app build. No phone number or provider account is needed for the current milestone.

Deploy the owner interface as a responsive web app on HTTPS. The owner can open it on Android or iPhone. The telephony provider sends real calls to the hosted backend, so the receptionist can answer when the owner interface is closed. Keep the simulator available for local development and demos. Run the production call connection on the server, with separate code for receiving and sending live speech. Reuse the backend’s routing and post-call logic as appropriate, including its evidence-backed recap, tasks, and reminder flow.

1. **Start on a dedicated pilot number.** For an India pilot, evaluate Exotel and confirm inbound number eligibility, account setup, streaming access, and cost. Use the provider’s inbound webhook and bidirectional audio stream. The assistant introduces itself, follows the configured route, answers from owner-approved facts, and takes a message or transfers when appropriate. [Exotel inbound calling](https://developer.exotel.com/docs/exoml/programmable-voice) · [Exotel bidirectional audio](https://developer.exotel.com/docs/agentstream/websocket-protocol)
2. **Add current-number forwarding if wanted.** Check the owner’s carrier and the provider’s destination number. Test busy and no-answer forwarding, preservation of caller ID for contact rules, how to disable forwarding, and how the handoff reaches the owner without a forwarding loop. Set a fallback to voicemail or a separate owner number if the AI is unavailable. [Example carrier options from Jio](https://www.jio.com/help/faq/mobile/services/hd-voice/what-are-different-types-of-call-forwarding/)
3. **Prepare the pilot for real caller data.** Use owner sign-in and replace the demo credential. Authenticate provider traffic, keep secrets in the deployment environment, and verify caller disclosure, recording consent and withdrawal, access and deletion, and applicable recording and retention requirements before accepting real customer calls. Confirm the agreed actions the assistant may take on the owner’s behalf. The initial scope covers approved answers, messages, call routing, tasks, and reminders.
4. **Verify from a real phone.** Dial the pilot number with the owner app closed. Confirm live two-way speech, a human fallback, and a saved recap after consent. Sign in on the owner’s phone, open the recap, and ask AI Assistant about the resulting tasks. Test consent refusal and withdrawal, provider failure, and any approved forwarding setup.

The pilot requires a hosted HTTPS endpoint, a voice provider account and number, and a configured server-side live speech stack. Confirm the first number strategy and phone platform before provisioning. Ask the owner to configure the required credentials locally or in the hosting secret store once the providers are chosen. The local build requires no keys.
