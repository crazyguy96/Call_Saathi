"""Single-worker Twilio Voice adapter. Only signed phone callbacks reach caller operations."""
from __future__ import annotations

import asyncio
import logging
import os
import re
from collections import OrderedDict
from dataclasses import dataclass, field
from time import monotonic
from urllib.parse import parse_qsl, urlsplit
from xml.etree import ElementTree as ET

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import Response
from starlette.datastructures import FormData
from twilio.request_validator import RequestValidator

from audio import MAX_AUDIO_BYTES

log = logging.getLogger('callsaathi.voice')
PHONE = re.compile(r'\+[1-9][0-9]{6,14}')
TERMINAL = {'completed', 'no-answer', 'busy', 'failed', 'canceled'}
LIMIT = 512
MEDIA_GRACE = 30
REPEAT = 'I did not catch that. Could you repeat it?'
DEFAULT_VOICE = 'Polly.Aditi'


def sid(value, prefix):
    return bool(re.fullmatch(prefix + '[a-fA-F0-9]{32}', value or ''))


@dataclass(frozen=True)
class Config:
    account: str
    secret: str = field(repr=False)
    base: str
    owner: str = field(repr=False)
    ring: int
    limit: int
    validate: bool
    voice: str
    hindi_voice: str

    @classmethod
    def load(cls):
        names = ('TWILIO_ACCOUNT_SID', 'TWILIO_AUTH_TOKEN', 'PUBLIC_BASE_URL', 'OWNER_PHONE')
        account, secret, base, owner = values = [os.getenv(k, '').strip() for k in names]
        missing = [k for k, v in zip(names, values) if not v]
        if missing:
            raise ValueError('Twilio requires ' + ', '.join(missing))
        flag = os.getenv('TWILIO_VALIDATE_SIGNATURE', 'true').strip().lower()
        if flag not in {'true', 'false'}:
            raise ValueError('TWILIO_VALIDATE_SIGNATURE must be true or false.')
        url = urlsplit(base)
        local = url.hostname in {'localhost', '127.0.0.1', '::1'}
        if not url.hostname or url.username or url.password or url.query or url.fragment or url.path.strip('/'):
            raise ValueError('PUBLIC_BASE_URL must be a plain HTTPS origin.')
        if flag == 'false' and not local:
            raise ValueError('Unsigned callbacks require a loopback PUBLIC_BASE_URL.')
        if url.scheme != 'https' and not (local and flag == 'false' and url.scheme == 'http'):
            raise ValueError('PUBLIC_BASE_URL must use HTTPS.')
        if not sid(account, 'AC') or not PHONE.fullmatch(owner):
            raise ValueError('Check TWILIO_ACCOUNT_SID and OWNER_PHONE (E.164).')
        def integer(key, default, maximum):
            value = os.getenv(key, default)
            if not value.isascii() or not value.isdigit() or not 1 <= int(value) <= maximum:
                raise ValueError(f'{key} must be from 1 to {maximum}.')
            return int(value)
        voice = os.getenv('TWILIO_VOICE', DEFAULT_VOICE).strip()
        hindi_voice = os.getenv('TWILIO_VOICE_HI', voice).strip()
        return cls(account, secret, base.rstrip('/'), owner, integer('RING_SECONDS', '20', 600),
                   integer('TWILIO_MAX_TURNS', '6', 50), flag == 'true', voice, hindi_voice)


def say(root, text, language=None, config=None):
    lang = 'hi-IN' if (language or '').split('-')[0] == 'hi' else 'en-IN'
    voice = (config.hindi_voice if lang == 'hi-IN' else config.voice) if config else DEFAULT_VOICE
    attributes = {'language': lang}
    if voice:
        attributes['voice'] = voice
    # Remove disallowed XML characters even when a model returns control bytes.
    ET.SubElement(root, 'Say', attributes).text = re.sub(
        r'[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]', '', text)


def goodbye(text=None, language=None, config=None):
    root = ET.Element('Response')
    if text:
        say(root, text, language, config)
    ET.SubElement(root, 'Hangup')
    return root


def reply(root):
    return Response(ET.tostring(root, encoding='utf-8'), media_type='application/xml')


