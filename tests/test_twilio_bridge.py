"""Offline phone calls through the real API, SQLite, WAV decoder and scripted receptionist."""
import asyncio
import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

import httpx
from fastapi.testclient import TestClient
from twilio.request_validator import RequestValidator

import twilio_bridge as voice
from api import create_app
from demo import VOICE_SAMPLE, VOICE_TEXT

ACCOUNT = 'AC' + '1' * 32
CALL = 'CA' + '2' * 32
MEDIA = 'RE' + '3' * 32
OWNER = 'offline-owner-token-for-regression-tests'
ENV = dict(CALLSAATHI_TELEPHONY='twilio', TWILIO_ACCOUNT_SID=ACCOUNT,
           TWILIO_AUTH_TOKEN='offline-signature-fixture', PUBLIC_BASE_URL='https://voice.example',
           OWNER_PHONE='+12025550109', CALLSAATHI_MODE='demo', CALLSAATHI_SEED_DEMO='0',
           CALLSAATHI_OWNER_TOKEN=OWNER, TWILIO_VALIDATE_SIGNATURE='true')
AUTH = {'Authorization': 'Bearer ' + OWNER}


class PhoneTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, ENV, clear=True))
        self.enterContext(patch.object(voice, 'MEDIA_GRACE', 0.4))
        directory = self.enterContext(TemporaryDirectory())
        self.directory = Path(directory)
        self.app = create_app(Path(directory) / 'phone.sqlite3')
        self.client = self.enterContext(TestClient(self.app, base_url='http://127.0.0.1', client=('127.0.0.1', 50000)))
        self.bridge = self.app.state.voice
        self.media_requests = []
        real_client = httpx.AsyncClient
        def client(**options):
            if 'transport' not in options:
                options['transport'] = httpx.MockTransport(self.serve_recording)
            return real_client(**options)
        self.enterContext(patch.object(httpx, 'AsyncClient', side_effect=client))

    def serve_recording(self, request):
        self.media_requests.append((request.method, str(request.url)))
        self.assertEqual(request.url.host, 'api.twilio.com')
        self.assertTrue(request.headers['Authorization'].startswith('Basic '))
        if request.method == 'DELETE':
            return httpx.Response(204)
        return httpx.Response(200, content=VOICE_SAMPLE.read_bytes())

    def post(self, path, call=CALL, **values):
        parts = urlsplit(path)
        path = parts.path + ('?' + parts.query if parts.query else '')
        form = {'From': '+12025550107', 'To': '+12025550108', 'CallSid': call,
                'AccountSid': ACCOUNT, **values}
        sig = RequestValidator(ENV['TWILIO_AUTH_TOKEN']).compute_signature(os.environ['PUBLIC_BASE_URL'] + path, form)
        res = self.client.post(path, data=form, headers={'X-Twilio-Signature': sig})
        self.assertEqual(res.status_code, 200, res.text)
        return ET.fromstring(res.content)

    def start(self, call=CALL, status='no-answer'):
        return self.post('/voice/after-dial', call, DialCallStatus=status)

    def agree(self):
        gather = self.start().find('Gather')
        return self.post(gather.get('action'), Digits='1').find('Record')

    def rows(self):
        return self.client.get('/api/calls', headers=AUTH).json()['items']

    def wait_final(self):
        async def wait():
            line = self.bridge.lines.get(CALL)
            if line:
                self.assertIsNotNone(line.finishing)
                await asyncio.wait_for(asyncio.shield(line.finishing), 3)
        self.client.portal.call(wait)
        self.assertNotIn(CALL, self.bridge.lines)

    def test_owner_dial(self):
        dial = self.post('/voice/incoming').find('Dial')
        self.assertEqual(dial.findtext('Number'), ENV['OWNER_PHONE'])
        self.assertEqual((dial.get('timeout'), dial.get('callerId')), ('20', '+12025550108'))
        self.assertEqual(self.client.get('/api/health').json()['telephony'], 'twilio')
        self.assertFalse(any(p.startswith('/voice') for p in self.app.openapi()['paths']))

    def test_owner_answers(self):
        for status in ('answered', 'completed'):
            self.assertIsNotNone(self.start(status=status).find('Hangup'))
        self.assertFalse(self.bridge.lines)
        self.assertEqual(self.rows(), [])

    def test_fallback_and_retries(self):
        for i, status in enumerate(('busy', 'failed', 'no-answer', 'canceled')):
            call = 'CA' + str(i) * 32
            root = self.start(call, status)
            self.assertIn('permission', root.findtext('Gather/Say'))
            self.assertIsNone(root.find('Record'))
            self.assertEqual(ET.tostring(root), ET.tostring(self.start(call, status)))
        self.assertEqual(len(self.bridge.lines), 4)

    def test_refusal_and_preconsent_hangup(self):
        root = self.post(self.start().find('Gather').get('action'), SpeechResult='no')
        self.assertIsNotNone(root.find('Hangup'))
        self.wait_final()
        other = 'CA' + 'f' * 32
        self.start(other)
        self.post('/voice/status', other, CallStatus='completed')
        self.assertFalse(self.media_requests)
        self.assertEqual(self.rows(), [])

    def test_signed_replay_with_wav(self):
        self.assertIsNotNone(self.post('/voice/incoming').find('Dial'))
        gather = self.start().find('Gather')
        handoff = self.post(gather.get('action'), Digits='1')
        self.assertEqual(handoff.findtext('Say'), 'Thanks. Who’s calling, and what would you like me to pass along?')
        rec = handoff.find('Record')
        self.assertEqual(rec.get('maxLength'), '20')
        attributes = {'RecordingUrl': f'https://api.twilio.com/2010-04-01/Accounts/{ACCOUNT}/Recordings/{MEDIA}'}
        root = self.post(rec.get('action'), **attributes)
        self.assertIsNotNone(root.find('Record'))
        self.assertEqual(root.find('Say').get('language'), 'hi-IN')
        self.assertEqual(ET.tostring(root), ET.tostring(self.post(rec.get('action'), **attributes)))
        self.post(rec.get('recordingStatusCallback'), RecordingSid=MEDIA, RecordingStatus='completed')
        self.assertEqual([m for m, _ in self.media_requests], ['GET', 'DELETE'])
        self.post('/voice/status', CallStatus='completed')
        self.post('/voice/status', CallStatus='completed')
        self.wait_final()
        self.assertEqual(len(self.rows()), 1)
        row = self.rows()[0]
        detail = self.client.get('/api/calls/' + row['call_id'], headers=AUTH).json()
        self.assertEqual(detail['analysis_status'], 'ready')
        self.assertTrue(row['summary'])
        self.assertFalse(row['has_audio'])
        self.assertIn(VOICE_TEXT, [t['content'] for t in detail['transcript']])
        self.assertTrue(self.client.get('/api/inbox', headers=AUTH).json()['items'])
        if os.getenv('PHONE_REPLAY_SHOW') == '1' or getattr(self, 'show_result', False):
            print(json.dumps({'call': row, 'analysis_status': detail['analysis_status'],
                              'tasks': len(detail['tasks'])}, ensure_ascii=True, indent=2))

    def test_ready_callback_after_hangup(self):
        rec = self.agree()
        self.post('/voice/status', CallStatus='completed')
        self.post(rec.get('recordingStatusCallback'), RecordingSid=MEDIA, RecordingStatus='completed')
        self.wait_final()
        self.assertEqual(len(self.rows()), 1)
        self.assertTrue(self.rows()[0]['summary'])

    def test_recording_ready_before_action(self):
        rec = self.agree()
        self.post(rec.get('recordingStatusCallback'), RecordingSid=MEDIA, RecordingStatus='completed')
        self.assertIsNotNone(self.post(rec.get('action'), RecordingSid=MEDIA).find('Record'))
        self.assertEqual(len(self.media_requests), 2)

    def test_unclear_and_turn_limit(self):
        gather = self.start().find('Gather')
        for _ in range(5):
            root = self.post(gather.get('action'))
            gather = root.find('Gather')
            self.assertIsNotNone(gather)
        self.assertIsNotNone(self.post(gather.get('action')).find('Hangup'))
        self.wait_final()
        self.assertFalse(self.rows())

    def test_escaped_speech_and_safe_unknown(self):
        root = voice.goodbye('क्या <हुआ> & "क्यों"?', 'hi-IN')
        xml = ET.tostring(root)
        self.assertIn(b'&lt;', xml)
        self.assertIn(b'&amp;', xml)
        self.assertEqual(ET.fromstring(xml).find('Say').get('language'), 'hi-IN')
        self.assertIsNotNone(self.post('/voice/turn?n=1&event=record').find('Hangup'))

    def test_bad_signature_and_account(self):
        for path in ('incoming', 'after-dial', 'turn', 'status'):
            self.assertEqual(self.client.post('/voice/' + path, data={'AccountSid': ACCOUNT}).status_code, 403)
        self.assertEqual(self.client.post('/voice/status', data={'CallSid': CALL},
                                         headers={'X-Twilio-Signature': 'invalid'}).status_code, 403)

    def test_signed_form_and_query_are_bound_to_account(self):
        unsigned = {'CallSid': CALL, 'AccountSid': ACCOUNT}
        signature = RequestValidator(ENV['TWILIO_AUTH_TOKEN']).compute_signature(
            ENV['PUBLIC_BASE_URL'] + '/voice/turn?n=1&event=poll', unsigned)
        headers = {'X-Twilio-Signature': signature}
        self.assertEqual(self.client.post('/voice/turn?n=2&event=poll', data=unsigned, headers=headers).status_code, 403)
        self.assertEqual(self.client.post('/voice/turn?n=1&event=poll', data={**unsigned, 'Digits': '1'},
                                          headers=headers).status_code, 403)
        foreign = {**unsigned, 'AccountSid': 'AC' + '9' * 32}
        valid = RequestValidator(ENV['TWILIO_AUTH_TOKEN']).compute_signature(
            ENV['PUBLIC_BASE_URL'] + '/voice/status', foreign)
        self.assertEqual(self.client.post('/voice/status', data=foreign,
                                          headers={'X-Twilio-Signature': valid}).status_code, 403)

    def test_media_url_and_reordered_completion(self):
        rec = self.agree()
        missing = httpx.Response(404, request=httpx.Request('GET', 'https://api.twilio.com'))
        async def first_unavailable(recording):
            return missing.raise_for_status()
        real_download = self.bridge.download
        attempts = []
        async def fetch(recording):
            attempts.append(recording)
            if len(attempts) == 1:
                return await first_unavailable(recording)
            return await real_download(recording)
        with patch.object(self.bridge, 'download', fetch):
            root = self.post(rec.get('action'), RecordingUrl='https://attacker.invalid/' + MEDIA)
            self.assertIsNotNone(root.find('Redirect'))
            self.post(rec.get('recordingStatusCallback'), RecordingSid=MEDIA, RecordingStatus='completed')
            self.assertIsNotNone(self.post(root.findtext('Redirect')).find('Record'))
        self.assertEqual(attempts, [MEDIA, MEDIA])
        self.assertTrue(all(url.startswith('https://api.twilio.com/') for _, url in self.media_requests))

    def test_default_and_configuration(self):
        with patch.dict(os.environ, {}, clear=True):
            with TestClient(create_app(self.directory / 'default.sqlite3')) as c:
                self.assertEqual(c.post('/voice/incoming').status_code, 404)
                self.assertEqual(c.get('/api/health').json()['telephony'], 'simulated')
            os.environ['CALLSAATHI_TELEPHONY'] = 'twilio'
            with self.assertRaisesRegex(ValueError, 'TWILIO_ACCOUNT_SID'):
                create_app()
        with patch.dict(os.environ, {'TWILIO_VALIDATE_SIGNATURE': 'false'}):
            with self.assertRaisesRegex(ValueError, 'loopback'):
                create_app()

    def test_configured_voices_apply_to_greeting_and_hindi_goodbye(self):
        with patch.dict(os.environ, {'TWILIO_VOICE': 'Polly.Kajal-Neural', 'TWILIO_VOICE_HI': ''}):
            cfg = voice.Config.load()
        with patch.object(self.bridge, 'cfg', cfg):
            self.assertEqual(self.start().find('Gather/Say').get('voice'), 'Polly.Kajal-Neural')
            hindi = self.bridge.goodbye('अलविदा', 'hi-IN').find('Say')
            self.assertEqual(hindi.attrib, {'language': 'hi-IN'})

    def test_withdrawal_discards_transcript(self):
        rec = self.agree()
        self.post(rec.get('action'), RecordingSid=MEDIA)
        from audio import Transcript
        with patch.object(self.app.state.transcriber, 'transcribe', return_value=Transcript('stop recording', 'en-IN')):
            root = self.post('/voice/turn?n=3&event=record', RecordingSid='RE' + '4' * 32)
        self.assertIsNotNone(root.find('Hangup'))
        self.wait_final()
        self.assertEqual(self.rows(), [])

    def test_provider_failure_still_saves_prior_speech(self):
        rec = self.agree()
        next_rec = self.post(rec.get('action'), RecordingSid=MEDIA).find('Record')
        with patch.object(self.bridge, 'download', AsyncMock(side_effect=RuntimeError('unavailable'))):
            root = self.post(next_rec.get('action'), RecordingSid='RE' + '4' * 32)
        self.assertIsNotNone(root.find('Hangup'))
        self.wait_final()
        self.assertTrue(self.rows()[0]['summary'])

    def test_slow_provider_polls_without_repeating_work(self):
        rec = self.agree()
        done = []
        async def slow_download(recording):
            await asyncio.sleep(4.15)
            done.append(recording)
            return VOICE_SAMPLE.read_bytes()
        with patch.object(self.bridge, 'download', slow_download):
            root = self.post(rec.get('action'), RecordingSid=MEDIA)
            self.assertIsNotNone(root.find('Pause'))
            self.assertIsNotNone(self.post(root.findtext('Redirect')).find('Record'))
        self.assertEqual(done, [MEDIA])


if __name__ == '__main__':
    unittest.main()
