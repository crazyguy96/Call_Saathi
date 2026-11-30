"""FastAPI entry point for the CallSaathi simulated-call backend."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import secrets
import sqlite3
import subprocess
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from time import monotonic, perf_counter
from typing import Annotated, Generic, Literal, TypeVar

from fastapi import Depends, FastAPI, HTTPException, Path as PathParam, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import (AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, StringConstraints,
                      field_validator)
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect
from starlette.exceptions import HTTPException as StarletteHTTPException

from assistant import (Assistant, AssistantUnavailable, CallRules, Group, MissingConversation,
                       Route, RuleInstructionError, parse_timestamp, preview_call_rules)
from audio import (MAX_AUDIO_BYTES, MAX_CALL_PCM, MAX_PENDING_AUDIO, MEDIA_FORMATS,
                   AudioError, GroqWhisper, PendingRecording, audio_type, decode_audio, oversized,
                   wav_bytes)
from demo import DemoWhisper, scripted_recap, seed_demo_history
from llm_client import LLMChain, build_chain_from_env
from post_call import AnalysisError, CallAnalysis, ExtractedTask, FIRST_CALL_TURN, Priority, analyze_call
from multilingual import language_tag
from receptionist import Receptionist, TURN_PROMPT
from storage import RETENTION_DAYS, ReminderReferenceError, RuleReferenceError, Store, new_id, time_string

logger = logging.getLogger(__name__)
DEMO_TOKEN = 'callsaathi-local-demo'
ACTIVE_SECONDS = 30 * 60
RECEIPT_SECONDS = 2 * 60
MAX_SESSIONS = 512
MAX_TURNS = 50
UNKNOWN_RING_SECONDS = 8

Mode = Literal['live', 'scripted_demo']
AnalysisStatus = Literal['ready', 'pending', 'failed', 'skipped']
TaskStatus = Literal['pending', 'completed']
Text = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=160)]
MessageText = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=1600)]
Number = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=40)]
Language = Annotated[str, StringConstraints(strict=True, pattern=r'^(?:mixed|[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*)$', max_length=40)]

Item = TypeVar('Item')
bearer = HTTPBearer(auto_error=False)
Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]
PathId = Annotated[str, PathParam(alias='id')]


class Items(BaseModel, Generic[Item]):
    items: list[Item]


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid')


class SpeechInput(Input):
    text: Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=2000)]
    language: Annotated[str, StringConstraints(strict=True, pattern=r'^[a-z]{2,8}$')]


class ProfileInput(Input):
    display_name: Text
    business_name: Text
    approved_business_facts: Annotated[dict[Text, MessageText], Field(max_length=30)]


class Profile(ProfileInput):
    owner_id: str
    timezone: Literal['Asia/Kolkata'] = 'Asia/Kolkata'


class Health(BaseModel):
    status: Literal['ok'] = 'ok'
    mode: Mode
    telephony: Literal['simulated'] = 'simulated'


class LocalVisitHealth(Health):
    local_visit: Literal[True] = True


class PhoneHealth(Health):
    telephony: Literal['twilio'] = 'twilio'


class CallStartInput(Input):
    caller_number: Number
    simulate_ringing: StrictBool = False


class CallStart(BaseModel):
    call_id: str
    route: Route
    call_token: str | None
    greeting: str | None
    language: str | None
    mode: Mode
    telephony: Literal['simulated'] = 'simulated'
    ringing_seconds: int | None = None


class CallEndInput(Input):
    call_id: Text


class ResolveRingingInput(CallEndInput):
    answered: StrictBool


class CallMessageInput(CallEndInput):
    text: MessageText


class CallTurn(BaseModel):
    call_id: str
    text: str
    language: str | None
    consent: bool
    closed: bool
    latency_ms: int
    mode: Mode


class CallEnd(BaseModel):
    call_id: str
    status: Literal['completed', 'discarded']
    analysis_status: AnalysisStatus


class Transcription(BaseModel):
    text: str
    language: str | None
    saved: bool
    mode: Mode


class TranscriptTurn(BaseModel):
    turn_index: int
    role: Literal['user', 'assistant']
    content: str


class Task(ExtractedTask):
    task_id: str
    call_id: str
    due_at: Annotated[AwareDatetime, Field(strict=False)] | None
    status: TaskStatus


class CallRow(BaseModel):
    call_id: str
    caller_display: str | None
    route: Route
    occurred_at: AwareDatetime
    summary: str | None
    urgency: Priority | None
    reviewed: bool
    has_audio: bool


class CallDetail(CallRow):
    transcript: list[TranscriptTurn]
    analysis: CallAnalysis | None
    analysis_status: AnalysisStatus
    tasks: list[Task]


class ReviewInput(Input):
    reviewed: StrictBool


class Notification(BaseModel):
    notification_id: str
    kind: Literal['call_recap', 'reminder']
    title: str
    body: str
    call_id: str | None
    reminder_id: str | None
    created_at: AwareDatetime
    reviewed: bool
    urgency: Priority | None


class AssistantInput(Input):
    text: MessageText
    conversation_id: Text | None = None
    confirmation_id: Text | None = None


class AssistantTurn(BaseModel):
    conversation_id: str
    text: str
    language: str | None
    related_call_ids: list[str]
    related_task_ids: list[str]
    pending_confirmation_id: str | None = None
    latency_ms: int
    mode: Mode


class RuleInstruction(Input):
    text: MessageText


class RuleUpdate(Input):
    rules: CallRules
    confirmed: StrictBool


class RuleProposal(BaseModel):
    rules: CallRules
    requires_confirmation: Literal[True] = True
    explanation: str
    mode: Mode


class ReminderInput(Input):
    title: Text
    due_at: AwareDatetime
    call_id: Text | None = None
    task_id: Text | None = None

    @field_validator('due_at', mode='before')
    @classmethod
    def require_timestamp(cls, value):
        return parse_timestamp(value)


class Reminder(BaseModel):
    reminder_id: str
    title: str
    due_at: AwareDatetime
    call_id: str | None
    task_id: str | None
    status: Literal['scheduled', 'triggered']


class ReminderTrigger(BaseModel):
    reminder: Reminder
    notification: Notification


class TaskPatch(Input):
    status: TaskStatus | None = None
    due_at: AwareDatetime | None = None

    @field_validator('due_at', mode='before')
    @classmethod
    def require_date_time_string(cls, value):
        if value is not None and (
            not isinstance(value, str) or not re.fullmatch(
                r'\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[Zz]|[+-]\d{2}:\d{2})',
                value,
            )
        ):
            raise ValueError('Use RFC 3339 date and time with an offset.')
        return value


class ContactInput(Input):
    contact_id: Text | None = None
    name: Text
    number: Number
    group: Group
    call_handling: Literal['rules', 'ring_owner', 'ai_handle'] | None = None
    keep_history: StrictBool | None = None


class Contact(ContactInput):
    contact_id: str
    call_handling: Literal['rules', 'ring_owner', 'ai_handle'] = 'rules'
    keep_history: bool = False
    effective_route: Route


class SettingsInput(Input):
    preferred_language: Language | None = None
    unknown_ai_fallback: StrictBool | None = None


class Settings(SettingsInput):
    preferred_language: Language
    unknown_ai_fallback: bool = True
    mode: Mode
    timezone: Literal['Asia/Kolkata'] = 'Asia/Kolkata'
    retention_days: int = RETENTION_DAYS
    unknown_ring_seconds: int = UNKNOWN_RING_SECONDS


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorDetail


ERRORS = {status: {'model': ErrorResponse} for status in (400, 401, 403, 404, 409, 422)}



def fail(status: int, code: str, message: str) -> HTTPException:
    headers = {'WWW-Authenticate': 'Bearer'} if status == 401 else None
    return HTTPException(status, {'code': code, 'message': message}, headers=headers)


def missing() -> HTTPException:
    return fail(404, 'not_found', 'Resource not found.')


def token_matches(given: str, expected: str) -> bool:
    return secrets.compare_digest(given.encode(), expected.encode())


def read_token(credentials: HTTPAuthorizationCredentials | None) -> str:
    if credentials is None:
        raise fail(401, 'unauthorized', 'A valid token is required.')
    return credentials.credentials


def require_owner(request: Request, credentials: Credentials) -> None:
    token = read_token(credentials)
    if token_matches(token, request.app.state.owner_token):
        return
    if request.app.state.registry.is_caller(token):
        raise fail(403, 'forbidden', 'This token does not have permission.')
    raise fail(401, 'unauthorized', 'A valid token is required.')


Owner = Depends(require_owner)


def get_store(request: Request) -> Store:
    return request.app.state.store


Database = Annotated[Store, Depends(get_store)]


def mode(request: Request) -> Mode:
    return 'live' if request.app.state.provider.live else 'scripted_demo'


def normalized_number(raw: str) -> str:
    number = re.sub(r'[ ().-]', '', raw)
    if not re.fullmatch(r'\+?[0-9]{7,15}', number):
        raise fail(400, 'invalid_request', 'Use a phone number with 7 to 15 digits.')
    if not number.startswith('+') and len(number) == 10:
        return '+91' + number
    return '+' + number.lstrip('+')


class MessageOnlyProvider:
    """Keep the base consent flow and constrain ordinary caller turns to message-taking."""

    def __init__(self, provider):
        self.provider = provider
        self.live = provider.live

    def chat_json(self, messages):
        system = messages[0]
        if system['content'].startswith(TURN_PROMPT):
            instruction = (
                ' Message-taking mode: only collect a short message, caller name and callback '
                'details. Do not answer business questions, negotiate, or promise action. '
                'Acknowledge the message and close once you have enough information. '
                'Continue to honor withdrawal of consent and the caller’s request to end.'
            )
            messages = [dict(system, content=system['content'] + instruction), *messages[1:]]
        return self.provider.chat_json(messages)


@dataclass
class CallSession:
    token: str = field(repr=False)
    bot: Receptionist | None = field(repr=False)
    caller_display: str | None = field(repr=False)
    route: Route = 'ai_handle'
    contact_id: str | None = None
    occurred_at: str = field(default_factory=time_string)
    expires_at: float = field(default_factory=lambda: monotonic() + ACTIVE_SECONDS)
    lock: Lock = field(default_factory=Lock)
    turns: int = 0
    receipt: CallEnd | None = None
    recording: PendingRecording = field(default_factory=PendingRecording, repr=False)
    languages: tuple[str, ...] = ()


class Sessions:
    def __init__(self):
        self.lock = Lock()
        self.active: dict[str, CallSession] = {}
        self.ringing: dict[str, tuple[str, float]] = {}

    def _reap(self) -> None:
        now = monotonic()
        expired = [call_id for call_id, session in self.active.items()
                   if session.expires_at <= now and not session.lock.locked()]
        for call_id in expired:
            del self.active[call_id]
        for call_id in [key for key, (_, deadline) in self.ringing.items() if deadline + 60 <= now]:
            del self.ringing[call_id]

    async def expire_idle_sessions(self) -> None:
        while True:
            await asyncio.sleep(60)
            with self.lock:
                self._reap()

    def ring(self, display: str) -> str:
        with self.lock:
            self._reap()
            self._check_capacity()
            call_id = new_id('call')
            self.ringing[call_id] = (display, monotonic() + UNKNOWN_RING_SECONDS)
            return call_id

    def resolve_ringing(self, call_id: str, answered: bool) -> tuple[str, bool]:
        with self.lock:
            self._reap()
            pending = self.ringing.get(call_id)
            if pending is None:
                raise missing()
            display, deadline = pending
            still_ringing = monotonic() < deadline
            if not answered and still_ringing:
                raise fail(409, 'conflict', 'The call is still ringing.')
            del self.ringing[call_id]
            return display, answered and still_ringing

    def _check_capacity(self) -> None:
        if len(self.active) + len(self.ringing) >= MAX_SESSIONS:
            raise fail(409, 'conflict', 'The simulator has reached its active session limit.')

    def start(self, bot: Receptionist, display: str, route: Route, contact_id: str | None = None,
              call_id: str | None = None) -> tuple[str, str]:
        with self.lock:
            self._reap()
            self._check_capacity()
            call_id = call_id or new_id('call')
            token = secrets.token_urlsafe(32)
            self.active[call_id] = CallSession(token, bot, display, route, contact_id)
            return call_id, token

    def add_recording(self, session: CallSession, media_type: str, original: bytes, pcm: bytes) -> None:
        # The caller holds the session lock through the consent check and this update.
        with self.lock:
            self._reap()
            pending = session.recording
            if pending.pcm_size + len(pcm) > MAX_CALL_PCM:
                raise fail(409, 'conflict', 'This call has reached its five-minute recording limit.')
            new_size = pending.pcm_size + len(pcm)
            if not pending.pcm:
                new_size += len(original)
            total = sum(active.recording.size for active in self.active.values())
            if total - pending.size + new_size > MAX_PENDING_AUDIO:
                raise fail(503, 'provider_unavailable', 'The simulator is busy. Try again shortly.')
            pending.add(media_type, original, pcm)

    def require(self, call_id: str, token: str) -> CallSession:
        with self.lock:
            self._reap()
            session = self.active.get(call_id)
            if session and session.expires_at > monotonic() and token_matches(token, session.token):
                return session
        raise fail(401, 'unauthorized', 'A valid token for this call is required.')

    def is_caller(self, token: str) -> bool:
        with self.lock:
            self._reap()
            return any(session.expires_at > monotonic() and token_matches(token, session.token)
                       for session in self.active.values())


def require_caller(request: Request, credentials: Credentials, call_id: str) -> CallSession:
    token = read_token(credentials)
    if token_matches(token, request.app.state.owner_token):
        raise fail(403, 'forbidden', 'Use the token issued for this call.')
    return request.app.state.registry.require(call_id, token)


def check_expiry(session: CallSession) -> None:
    if session.expires_at <= monotonic():
        raise fail(401, 'unauthorized', 'A valid token for this call is required.')


def check_audio_session(session: CallSession, save: bool) -> None:
    with session.lock:
        _check_audio_session(session, save)


def _check_audio_session(session: CallSession, save: bool) -> None:
    check_expiry(session)
    if session.bot is None or session.bot.closed:
        raise fail(409, 'conflict', 'This call is no longer accepting audio.')
    if save and not session.bot.consent:
        raise fail(409, 'conflict', 'Recording storage requires prior caller consent.')


async def receive_audio(request: Request) -> bytes:
    length = request.headers.get('content-length')
    if length is not None:
        try:
            size = int(length)
        except ValueError:
            raise fail(400, 'invalid_request', 'Use a valid Content-Length.') from None
        if size > MAX_AUDIO_BYTES:
            raise oversized()
    body = bytearray()
    try:
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_AUDIO_BYTES:
                raise oversized()
            body.extend(chunk)
    except ClientDisconnect:
        raise fail(400, 'invalid_request', 'The upload was interrupted.') from None
    return bytes(body)


def process_transcription(app: FastAPI, blob: bytes, media_type: str,
                          session: CallSession | None, save: bool) -> Transcription:
    pcm = decode_audio(blob, media_type)
    if session is not None:
        check_audio_session(session, save)
    result = app.state.transcriber.transcribe(wav_bytes([pcm]))
    if session is not None:
        with session.lock:
            _check_audio_session(session, save)
            if session.bot.consent and (tag := language_tag(result.language)):
                session.bot.languages.add(tag)
            if save:
                app.state.registry.add_recording(session, media_type, blob, pcm)
    return Transcription(text=result.text, language=result.language, saved=save,
                         mode=getattr(app.state.transcriber, 'mode', 'live'))


def analysis_snapshot(transcript: list[dict], languages: tuple[str, ...]) -> dict:
    """Restore post-consent index positions without recreating the consent exchange."""
    return dict(closed=True, consent=True, languages=languages,
                transcript=[None] * FIRST_CALL_TURN + transcript)


def process_analysis(request: Request, db: Store, call_id: str, transcript: list[dict],
                     occurred_at: str, languages: tuple[str, ...]) -> str:
    analysis = None
    status = 'failed'
    try:
        if mode(request) == 'live':
            analysis = analyze_call(analysis_snapshot(transcript, languages), request.app.state.provider,
                                    occurred_at=occurred_at)
        else:
            analysis = scripted_recap(transcript, occurred_at)
        status = 'ready' if analysis is not None else 'skipped'
    except AnalysisError:
        pass  # A duplicate /end with the original token can retry during the receipt window.
    return db.save_analysis(call_id, analysis, status) or 'skipped'


async def monitor_reminders(db: Store) -> None:
    while True:
        await asyncio.sleep(5)
        try:
            await asyncio.to_thread(db.promote_due_reminders)
        except sqlite3.OperationalError:
            logger.warning('Reminder check could not access SQLite and will retry.')


async def monitor_retention(db: Store) -> None:
    while True:
        await asyncio.sleep(60 * 60)
        try:
            await asyncio.to_thread(db.delete_expired_calls)
        except sqlite3.OperationalError:
            logger.warning('Call retention cleanup could not complete and will retry.')


def create_app(db_path: Path | str | None = None, *, provider=None,
               owner_token: str | None = None, transcriber=None, local_visit: bool = False) -> FastAPI:
    telephony = os.getenv('CALLSAATHI_TELEPHONY', 'simulated').strip().lower()
    if telephony not in {'simulated', 'twilio'}:
        raise ValueError('CALLSAATHI_TELEPHONY must be simulated or twilio.')
    if local_visit and (telephony != 'simulated' or db_path is None or owner_token != DEMO_TOKEN):
        raise ValueError('Local visits require simulated telephony, a dedicated database and the local visit token.')
    bridge = None

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        configured_mode = os.getenv('CALLSAATHI_MODE', 'auto').strip().lower()
        if configured_mode not in {'auto', 'demo', 'live'}:
            raise ValueError('CALLSAATHI_MODE must be auto, demo, or live.')
        token = (owner_token or os.getenv('CALLSAATHI_OWNER_TOKEN') or '').strip() or DEMO_TOKEN
        if bridge and bridge.cfg.validate and (token == DEMO_TOKEN or len(token) < 32):
            raise ValueError('Public Twilio mode requires a private CALLSAATHI_OWNER_TOKEN of at least 32 characters.')
        if configured_mode == 'live':
            if transcriber is None and not os.getenv('GROQ_API_KEY', '').strip():
                raise ValueError('Live mode requires GROQ_API_KEY for Whisper transcription.')
            if not local_visit and (token == DEMO_TOKEN or len(token) < 32):
                raise ValueError('Live mode requires a private CALLSAATHI_OWNER_TOKEN of at least 32 characters.')
        if provider is not None:
            app.state.provider = provider
        elif configured_mode == 'demo':
            app.state.provider = LLMChain([])
        else:
            app.state.provider = build_chain_from_env()
        if configured_mode == 'live' and not app.state.provider.live:
            raise ValueError('Live mode requires at least one configured conversation provider.')
        default_db = Path.home() / '.callsaathi' / 'callsaathi.sqlite3'
        app.state.store = Store(Path(db_path or os.getenv('CALLSAATHI_DB_PATH') or default_db))
        if configured_mode == 'live' and not local_visit and app.state.store.is_new:
            app.state.store.profile({'display_name': 'Owner', 'business_name': 'My business', 'approved_business_facts': {}})
        demo_mode = not app.state.provider.live
        if (provider is None and (demo_mode or local_visit) and app.state.store.is_new
                and os.getenv('CALLSAATHI_SEED_DEMO', '1').strip() != '0'):
            seed_demo_history(app.state.store)
        app.state.owner_token = token
        app.state.registry = Sessions()
        if transcriber is not None:
            app.state.transcriber = transcriber
        elif demo_mode:
            app.state.transcriber = DemoWhisper()
        else:
            app.state.transcriber = GroqWhisper.from_env()
        app.state.assistant = Assistant(app.state.store, app.state.provider, app.state.transcriber)
        app.state.audio_slots = asyncio.Semaphore(4)
        app.state.store.promote_due_reminders()
        await asyncio.to_thread(app.state.store.delete_expired_calls)
        async with asyncio.TaskGroup() as tasks:
            expiry = tasks.create_task(app.state.registry.expire_idle_sessions())
            reminders = tasks.create_task(monitor_reminders(app.state.store))
            retention = tasks.create_task(monitor_retention(app.state.store))
            phones = tasks.create_task(bridge.maintain()) if bridge else None
            try:
                yield
            finally:
                if phones:
                    phones.cancel()
                    await bridge.stop()
                expiry.cancel()
                reminders.cancel()
                retention.cancel()

    app = FastAPI(title='CallSaathi', version='1', lifespan=lifespan, responses=ERRORS)
    origins = os.getenv('CALLSAATHI_CORS_ORIGINS', 'http://localhost:5173,http://127.0.0.1:5173')
    app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in origins.split(',') if o.strip()],
                       allow_methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE'],
                       allow_headers=['Authorization', 'Content-Type'])

    if local_visit:
        @app.middleware('http')
        async def restrict_local_visit(request: Request, call_next):
            hosts = {'127.0.0.1', 'localhost', '::1'}
            origin = request.headers.get('origin')
            if (request.client is None or request.client.host not in hosts
                    or request.url.hostname not in hosts
                    or any(header in request.headers for header in ('forwarded', 'x-forwarded-for', 'x-forwarded-host'))
                    or (origin is not None and origin != f'{request.url.scheme}://{request.url.netloc}')):
                return JSONResponse({'error': {'code': 'forbidden',
                                               'message': 'This workspace is available only on this computer.'}},
                                    status_code=403)
            return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        return JSONResponse(status_code=422, content={
            'error': {'code': 'validation_error', 'message': 'One or more request fields are invalid.'}
        })

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        detail = exc.detail if isinstance(exc.detail, dict) else {
            'code': 'not_found' if exc.status_code == 404 else 'http_error',
            'message': str(exc.detail),
        }
        return JSONResponse({'error': detail}, status_code=exc.status_code, headers=exc.headers)

    health_model = LocalVisitHealth if local_visit else PhoneHealth if telephony == 'twilio' else Health

    @app.get('/api/health', response_model=health_model)
    def health(request: Request) -> Health:
        return health_model(mode=mode(request))

    if os.getenv('CALLSAATHI_HOSTED_SPEECH') == '1':
        @app.post('/api/hosted-speech', dependencies=[Owner], include_in_schema=False)
        def hosted_speech(body: SpeechInput):
            try:
                with TemporaryDirectory() as folder:
                    output = Path(folder) / 'speech.wav'
                    subprocess.run(
                        ['espeak-ng', '-v', body.language, '-b', '1', '-w', str(output), '--stdin'],
                        input=body.text.encode(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        timeout=10, check=True,
                    )
                    audio = output.read_bytes()
            except (OSError, subprocess.SubprocessError):
                raise fail(503, 'provider_unavailable', 'Could not generate audio for this reply.') from None
            return Response(audio, media_type='audio/wav', headers={'Cache-Control': 'no-store'})

    @app.get('/api/profile', response_model=Profile, dependencies=[Owner])
    def profile(db: Database):
        return db.profile()

    @app.put('/api/profile', response_model=Profile, dependencies=[Owner])
    def put_profile(body: ProfileInput, db: Database):
        return db.profile(body.model_dump())

    def start_ai_call(request: Request, db: Store, caller_display: str, route: Route,
                      contact_id: str | None = None, call_id: str | None = None, *,
                      simulated: bool = False) -> CallStart:
        info = db.profile()
        provider = request.app.state.provider
        business_name = info['business_name']
        if (local_visit or not provider.live) and business_name == 'Demo Wholesale':
            business_name = 'CallSaathi'
        facts = info['approved_business_facts']
        if route == 'take_message':
            bot = Receptionist(business_name, {}, MessageOnlyProvider(provider), message_only=True)
        else:
            bot = Receptionist(business_name, facts, provider)
        if simulated:
            introduction = f'Hello! I am the AI receptionist for {business_name}.'
            if route == 'take_message':
                introduction += ' The owner is unavailable. I can take a short message.'
            bot.greeting = (introduction + ' Your words are processed by AI. '
                            'May I record this conversation and save it for the owner?')
        elif route == 'take_message':
            bot.greeting += ' I can take a short message for the owner.'
        bot.history[0]['content'] = bot.greeting
        call_id, token = request.app.state.registry.start(bot, caller_display, route, contact_id, call_id)
        return CallStart(call_id=call_id, route=route, call_token=token,
                         greeting=bot.greeting, language='en-IN', mode=mode(request))

    @app.post('/api/calls/start', dependencies=[Owner])
    def start_call(body: CallStartInput, request: Request, db: Database) -> CallStart:
        number = normalized_number(body.caller_number)
        route, display, contact_id = db.route_call(number)
        if (body.simulate_ringing and contact_id is None and route == 'ring_owner'
                and db.preferences()['unknown_ai_fallback']):
            call_id = request.app.state.registry.ring(display)
            return CallStart(call_id=call_id, route=route, call_token=None, greeting=None,
                             language=None, mode=mode(request), ringing_seconds=UNKNOWN_RING_SECONDS)
        if route in ('ring_owner', 'block'):
            return CallStart(call_id=new_id('call'), route=route, call_token=None,
                             greeting=None, language=None, mode=mode(request))
        return start_ai_call(request, db, display, route, contact_id, simulated=body.simulate_ringing)

    @app.post('/api/calls/resolve-ringing', dependencies=[Owner])
    def resolve_ringing(body: ResolveRingingInput, request: Request, db: Database) -> CallStart:
        display, answered = request.app.state.registry.resolve_ringing(body.call_id, body.answered)
        if answered:
            return CallStart(call_id=body.call_id, route='ring_owner', call_token=None,
                             greeting=None, language=None, mode=mode(request))
        return start_ai_call(request, db, display, 'ai_handle', call_id=body.call_id, simulated=True)

    @app.post('/api/calls/message', responses={503: {'model': ErrorResponse}})
    def message(body: CallMessageInput, request: Request, credentials: Credentials) -> CallTurn:
        session = require_caller(request, credentials, body.call_id)
        with session.lock:
            check_expiry(session)
            if session.bot is None or session.bot.closed:
                raise fail(409, 'conflict', 'This call has ended. Finalize it with /api/calls/end.')
            if session.turns >= MAX_TURNS:
                raise fail(409, 'conflict', 'The call has reached its turn limit. Finalize it now.')
            start = perf_counter()
            reply = session.bot.handle(body.text)
            session.turns += 1
            if not reply.consent:
                session.recording = PendingRecording()
            if reply.error and not reply.closed:
                raise fail(503, 'provider_unavailable', 'Please retry shortly.')
            return CallTurn(call_id=body.call_id, text=reply.text, language=reply.language,
                            consent=reply.consent, closed=reply.closed,
                            latency_ms=round((perf_counter() - start) * 1000), mode=mode(request))

    @app.post('/api/calls/end')
    def end_call(body: CallEndInput, request: Request, credentials: Credentials, db: Database) -> CallEnd:
        call_id = body.call_id
        session = require_caller(request, credentials, call_id)
        with session.lock:
            check_expiry(session)
            receipt = session.receipt
            if receipt is not None:
                if receipt.analysis_status == 'failed' and (saved := db.call(call_id)):
                    new_status = process_analysis(request, db, call_id, saved['transcript'],
                                                  saved['occurred_at'], session.languages)
                    session.receipt = receipt.model_copy(update={'analysis_status': new_status})
                return session.receipt

            bot = session.bot
            bot.closed = True  # Manual hang-up does not send a synthetic caller turn.
            snapshot = bot.snapshot()
            session.languages = tuple(snapshot['languages'])
            status = 'skipped'
            if snapshot['consent']:
                transcript = [dict(turn, turn_index=index) for index, turn in
                              enumerate(snapshot['transcript'][FIRST_CALL_TURN:], FIRST_CALL_TURN)]
                status = 'pending' if transcript else 'skipped'
                db.save_call(call_id, session.caller_display, session.occurred_at, transcript, status,
                             route=session.route, audio=session.recording.playback(), contact_id=session.contact_id)
            session.recording = PendingRecording()
            session.bot = None
            session.caller_display = None
            session.expires_at = monotonic() + RECEIPT_SECONDS
            session.receipt = CallEnd(call_id=call_id, status='completed' if snapshot['consent']
                                      else 'discarded', analysis_status=status)
            if status == 'pending':
                # Persist first so owner reads can see pending while the provider runs.
                try:
                    final_status = process_analysis(request, db, call_id, transcript,
                                                    session.occurred_at, session.languages)
                except Exception:
                    session.receipt = session.receipt.model_copy(update={'analysis_status': 'failed'})
                    raise
                session.receipt = session.receipt.model_copy(update={'analysis_status': final_status})
            session.expires_at = monotonic() + RECEIPT_SECONDS
            return session.receipt

    @app.get('/api/calls', response_model=Items[CallRow], dependencies=[Owner])
    def calls(db: Database, q: Annotated[str, Query(max_length=160)] = ''):
        return {'items': db.calls(q)}

    @app.get('/api/calls/{id}', response_model=CallDetail, dependencies=[Owner])
    def call(call_id: PathId, db: Database):
        result = db.call(call_id)
        if result is None:
            raise missing()
        return result

    @app.patch('/api/calls/{id}', response_model=CallRow, dependencies=[Owner])
    def review_call(call_id: PathId, body: ReviewInput, db: Database):
        result = db.review_call(call_id, body.reviewed)
        if result is None:
            raise missing()
        return result

    @app.delete('/api/calls/{id}', status_code=204, dependencies=[Owner])
    def delete_call(call_id: PathId, db: Database, confirm: bool = False):
        if not confirm:
            raise fail(400, 'invalid_request', 'Set confirm=true to delete this call.')
        if not db.delete_call(call_id):
            raise missing()
        return Response(status_code=204)

    @app.get('/api/inbox', response_model=Items[Notification], dependencies=[Owner])
    def inbox(db: Database):
        return {'items': db.inbox()}

    @app.get('/api/tasks', response_model=Items[Task], dependencies=[Owner])
    def tasks(db: Database, status: TaskStatus | None = None):
        return {'items': db.tasks(status)}

    @app.patch('/api/tasks/{id}', response_model=Task, dependencies=[Owner])
    def patch_task(task_id: PathId, body: TaskPatch, db: Database):
        changes = body.model_dump(exclude_unset=True)
        if not changes or ('status' in changes and body.status is None):
            raise fail(400, 'invalid_request', 'Supply a valid status or a due_at value.')
        if body.due_at is not None:
            changes['due_at'] = time_string(body.due_at)
        result = db.patch_task(task_id, changes)
        if result is None:
            raise missing()
        return result

    @app.get('/api/contacts', response_model=Items[Contact], dependencies=[Owner])
    def contacts(db: Database):
        return {'items': db.contacts()}

    @app.put('/api/contacts', response_model=Contact, dependencies=[Owner])
    def put_contact(body: ContactInput, db: Database):
        number = normalized_number(body.number)
        try:
            contact = db.put_contact(number, body.name, body.group, body.contact_id, body.call_handling, body.keep_history)
        except sqlite3.IntegrityError:
            raise fail(409, 'conflict', 'This phone number already belongs to another contact.') from None
        if contact is None:
            raise missing()
        return contact

    @app.get('/api/settings', dependencies=[Owner])
    def settings(request: Request, db: Database) -> Settings:
        return Settings(**db.preferences(), mode=mode(request))

    @app.put('/api/settings', dependencies=[Owner])
    def put_settings(body: SettingsInput, request: Request, db: Database) -> Settings:
        if body.preferred_language is None and body.unknown_ai_fallback is None:
            raise fail(422, 'invalid_request', 'Provide at least one setting to update.')
        return Settings(**db.preferences(body.preferred_language, body.unknown_ai_fallback), mode=mode(request))

    @app.post('/api/assistant/chat', dependencies=[Owner], responses={503: {'model': ErrorResponse}})
    def assistant_chat(body: AssistantInput, request: Request) -> AssistantTurn:
        start = perf_counter()
        try:
            result = request.app.state.assistant.ask(body.text, body.conversation_id, body.confirmation_id)
        except MissingConversation:
            raise missing() from None
        except AssistantUnavailable as exc:
            raise fail(503, 'provider_unavailable', str(exc) or 'Please retry shortly.') from None
        return AssistantTurn(**result, latency_ms=round((perf_counter() - start) * 1000),
                             mode=mode(request))

    @app.get('/api/reminders', response_model=Items[Reminder], dependencies=[Owner])
    def reminders(db: Database):
        return {'items': db.reminders()}

    @app.post('/api/reminders', status_code=201, response_model=Reminder, dependencies=[Owner])
    def create_reminder(body: ReminderInput, db: Database):
        if body.due_at <= datetime.now(timezone.utc):
            raise fail(400, 'invalid_request', 'Choose a future reminder time.')
        try:
            return db.create_reminder(body.title, time_string(body.due_at), body.call_id, body.task_id)
        except ReminderReferenceError:
            raise fail(400, 'invalid_request', 'Choose an existing call and a matching task.') from None

    @app.post('/api/reminders/{id}/trigger', response_model=ReminderTrigger, dependencies=[Owner])
    def trigger_reminder(reminder_id: PathId, db: Database):
        result = db.trigger_reminder(reminder_id)
        if result is None:
            raise missing()
        return result

    binary_audio = {media_type: {'schema': {'type': 'string', 'format': 'binary'}}
                    for media_type in MEDIA_FORMATS}

    @app.post('/api/audio/transcribe', response_model=Transcription,
              responses={status: {'model': ErrorResponse} for status in (413, 415, 503)},
              openapi_extra={'requestBody': {'required': True, 'content': binary_audio}})
    async def transcribe(request: Request, credentials: Credentials,
                         call_id: Annotated[str | None, Query(max_length=160)] = None,
                         save_recording: bool = False):
        token = read_token(credentials)
        session = None
        if token_matches(token, request.app.state.owner_token):
            if call_id is not None or save_recording:
                raise fail(400, 'invalid_request', 'Owner dictation does not accept call recording fields.')
        else:
            if call_id is None:
                raise fail(401, 'unauthorized', 'A valid token for this call is required.')
            session = require_caller(request, credentials, call_id)
            await run_in_threadpool(check_audio_session, session, save_recording)
        try:
            media_type = audio_type(request.headers.get('content-type', ''))
            async with request.app.state.audio_slots:
                blob = await receive_audio(request)
                return await run_in_threadpool(process_transcription, request.app, blob, media_type,
                                               session, save_recording)
        except AudioError as exc:
            raise fail(exc.status, exc.code, str(exc)) from None

    @app.post('/api/calls/{id}/recording', status_code=204,
              openapi_extra={'requestBody': {'required': True, 'content': binary_audio}})
    async def record_call_turn(call_id: PathId, request: Request, credentials: Credentials):
        session = require_caller(request, credentials, call_id)

        def check_consent():
            check_expiry(session)
            if session.bot is None or not session.bot.consent:
                raise fail(409, 'conflict', 'Recording storage requires an active, consented call.')

        def authorize_clip():
            with session.lock:
                check_consent()

        def save_clip(blob, media_type):
            pcm = decode_audio(blob, media_type, require_speech=False)
            with session.lock:
                check_consent()
                # The closing reply can play after the final conversation turn.
                request.app.state.registry.add_recording(session, media_type, blob, pcm)

        try:
            await run_in_threadpool(authorize_clip)
            media_type = audio_type(request.headers.get('content-type', ''))
            async with request.app.state.audio_slots:
                blob = await receive_audio(request)
                await run_in_threadpool(save_clip, blob, media_type)
        except AudioError as exc:
            raise fail(exc.status, exc.code, str(exc)) from None
        return Response(status_code=204)

    @app.get('/api/calls/{id}/audio', response_class=Response, dependencies=[Owner],
             responses={200: {'content': binary_audio}})
    def call_audio(call_id: PathId, db: Database):
        saved = db.call_audio(call_id)
        if saved is None:
            raise missing()
        media_type, recording = saved
        return Response(recording, media_type=media_type, headers={
            'Cache-Control': 'no-store',
            'X-Content-Type-Options': 'nosniff',
        })

    @app.delete('/api/calls/{id}/audio', status_code=204, dependencies=[Owner])
    def delete_audio(call_id: PathId, db: Database, confirm: bool = False):
        if not confirm:
            raise fail(400, 'invalid_request', 'Set confirm=true to delete this recording.')
        if not db.delete_audio(call_id):
            raise missing()
        return Response(status_code=204)

    @app.post('/api/rules/parse', response_model=RuleProposal, dependencies=[Owner],
              responses={503: {'model': ErrorResponse}})
    def parse_rules(body: RuleInstruction, request: Request, db: Database):
        try:
            rules, explanation = preview_call_rules(db, request.app.state.provider, body.text)
        except AssistantUnavailable:
            raise fail(503, 'provider_unavailable', 'Please retry shortly.') from None
        except RuleInstructionError as exc:
            raise fail(422, 'validation_error', str(exc)) from None
        return {'rules': rules, 'requires_confirmation': True, 'explanation': explanation,
                'mode': mode(request)}

    @app.get('/api/rules', response_model=CallRules, dependencies=[Owner])
    def rules(db: Database):
        return db.rules()

    @app.put('/api/rules', response_model=CallRules, dependencies=[Owner])
    def replace_rules(body: RuleUpdate, db: Database):
        if not body.confirmed:
            raise fail(400, 'invalid_request', 'Confirm the full rule set before saving.')
        try:
            return db.put_rules(body.rules.for_storage())
        except RuleReferenceError:
            raise fail(400, 'invalid_request', 'Choose an existing contact for each override.') from None
        except OverflowError:
            raise fail(422, 'validation_error', 'Choose a valid busy-mode end time.') from None

    if telephony == 'twilio':
        from twilio_bridge import Bridge, Config
        bridge = Bridge(app, start_ai_call, Config.load())
        app.state.voice = bridge
        app.include_router(bridge.router)
    return app


app = create_app()


def create_local_visit_app() -> FastAPI:
    return create_app(Path(__file__).resolve().parent / 'data' / 'demo.sqlite3',
                      owner_token=DEMO_TOKEN, local_visit=True)