@dataclass
class Line:
    call_id: str
    token: str = field(repr=False)
    greeting: str
    number: int = 1
    consent: bool = False
    ended: bool = False
    born: float = field(default_factory=monotonic)
    worker: asyncio.Task | None = None
    finishing: asyncio.Task | None = None
    ready: asyncio.Event = field(default_factory=asyncio.Event)
    media: str | None = None
    last_number: int = 0
    last_xml: ET.Element | None = None


class Bridge:
    def __init__(self, app, start_ai, config):
        self.app, self.start_ai, self.cfg = app, start_ai, config
        self.lines: dict[str, Line] = {}
        self.closed: OrderedDict[str, float] = OrderedDict()
        self.jobs = set()
        self.router = APIRouter(include_in_schema=False)
        for path in ('incoming', 'after-dial', 'turn', 'status'):
            self.router.add_api_route('/voice/' + path, self.webhook, methods=['POST'])

    def job(self, coroutine):
        task = asyncio.create_task(coroutine)
        self.jobs.add(task)
        task.add_done_callback(self.jobs.discard)
        return task

    def mark_closed(self, key):
        self.closed[key] = monotonic()
        self.closed.move_to_end(key)
        while len(self.closed) > LIMIT * 8:
            self.closed.popitem(last=False)

    async def maintain(self):
        while True:
            await asyncio.sleep(20)
            now = monotonic()
            for key, line in list(self.lines.items()):
                if now - line.born > 28 * 60:
                    self.finish(key, line)
            while self.closed and now - next(iter(self.closed.values())) > 1800:
                self.closed.popitem(last=False)

    async def stop(self):
        for key, line in list(self.lines.items()):
            self.finish(key, line)
        if self.jobs:
            await asyncio.gather(*list(self.jobs), return_exceptions=True)

    def url(self, n, event):
        return f'{self.cfg.base}/voice/turn?n={n}&event={event}'

    def goodbye(self, text=None, language=None):
        return goodbye(text, language, self.cfg)

    def prompt(self, line, text, language=None):
        root = ET.Element('Response')
        if not line.consent:
            gather = ET.SubElement(root, 'Gather', input='dtmf speech', numDigits='1', language='en-IN',
                                   action=self.url(line.number, 'consent'), method='POST',
                                   actionOnEmptyResult='true', timeout='5', speechTimeout='auto')
            say(gather, text, language, self.cfg)
            say(gather, 'Twilio records each message temporarily for transcription. '
                        'Press 1 or say yes to agree. Press 2 or say no to decline.', config=self.cfg)
        else:
            say(root, text, language, self.cfg)
            ET.SubElement(root, 'Record', action=self.url(line.number, 'record'), method='POST',
                          recordingStatusCallback=self.url(line.number, 'media'),
                          recordingStatusCallbackMethod='POST', recordingStatusCallbackEvent='completed absent',
                          maxLength='20', timeout='3', playBeep='false', trim='trim-silence')
        return root

    async def api(self, path, line, **kwargs):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),
                                     base_url='http://app') as client:
            return await client.post('/api/' + path, headers={
                'Authorization': 'Bearer ' + line.token, **kwargs.pop('headers', {})}, **kwargs)

    def finish(self, key, line, grace=False):
        if line.finishing:
            return
        line.ended = True
        async def finalize():
            try:
                # A caller can hang up while speaking. The recording-ready callback
                # may arrive after the terminal call callback.
                deadline = monotonic() + MEDIA_GRACE
                while grace and line.consent and line.worker is None and monotonic() < deadline:
                    await asyncio.sleep(0.2)
                if line.worker:
                    await asyncio.shield(line.worker)
                for attempt in range(2):
                    result = await self.api('calls/end', line, json={'call_id': line.call_id})
                    if result.is_success or result.status_code < 500:
                        break
                    await asyncio.sleep(0.25)
                if not result.is_success:
                    log.warning('voice finalization failed call=%s status=%s', key, result.status_code)
            except Exception as exc:
                log.warning('voice finalization failed call=%s type=%s', key, type(exc).__name__)
            finally:
                self.lines.pop(key, None)
                self.mark_closed(key)
        line.finishing = self.job(finalize())

    def media_url(self, recording):
        # Build the trusted API URL from validated SIDs. Never fetch a callback-supplied URL.
        return f'https://api.twilio.com/2010-04-01/Accounts/{self.cfg.account}/Recordings/{recording}'

    async def delete(self, recording):
        try:
            async with httpx.AsyncClient(timeout=4) as client:
                result = await client.delete(self.media_url(recording) + '.json',
                                             auth=(self.cfg.account, self.cfg.secret))
                if result.status_code not in {200, 204, 404}:
                    log.warning('voice recording deletion failed recording=%s status=%s', recording, result.status_code)
        except Exception as exc:
            log.warning('voice recording deletion failed recording=%s type=%s', recording, type(exc).__name__)

    async def download(self, recording):
        async with httpx.AsyncClient(timeout=5) as client:
            for delay in (0, 0.4, 1, 2, 3):
                await asyncio.sleep(delay)
                async with client.stream('GET', self.media_url(recording) + '.wav',
                                         auth=(self.cfg.account, self.cfg.secret)) as stream:
                    if stream.status_code in {404, 429, 503}:
                        continue
                    stream.raise_for_status()
                    data = bytearray()
                    async for chunk in stream.aiter_bytes():
                        if len(data) + len(chunk) > MAX_AUDIO_BYTES:
                            raise ValueError('Recording exceeds clip limit.')
                        data.extend(chunk)
                    return bytes(data)
        stream.raise_for_status()

    async def process(self, key, line, recording, text):
        started = monotonic()
        try:
            if recording:
                try:
                    try:
                        blob = await self.download(recording)
                    except httpx.HTTPStatusError as exc:
                        if exc.response.status_code != 404 or line.ready.is_set():
                            raise
                        # The action callback can precede publication of the WAV.
                        await asyncio.wait_for(line.ready.wait(), 20)
                        blob = await self.download(recording)
                finally:
                    await self.delete(recording)
                if blob:
                    audio = await self.api('audio/transcribe', line, content=blob,
                                           headers={'Content-Type': 'audio/wav'},
                                           params={'call_id': line.call_id, 'save_recording': 'false'})
                    if audio.status_code != 422:
                        audio.raise_for_status()
                        text = audio.json()['text']
                log.info('voice transcription call=%s ms=%d', key, (monotonic() - started) * 1000)
            if not text:
                return REPEAT, None, line.consent, False
            tick = monotonic()
            result = await self.api('calls/message', line, json={'call_id': line.call_id, 'text': text})
            result.raise_for_status()
            data = result.json()
            log.info('voice reply call=%s ms=%d', key, (monotonic() - tick) * 1000)
            return data['text'], data['language'], data['consent'], data['closed']
        except Exception as exc:
            log.warning('voice turn failed call=%s type=%s', key, type(exc).__name__)
            return 'Sorry, something went wrong. Goodbye.', None, line.consent, True

    async def turn(self, request, form, key, line):
        event = request.query_params.get('event', '')
        n = int(request.query_params.get('n', '0'))
        ready = event == 'media'
        recording = form.get('RecordingSid') or urlsplit(form.get('RecordingUrl', '')).path.rsplit('/', 1)[-1]
        if recording and not sid(recording, 'RE'):
            raise ValueError('Invalid recording SID.')
        if not line or n != line.number or (line.ended and event not in {'record', 'media'}):
            if ready and recording and (not line or recording != line.media):
                await self.delete(recording)
            if line and n == line.last_number and not ready and not line.ended:
                return line.last_xml
            return ET.Element('Response') if ready else self.goodbye('Goodbye.')
        if event not in ({'media', 'record', 'poll'} if line.consent else {'consent', 'poll'}):
            raise ValueError('Unexpected turn type.')
        if ready:
            line.ready.set()
        if line.worker is None and event != 'poll':
            text = None
            if event == 'consent':
                text = {'1': 'yes', '2': 'no'}.get(form.get('Digits'), form.get('SpeechResult'))
                recording = None
            elif form.get('RecordingStatus') in {'absent', 'failed'}:
                recording = None
            line.media = recording or None
            line.worker = self.job(self.process(key, line, recording, text))
        if ready or line.ended:
            return ET.Element('Response') if ready else self.goodbye()
        if not line.worker:
            return self.goodbye('Goodbye.')
        worker = line.worker
        # Slow providers continue once in the background while Twilio polls.
        done, _ = await asyncio.wait({worker}, timeout=4)
        if line.last_number == n:
            return line.last_xml
        if not done:
            root = ET.Element('Response')
            ET.SubElement(root, 'Pause', length='1')
            ET.SubElement(root, 'Redirect', method='POST').text = self.url(n, 'poll')
            return root
        spoken, language, line.consent, closed = worker.result()
        if closed or n >= self.cfg.limit:
            root = self.goodbye(spoken if closed else spoken + ' Goodbye.', language)
            self.finish(key, line)
        else:
            line.number += 1
            line.ready = asyncio.Event()
            line.worker = None
            root = self.prompt(line, spoken, language)
        line.last_number, line.last_xml = n, root
        return root

    async def webhook(self, request: Request):
        key = None
        try:
            body = bytearray()
            async for chunk in request.stream():
                if len(body) + len(chunk) > 65536:
                    return Response(status_code=413)
                body.extend(chunk)
            form = FormData(parse_qsl(body.decode(), keep_blank_values=True, max_num_fields=160))
            query = request.scope['query_string'].decode('ascii')
            url = self.cfg.base + request.url.path + ('?' + query if query else '')
            if self.cfg.validate:
                if not RequestValidator(self.cfg.secret).validate(url, form, request.headers.get('X-Twilio-Signature', '')):
                    return Response(status_code=403)
            elif (not request.client or request.client.host not in {'127.0.0.1', '::1'}
                  or request.url.hostname not in {'127.0.0.1', 'localhost', '::1'}
                  or any(name in request.headers for name in ('Forwarded', 'X-Forwarded-For', 'X-Forwarded-Host'))):
                return Response(status_code=403)
            if form.get('AccountSid') != self.cfg.account or not sid(form.get('CallSid'), 'CA'):
                return Response(status_code=403)
            key = form['CallSid']
            path = request.url.path
            line = self.lines.get(key)
            if path == '/voice/status':
                if form.get('CallStatus') in TERMINAL:
                    if line:
                        self.finish(key, line, grace=True)
                    else:
                        self.mark_closed(key)
                return reply(ET.Element('Response'))
            if path == '/voice/turn':
                return reply(await self.turn(request, form, key, line))
            if key in self.closed or (line and line.ended):
                return reply(self.goodbye())
            if path == '/voice/incoming':
                target = form.get('To', '')
                if not PHONE.fullmatch(target) or target == self.cfg.owner:
                    return reply(self.goodbye('This phone line is unavailable. Goodbye.'))
                root = ET.Element('Response')
                dial = ET.SubElement(root, 'Dial', callerId=target, timeout=str(self.cfg.ring),
                                     action=self.cfg.base + '/voice/after-dial', method='POST')
                ET.SubElement(dial, 'Number').text = self.cfg.owner
                return reply(root)
            status = form.get('DialCallStatus')
            if status not in {'no-answer', 'busy', 'failed', 'canceled'}:
                if not line:
                    self.mark_closed(key)
                return reply(self.goodbye())
            if not line:
                if len(self.lines) >= LIMIT:
                    return reply(self.goodbye('The line is busy. Please call again.'))
                caller = form.get('From', '')
                label = 'Phone caller' + (' •••• ' + caller[-4:] if PHONE.fullmatch(caller) else '')
                db = request.app.state.store
                route = 'ai_handle' if db.rules()['default_route'] == 'ai_handle' else 'take_message'
                start = self.start_ai(request, db, label, route)
                line = self.lines[key] = Line(start.call_id, start.call_token, start.greeting)
            return reply(self.prompt(line, line.greeting) if line.number == 1 else self.goodbye())
        except Exception as exc:
            log.warning('voice webhook failed call=%s type=%s', key, type(exc).__name__)
            if key in self.lines:
                self.finish(key, self.lines[key])
            return reply(self.goodbye('Sorry, something went wrong. Goodbye.'))
