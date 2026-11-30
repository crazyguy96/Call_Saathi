# CallSaathi AI UI and UX

## Public landing page

Use the workspace’s navy, ice-white, slate, and clear blue palette. A 3D phone shows an example incoming call, AI handoff, and saved callback. The page explains the voice sample, call records, routing options, Jarvis, consent, use cases, and what runs in simulation. The Heart audio plays on request and the Busy mode sample switch only changes the greeting on the landing page. **Try a simulated call** opens the simulator after workspace entry. The phone’s ambient motion respects reduced-motion settings.

## Navigation

Open new browsers on the public landing page. Sample workspace entry asks for a name, role, and phone number for the current visit. It displays the fixed code `123456` on-screen and requires it before opening the workspace. The number is not sent to an SMS provider. Reloading a workspace view asks for entry again. The quick tour is available from the workspace menu. Private live workspaces use their owner access key. Keep the five tabs in the same order on mobile and desktop, with a bottom bar on mobile and a sidebar on desktop.

| Tab | What the owner can do |
| --- | --- |
| **Call History** | Browse a phone-style log grouped by Today, Yesterday, and earlier dates. Each compact row shows the caller, time, incoming route, and high urgency or recording when available. Tap a row for the full recap, transcript, tasks, and audio. Place **Simulate a call** above the log and **View tasks** below it. |
| **Messages** | Read AI-generated call recaps with their timestamp, urgency, and review state. Open a recap to see the full call and its tasks. Reviewing a call updates its recap. |
| **Notifications** | Lead with **High alerts** for urgent caller reports and pending high-priority tasks due today, using the owner’s timezone. An urgent report stays visible even if the call has no task. The **Tasks** panel lists all tasks with All, Pending, and Completed filters, completion controls, and links to source calls. Due and scheduled reminders are below. |
| **Settings** | Show on/off switches for unknown-caller AI handoff and **Busy mode**. The Busy mode shortcut enables the saved busy route for one hour. Put **AI answers** and **Keep call history** switches directly on each contact row and save immediately. Contact editing also offers **Follow routing rules**. Show the retention period and **Report a bug** under Support. |
| **AI Assistant** | Open in **Voice** with a large microphone and ready-to-use questions. Switch to **Text** to type, read the same conversation, and follow its related calls or tasks. |

## Visual direction

| Color | Use |
| --- | --- |
| Near black `#080B10` | Page background |
| Blue-black `#101620` | Cards and panels |
| Clear blue `#80B6FF` | Primary actions and voice waveform |
| Deep blue `#192D49` | Selected navigation and the owner's replies |
| Ice white `#EEF4FF` | Primary text |

Use the recolored CallSaathi ribbon mark in setup and on desktop and mobile. Write out urgency, recording, and connection states. Keep primary actions and the selected tab easy to find at phone widths. Use visible keyboard focus on controls and links.

## Simulated call

- Label the screen **Simulated call** and display the operating mode. Offer demo contacts and a phone number field. Show the returned route. Calls routed to the owner or blocked end there. Calls handled by the AI or set to take a message open the caller conversation.
- Unknown, unblocked callers ring the owner first. When AI handoff is on, show a countdown with **Answer as owner**, then hand the call to AI after eight seconds. With handoff off, the call stays with the owner. A contact set to **I’ll take the call** stays with the owner.
- Show the greeting, consent state, dialogue, text input, and **End call**. Offer the bundled sample in key-free mode. In live mode, show microphone permissions, recording, and processing. Keep text available in both modes.
- When the backend closes a call, stop accepting turns and finalize it. Show processing while analysis is pending, a recap link when ready, and clear feedback for failure, skipped analysis, or discarded calls.
- Show a **Raw audio** indicator in the log when a recording is available. Place **Raw recording** near the top of the call detail. Load the saved audio on demand, confirm deletion, and keep the transcript and tasks visible after deletion succeeds.

## Loading, empty, and error states

- Show loading feedback near the requested content and disable a submit action while its request is running.
- Use specific empty states such as “No calls yet”, “No messages yet”, and “No due reminders”. In AI Assistant, suggest “What tasks are pending?” before the first message.
- Show a connection error with a retry for reads when the service is unavailable. Keep typed input available after microphone or transcription errors.
- Leave missing urgency or due times blank. Show original deadline text when available. Explain when a call or recording is unavailable.

## AI Assistant dashboard

Keep the greeting above three counts from saved call data, covering total calls, AI-handled calls including message-taking, and high-urgency calls. The notification bell opens the existing Notifications tab. Center a blue waveform above the labeled microphone control. Show quiet bars while idle, movement when browser speech recognition detects speech, and microphone-level movement during live recording. Animate reply playback while the browser is speaking. Keep the waveform still when reduced motion is enabled.

**Voice** is the default. Ready-to-use questions ask about missed calls, pending tasks, and callbacks. Selecting a question sends it immediately and speaks the reply. Tap **Start speaking** to ask your own question. Let the owner choose and preview a browser-provided voice. When the chosen voice speaks a different language from the reply, use a matching voice if the browser has one. After a spoken microphone turn, resume listening for the next question once playback finishes. The owner can finish capture, pause listening, stop the current reply, or replay a reply. Display status, errors, and the latest reply in Voice. Show Confirm change and Cancel beside the latest action preview in Voice and Text. Pause automatic listening after a preview so the owner can choose how to confirm. Keep the full transcript and composer inside **Text**, where replies stay silent. Enter sends and Shift+Enter adds a line. Switching to Text cancels active capture and speech and preserves the conversation.

## Live workspace setup

Display **Live AI** on the workspace and prompt for the private owner token. In **Settings → Business profile**, let the owner save an owner name, business name, and approved topic-and-answer pairs. In **Smart routing**, microphone dictation fills the editable rule field. Preview and confirmation are separate actions. Live call simulation uses the saved contacts and the normal number input.

## Judge walkthrough

1. Dictate a busy-mode rule in Settings, review it, and confirm.
2. Open the simulator from Call History. Show Meera’s family call routing to the owner, then start Rahul’s customer call.
3. Grant consent, enter Rahul’s steel-sheet request, and end the call.
4. Open the recap in Messages and follow it to Call History to inspect the evidence and the two tasks.
5. Ask AI Assistant what is pending and create a reminder.
6. Open the reminder in Notifications when it becomes due.

## Phone pilot experience

In first-run setup, include an optional Jio guide for iPhone owners. Explain where Jio sends a forwarded call, when MyJio can enable no-answer forwarding, and how to disable it. The guide identifies a connected Indian destination number as a prerequisite. The local workspace proceeds with simulated calls.

Keep the same owner navigation on the phone. The receptionist answers through the connected phone number and identifies itself to the caller as the owner’s AI assistant. After the call, the owner opens Messages or Call History for the recap and can follow up from AI Assistant. Keep test calls visibly marked as simulated if both entry points are available. In Settings, surface the connected-number status and routing controls when the telephony pilot supports them. See [PRD.md](PRD.md) for deployment dependencies and pilot checks.
