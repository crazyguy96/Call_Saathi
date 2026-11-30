# CallSaathi

This is the runnable CallSaathi project. The live caller pipeline is based on the **first multilingual backend** from the original `CallSaathi-Batch6-Multilingual.zip`. It is integrated with the React frontend, timed call handoff, and owner assistant. The browser simulator is available in both modes. An optional Twilio bridge accepts calls to a voice-enabled Twilio number.

## Run the GitHub submission

From a fresh clone, with Docker and Docker Compose running:

```sh
docker compose up --build -d --wait
```

Open [CallSaathi on port 3000](http://localhost:3000). The landing page and sample workspace work without a `.env` file or API keys. Choose **Try a simulated call** and use the displayed demo code to enter the workspace. Live Groq and real phone calls require separate configuration.

For the real-phone setup on Windows, jump to [Twilio trial bridge (experimental)](#twilio-trial-bridge-experimental).

## Run locally

Use Python 3.14, Node.js 24, npm, and curl. From this directory:

```sh
./run.sh live
```

Open [CallSaathi Live AI](http://127.0.0.1:3000/#assistant). The launcher builds the frontend, starts the API, and waits for the frontend proxy to reach it. If prompted, enter the private `CALLSAATHI_OWNER_TOKEN` on the **Sign in** page. Press Ctrl+C in the launcher terminal to stop both services.

The existing private `.env` and SQLite history stay local. For a fresh setup, copy [.env.example](.env.example) to `.env` and set `CALLSAATHI_MODE=live`, `GROQ_API_KEY`, and a private `CALLSAATHI_OWNER_TOKEN` of at least 32 characters. Use `CALLSAATHI_PORT=8000` and `CALLSAATHI_FRONTEND_PORT=3000` to match the live URLs above. Use `CALLSAATHI_DB_PATH=data/live.sqlite3` to keep the live workspace database separate. Keep `.env` out of Git and shared copies.

For the key-free version, run `./run.sh demo` and open [port 3001](http://127.0.0.1:3001). It uses `data/demo.sqlite3` for its own sample history. The launcher installs dependencies when needed. Both modes accept port overrides, and live mode reads its configured ports from `.env`.

The native website uses one voice in the assistant and call simulator. English uses Kokoro **Heart**. Other languages use a local OmniVoice model conditioned on the included synthetic Heart sample. If audio playback fails, the assistant offers to replay the spoken reply. The Docker setup uses eSpeak NG for spoken replies and runs without model downloads.

The call simulator and assistant are voice-only. The microphone opens after each spoken reply and sends the next turn when the speaker pauses. After consent, the receptionist asks who is calling and what they want passed along. After consent, the simulator saves both sides of the conversation. Open the call in Call History to play or delete the recording. Ending the call during a turn preserves the audio captured so far. Declining or withdrawing consent discards the call.

On a demo server, enter a name, role, and phone number, then enter the on-screen code `123456` to open the workspace. The fixed code is only for the sample workspace and is displayed on-screen without SMS. The form starts fresh on each visit, and the quick tour is available from the workspace menu. Private live servers use the owner access key. In Settings, choose a default route and a **While busy** route, then toggle Busy mode to apply it to the next eligible simulated call. Contact and group rules take precedence.

On a fresh Apple Silicon installation, prepare multilingual audio once before starting the website. The setup downloads the public model weights and the voice runtime later uses them offline.

```sh
python3.11 -m venv data/voice/venv
data/voice/venv/bin/python -m pip install mlx-audio==0.6.8 'huggingface_hub[hf_xet]==2.5.0'
HF_HOME="$PWD/data/voice/huggingface" data/voice/venv/bin/hf download commandeaw/OmniVoice-MLX-4bit
```

## Local preview with live AI

Run `./run.sh live-preview` to use the existing backend Groq key with the local name, role, phone, and code entry. This mode binds to loopback, keeps the key on the server, uses the preview database, and simulates phone calls. The normal live mode uses the private owner access key and its own database.

## Run with Docker

With Docker and Docker Compose installed, run from the project root:

```sh
docker compose up --build -d --wait
```

Compose uses the root backend [Dockerfile](Dockerfile) and the [frontend Dockerfile](frontend/Dockerfile). It serves the app through Nginx and proxies `/api` to FastAPI. The default website is on port 3000. A live `.env` selects live mode and the configured ports. Stop any native launchers occupying those ports first. Docker stores its database in the `callsaathi_data` volume. The native launcher uses the existing files in `data/`.

## Netlify live deployment

Netlify builds the browser app using [netlify.toml](netlify.toml). Run the supplied backend Docker image on a host with HTTPS and a persistent volume at `/data`. Run one backend replica so all turns in an active call reach the same process. Set these variables on the backend host:

| Variable | Value |
| --- | --- |
| `CALLSAATHI_MODE` | `live` |
| `GROQ_API_KEY` | Existing private Groq key |
| `CALLSAATHI_OWNER_TOKEN` | Private sign-in token of at least 32 characters |
| `CALLSAATHI_SEED_DEMO` | `0` |
| `CALLSAATHI_CORS_ORIGINS` | Exact Netlify site origin, for example `https://your-site.netlify.app` |

Set `VITE_API_BASE_URL` in Netlify to the backend HTTPS origin and redeploy. The landing page can publish before the backend is connected. The workspace and call simulator become available once the backend is configured. Requests go directly to the backend so longer AI turns and audio transfers can complete. The backend image uses eSpeak NG for hosted audio. The site uses the owner token for sign-in.

## Project layout

| Path | Contents |
| --- | --- |
| [frontend/](frontend/) | React and TypeScript UI, dependency lockfile, Vite config, and Nginx/Docker setup |
| [api.py](api.py) and Python modules | FastAPI, original multilingual caller processing, storage, and owner assistant |
| [docker-compose.yml](docker-compose.yml) and [Dockerfile](Dockerfile) | Container startup and backend image |
| [demo_assets/](demo_assets/) | Sample audio for the key-free simulator and provider check |
| [tests/](tests/) | API, provider, recap, and original multilingual regression tests |
| [docs/](docs/) | [Frontend context](docs/FRONTEND_CONTEXT.md), [backend context](docs/BACKEND_CONTEXT.md), [API contract](docs/API_CONTRACT.md), and product specs |

To verify the application after installing dependencies, run:

```sh
.venv/bin/python -B -m unittest discover -s tests -q
npm --prefix frontend run build
```

Local build output and installed dependencies are generated directories. The live owner token and Groq key are local configuration, and the databases can contain call records.

## Twilio trial bridge (experimental)

A caller dials your **Twilio voice number**. Twilio rings the mobile in `OWNER_PHONE` for about 20 seconds. Answer to talk directly. If the owner is busy or the ring goes unanswered, the caller hears CallSaathi, gives permission by voice or keypad, and leaves a message. The owner can close the website during the call. The backend and its public HTTPS address must stay online. The existing Call History, Messages and Notifications screens read the same database used by the simulator.

**Check your account before buying a number or testing.** Twilio's current standard trial strips both `<Dial><Number>` and `<Record>`, the two features this phone flow needs. Verifying a phone or enabling India in geographic permissions alone does not unlock them. Use an account that enables both features for a real call. Current trial documentation also describes up to five verified recipients, 75 voice minutes, signup-country restrictions and 30-day expiry. Legacy trials may differ. Check your Console for your own entitlements and pricing. Testers dialing an international number and the owner leg can incur charges. [Trial voice features](https://www.twilio.com/docs/usage/trials/try-out-voice) · [Trial account rules](https://www.twilio.com/docs/usage/trials) · [India voice guidelines](https://www.twilio.com/en-us/guidelines/in/voice)

### Windows setup

1. Extract the ZIP. Open the inner **CallSaathi** folder in VS Code. Start Docker Desktop and open a PowerShell terminal there.
2. Put your private backend `.env` beside `docker-compose.yml`. For a new setup, run the following command. It preserves an existing file.

   ```powershell
   if (!(Test-Path .env)) { Copy-Item .env.example .env }
   notepad .env
   ```

3. In Twilio Console choose a voice-capable number for inbound calls. Confirm the owner destination is permitted, including **Voice Geographic Permissions → India** for a +91 mobile. Complete the account’s required number verification. Use a different phone as the caller for the two acceptance calls below.
4. Install ngrok and authenticate it using your ngrok account's setup instructions. In a second terminal, start a tunnel to the **backend** port. Leave it running. If you use `CALLSAATHI_PORT=8001`, substitute 8001 below.

   ```powershell
   ngrok http 8000 --inspect=false
   ```

5. Copy the HTTPS origin ngrok shows into `PUBLIC_BASE_URL` in `.env`. The owner mobile belongs in `OWNER_PHONE`, even if you entered a phone number during website onboarding. Set the following values locally.

   | Setting | Value for a real call |
   |---|---|
   | `CALLSAATHI_TELEPHONY` | `twilio`. The default is `simulated`. |
   | `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN` | SID and **Auth Token** of the account or subaccount that owns the inbound number |
   | `PUBLIC_BASE_URL` | Exact external HTTPS origin, such as `https://example.ngrok.app` |
   | `OWNER_PHONE` | Actual mobile in international E.164 format, including `+91` for India |
   | `RING_SECONDS` | `20`. Carrier timing may add a few seconds. |
   | `TWILIO_VALIDATE_SIGNATURE` | `true`. The unsigned test option requires a loopback origin and a local peer. |
   | `TWILIO_MAX_TURNS` | `6` by default, including consent and silence retries |
   | `TWILIO_VOICE`, `TWILIO_VOICE_HI` | Twilio `<Say>` voices for Indian English and Hindi. The default is `Polly.Aditi` for both. With a bilingual voice such as `Polly.Kajal-Neural`, set `TWILIO_VOICE` alone. An explicit empty value uses the locale's voice configured in Twilio Console. |
   | `CALLSAATHI_MODE`, `GROQ_API_KEY` | `live` and your private Groq key for actual speech and conversation |
   | `CALLSAATHI_OWNER_TOKEN` | A private random token of at least 32 characters. Enter the same token on the **Sign in** page in the web app. |
   | `CALLSAATHI_SEED_DEMO` | `0` for a new empty workspace. Existing database contents are preserved. |

   To generate an owner token locally, run `py -c "import secrets; print(secrets.token_urlsafe(32))"`. Keep all keys server-side.

6. Start both services and check backend health. Use the configured ports if yours differ.

   ```powershell
   docker compose up --build -d --wait
   Invoke-RestMethod http://localhost:8000/api/health
   Start-Process http://localhost:3000
   ```

   Health should report `mode=live` and `telephony=twilio`. The simulator retains its existing label in the website. Complete onboarding and set your business name and approved answers in Settings.

7. In Twilio Console, open **Phone Numbers → Manage → Active numbers → your number → Voice configuration**. Set **A call comes in** to **Webhook, HTTP POST**, with `https://YOUR-HOST/voice/incoming`. Set **Call status changes** to **HTTP POST** with `https://YOUR-HOST/voice/status`. Save. If the public origin changes, update both URLs and `.env`, then run `docker compose up -d --wait` again.
8. From another phone, call the **Twilio** number twice. First, answer the owner mobile. Both people should connect directly and no AI recap should appear. Next, let the mobile ring out. Press **1** after hearing the consent question. Say your name and a request, pause for the reply, then hang up. Open **Call History** for the transcript and recap. Check **Notifications → Tasks** for any extracted follow-up. Carrier voicemail answering first also counts as an answered owner leg. Choose a shorter ring time if needed.

To stop the local services, run `docker compose down` and close ngrok. The database remains in the Compose volume. Use a continuously running host and stable HTTPS domain to receive calls while the laptop is asleep. The phone flow requires no caller app installation. The owner's web dashboard runs locally in this setup. Forwarding calls placed directly to an existing SIM requires a separate carrier-supported setup.

### How callbacks and consent work

| Twilio POST route | Role |
|---|---|
| `/voice/incoming` | Rings the configured owner with the inbound Twilio number as caller ID. |
| `/voice/after-dial` | Ends an answered call or creates one AI session after an unsuccessful owner leg. |
| `/voice/turn` | Collects consent, processes recorded turns, receives recording-ready callbacks, and returns spoken replies. |
| `/voice/status` | Finalizes a terminal call and allows a short grace period for the last recording. |

Before permission, a speech/keypad Gather asks for consent. Twilio processes spoken consent. Choosing **1** or **2** lets callers use the keypad. A Record starts only after the receptionist grants permission. Refusal and withdrawal use the original discard behavior. Consented clips go through the same WAV decoder, Whisper, caller turns, evidence checks and recap pipeline as the simulator. No audio is saved to CallSaathi. Each downloaded clip is submitted for deletion at Twilio. Check backend warnings for a recording SID if deletion fails. Provider metadata and retention policies still apply.

The bridge validates signed callback URLs and form fields, uses a fixed authenticated Twilio recording endpoint, and hides all four phone routes from the public OpenAPI schema. A duplicate webhook reuses the same turn or finalization. Twilio gets a short pause and poll instruction during slow AI requests. A terminal callback can wait up to 30 seconds for a late last clip. Recap generation can continue after hang-up. An excessively late clip, a failed provider request, or a server restart can leave a message incomplete. Check the saved transcript and analysis status in those cases. [Webhook signatures](https://www.twilio.com/docs/usage/webhooks/webhooks-security) · [Recording callbacks](https://www.twilio.com/docs/voice/twiml/record) · [Voice webhook time limits](https://www.twilio.com/docs/usage/webhooks/webhooks-connection-overrides)

Sessions run in memory in one worker. The phone path skips number-based contact routing and the simulator's eight-second timer. Phone display labels use the last four digits. The assistant asks for the caller’s name and reason. Replies use Hindi or Indian English speech synthesis. Hinglish pronunciation and regional-language speech quality need real phone testing. Notifications appear in the app.

### Free offline phone replay

From the project root on Windows with Python 3.14, run the following once. An existing compatible virtual environment can be reused.

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe tests\replay_phone.py
.\.venv\Scripts\python.exe -m unittest discover -s tests -q
```

The replay runs the application locally in a temporary database, simulates the four webhook routes, and serves the actual bundled Hinglish WAV from a mock Twilio media endpoint. It prints the returned call from the owner API. A successful run reports one ready recap, one delivery task, and `has_audio: false`. The replay requires no tunnel, account, API key, or paid call.

### What was verified in this release

The uploaded integrated app passed 95 existing tests before editing. The finished suite passed **111 tests** on Python 3.14.10, including 16 phone bridge regressions. The original React source built with Node 24. A separate local socket check ran Uvicorn and the built frontend, fetched health through its API proxy, then exercised a signed incoming call, unanswered handoff, refusal and hang-up. The offline WAV replay returned a ready recap, one task, and no saved audio. Docker build inputs and Compose settings were checked. A Docker engine, private account credentials and a live telephone call were unavailable for verification.

Implementation files are `twilio_bridge.py`, `api.py`, `requirements.txt`, `Dockerfile`, `.dockerignore`, `docker-compose.yml`, `.env.example`, `tests/test_twilio_bridge.py`, `tests/replay_phone.py`, this README and `docs/PRD.md`. The uploaded frontend and the 28 existing API operations are included. Simulator health keeps its original schema. With the bridge enabled, the health label becomes `twilio`.
