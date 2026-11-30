"""CallSaathi HTTP integration tests with a temporary SQLite database and offline providers."""

import json
import math
import os
import wave
from array import array
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from api import DEMO_TOKEN, create_app
from audio import MAX_AUDIO_BYTES, SAMPLE_RATE, GroqWhisper, Transcript, parse_transcription, wav_bytes
from deadlines import IST
from demo import QUOTE_TEXT, VOICE_SAMPLE
from llm_client import LLMError
from storage import Store, time_string
from test_post_call import DEVANAGARI, ROMAN, mock_provider, recap

OWNER = {'Authorization': f'Bearer {DEMO_TOKEN}'}
NUMBER = '+12025550101'
HINGLISH_AUDIO_TEXT = 'Mujhe 100 units chahiye, kal shaam tak.'
CONSENT = {'decision': 'granted', 'language': 'hi-IN', 'reply': 'जी, बताइए।'}
DIALOGUE = {'action': 'continue', 'language': 'hi-IN', 'reply': 'जी, अनुरोध समझ गया।'}


def tone_pcm(frequency=440):
    return array('h', (int(math.sin(index * 2 * math.pi * frequency / SAMPLE_RATE) * 1800)
                       for index in range(SAMPLE_RATE))).tobytes()


def wav_tone(frequency=440):
    return wav_bytes([tone_pcm(frequency)])


def whisper_stub(text=HINGLISH_AUDIO_TEXT):
    return SimpleNamespace(transcribe=lambda audio: Transcript(text, 'hi-IN'))


class ApiTests(unittest.TestCase):
    def setUp(self):
        workspace = self.enterContext(TemporaryDirectory())
        self.database = Path(workspace) / 'test.sqlite3'

    def connect(self, provider=None, *, transcriber=None):
        if provider is None:
            provider = SimpleNamespace(live=False)
        return self.enterContext(TestClient(create_app(self.database, provider=provider,
                                                       owner_token=DEMO_TOKEN, transcriber=transcriber)))

    def test_local_visit_exposes_live_ai_only_on_same_origin_loopback(self):
        with patch.dict(os.environ, {'CALLSAATHI_MODE': 'live', 'CALLSAATHI_TELEPHONY': 'simulated'}):
            app = create_app(self.database, provider=SimpleNamespace(live=True),
                             owner_token=DEMO_TOKEN, transcriber=whisper_stub(), local_visit=True)
            with TestClient(app, base_url='http://127.0.0.1:3001', client=('127.0.0.1', 12345)) as client:
                self.assertEqual(self.checked(client.get('/api/health')),
                                 {'status': 'ok', 'mode': 'live', 'telephony': 'simulated', 'local_visit': True})
                self.checked(client.get('/api/profile', headers={**OWNER, 'Origin': 'http://127.0.0.1:3001'}))
                for headers in ({'Origin': 'https://example.com'}, {'Host': 'example.com'},
                                {'X-Forwarded-For': '203.0.113.1'}):
                    self.checked(client.get('/api/profile', headers={**OWNER, **headers}), 403)
            with TestClient(app, base_url='http://127.0.0.1:3001', client=('203.0.113.1', 12345)) as client:
                self.checked(client.get('/api/profile', headers=OWNER), 403)

    def checked(self, response, status=200):
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def start(self, client):
        start = self.checked(client.post('/api/calls/start', headers=OWNER,
                                         json={'caller_number': NUMBER}))
        self.assertEqual(start['route'], 'ai_handle')
        self.assertEqual(start['telephony'], 'simulated')
        return start['call_id'], {'Authorization': f"Bearer {start['call_token']}"}

    def say(self, client, call_id, caller, text, status=200):
        response = client.post('/api/calls/message', headers=caller, json={'call_id': call_id, 'text': text})
        return self.checked(response, status)

    def end(self, client, call_id, caller):
        return self.checked(client.post('/api/calls/end', headers=caller, json={'call_id': call_id}))

    def detail(self, client, call_id):
        return self.checked(client.get(f'/api/calls/{call_id}', headers=OWNER))

    def fill(self, client, text=ROMAN):
        call_id, caller = self.start(client)
        self.assertTrue(self.say(client, call_id, caller, 'yes')['consent'])
        self.say(client, call_id, caller, text)
        return call_id, caller

    def test_openapi_and_pending_endpoints_match_frontend_contract(self):
        client = self.connect()
        self.assertEqual(client.get('/docs').status_code, 200)
        paths = self.checked(client.get('/openapi.json'))['paths']
        operations = {f'{method.upper()} {path}' for path, methods in paths.items() for method in methods}
        fixture = json.loads((Path(__file__).resolve().parents[1] / 'docs' / 'frontend_mocks.json').read_text(encoding='utf-8'))
        self.assertEqual(operations, set(fixture['operations']))
        self.assertEqual(len(operations), 29)
        pending = [(method, path) for path, methods in paths.items()
                   for method, operation in methods.items() if '501' in operation['responses']]
        self.assertEqual(pending, [])
        request_content = paths['/api/audio/transcribe']['post']['requestBody']['content']
        self.assertEqual(set(request_content), {'audio/webm', 'audio/ogg', 'audio/mp4', 'audio/wav'})
        self.assertEqual(request_content['audio/wav']['schema'], {'type': 'string', 'format': 'binary'})
        for method, path in pending:
            with self.subTest(method=method, path=path):
                result = self.checked(client.request(method, path.replace('{id}', 'example'),
                                                     headers=OWNER), 501)
                self.assertEqual(result['error']['code'], 'not_implemented')

    def test_key_free_call_survives_restart_and_retains_unicode(self):
        with TestClient(create_app(self.database, provider=SimpleNamespace(live=False),
                                   owner_token=DEMO_TOKEN)) as client:
            self.assertEqual(self.checked(client.get('/api/health'))['mode'], 'scripted_demo')
            call_id, caller = self.fill(client, DEVANAGARI)
            receipt = self.end(client, call_id, caller)
            self.assertEqual(receipt['analysis_status'], 'ready')
            self.assertEqual(self.end(client, call_id, caller), receipt)
            self.say(client, call_id, caller, 'More information', 409)
        client = self.connect()
        saved = self.detail(client, call_id)
        self.assertEqual(saved['transcript'][0],
                         {'turn_index': 3, 'content': DEVANAGARI, 'role': 'user'})
        self.assertEqual(len(saved['transcript']), 2)
        self.assertEqual({task['title'] for task in saved['tasks']},
                         {'Review requested delivery', 'Send quotation'})
        self.assertEqual(len(self.checked(client.get('/api/inbox', headers=OWNER))['items']), 1)
        result = self.checked(client.get('/api/calls', params={'q': 'यूनिट'}, headers=OWNER))
        self.assertEqual(result['items'][0]['call_id'], call_id)

    def test_live_shaped_call_creates_recap_task_and_notification(self):
        extracted = recap(ROMAN)
        extracted['tasks'][0]['deadline'] = extracted['deadlines'][0]
        provider = mock_provider(CONSENT, DIALOGUE, extracted)
        client = self.connect(provider)
        self.assertEqual(self.checked(client.get('/api/health'))['mode'], 'live')
        provider.chat_json.assert_not_called()
        call_id, caller = self.fill(client)
        self.assertEqual(self.end(client, call_id, caller)['analysis_status'], 'ready')
        saved = self.detail(client, call_id)
        self.assertEqual(saved['analysis']['quantities'][0]['value'], '100')
        self.assertEqual(saved['analysis']['deadlines'][0]['text'], 'kal shaam tak')
        task = next(item for item in saved['tasks'] if 'quotation' in item['title'])
        delivery = next(item for item in saved['tasks'] if 'delivery' in item['title'])
        self.assertIsNone(task['due_at'])
        date = datetime.fromisoformat(saved['occurred_at']).astimezone(IST).date() + timedelta(days=1)
        local_due = datetime.fromisoformat(delivery['due_at']).astimezone(IST)
        self.assertEqual((local_due.date(), local_due.hour, local_due.minute), (date, 18, 0))
        self.assertEqual(saved['urgency'], 'normal')
        self.assertEqual(task['call_id'], call_id)
        self.assertEqual(task['evidence'][0]['turn_index'], 3)

        task_path = f"/api/tasks/{task['task_id']}"
        due = '2026-11-28T10:00:00+05:30'
        updated = self.checked(client.patch(task_path, headers=OWNER,
                                            json={'status': 'completed', 'due_at': due}))
        self.assertTrue(updated['due_at'].startswith('2026-11-28T04:30:00'))
        result = self.checked(client.get('/api/tasks?status=completed', headers=OWNER))
        self.assertEqual(result['items'], [updated])
        cleared = self.checked(client.patch(task_path, headers=OWNER, json={'due_at': None}))
        self.assertIsNone(cleared['due_at'])

        updated = self.checked(client.patch(f'/api/calls/{call_id}', headers=OWNER,
                                            json={'reviewed': True}))
        self.assertTrue(updated['reviewed'])
        inbox = self.checked(client.get('/api/inbox', headers=OWNER))
        self.assertTrue(inbox['items'][0]['reviewed'])
        self.checked(client.delete(f'/api/calls/{call_id}', headers=OWNER), 400)
        response = client.delete(f'/api/calls/{call_id}?confirm=true', headers=OWNER)
        self.assertEqual((response.status_code, response.content), (204, b''))
        self.checked(client.get(f'/api/calls/{call_id}', headers=OWNER), 404)
        for path in ('/api/tasks', '/api/inbox'):
            self.assertEqual(self.checked(client.get(path, headers=OWNER))['items'], [])
        self.assertEqual(provider.chat_json.call_count, 3)

    def test_no_consent_and_withdrawal_leave_no_persistent_record(self):
        client = self.connect()
        call_id, caller = self.start(client)
        self.say(client, call_id, caller, 'Private details before consent')
        self.assertTrue(self.say(client, call_id, caller, 'no')['closed'])
        self.assertEqual(self.end(client, call_id, caller)['status'], 'discarded')
        withdrawal, caller = self.fill(client, 'Private details after consent')
        reply = self.say(client, withdrawal, caller, 'stop recording')
        self.assertTrue(reply['closed'])
        self.assertFalse(reply['consent'])
        self.assertEqual(self.end(client, withdrawal, caller)['status'], 'discarded')
        manual, caller = self.start(client)
        self.assertEqual(self.end(client, manual, caller)['status'], 'discarded')
        for path in ('/api/calls', '/api/tasks', '/api/inbox'):
            self.assertEqual(self.checked(client.get(path, headers=OWNER))['items'], [])
        raw_database = self.database.read_bytes()
        self.assertNotIn(b'Private details', raw_database)
        self.assertNotIn(NUMBER.encode(), raw_database)

    def test_consent_then_hangup_creates_no_recap(self):
        client = self.connect()
        call_id, caller = self.start(client)
        self.say(client, call_id, caller, 'yes')
        result = self.end(client, call_id, caller)
        self.assertEqual((result['status'], result['analysis_status']), ('completed', 'skipped'))
        self.assertEqual(self.detail(client, call_id)['transcript'], [])
        self.assertEqual(self.checked(client.get('/api/inbox', headers=OWNER))['items'], [])

    def test_analysis_failure_preserves_transcript_and_retries_without_duplicates(self):
        provider = mock_provider(CONSENT, DIALOGUE, LLMError('fake', 'secret-error'), recap(ROMAN))
        client = self.connect(provider)
        call_id, caller = self.fill(client)
        self.assertEqual(self.end(client, call_id, caller)['analysis_status'], 'failed')
        saved = self.detail(client, call_id)
        self.assertEqual(saved['transcript'][0]['content'], ROMAN)
        self.assertIsNone(saved['analysis'])
        self.assertEqual(self.end(client, call_id, caller)['analysis_status'], 'ready')
        self.assertEqual(self.end(client, call_id, caller)['analysis_status'], 'ready')
        self.assertEqual(len(self.checked(client.get('/api/tasks', headers=OWNER))['items']), 2)
        self.assertEqual(len(self.checked(client.get('/api/inbox', headers=OWNER))['items']), 1)
        self.assertEqual(provider.chat_json.call_count, 4)

    def test_concurrent_end_can_be_polled_and_only_saves_one_recap(self):
        entered, release = Event(), Event()

        def completion(messages):
            if messages[0]['content'].startswith('Analyze this completed call'):
                entered.set()
                if not release.wait(4):
                    raise AssertionError('Test did not release the mock provider.')
                return recap(ROMAN)
            return CONSENT if len(messages) == 3 else DIALOGUE

        provider = SimpleNamespace(live=True, chat_json=completion)
        client = self.connect(provider)
        call_id, caller = self.fill(client)
        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(self.end, client, call_id, caller)
            try:
                self.assertTrue(entered.wait(3))
                duplicate = executor.submit(self.end, client, call_id, caller)
                self.assertEqual(self.detail(client, call_id)['analysis_status'], 'pending')
            finally:
                release.set()
            self.assertEqual(first.result(timeout=5), duplicate.result(timeout=5))
        self.assertEqual(len(self.checked(client.get('/api/tasks', headers=OWNER))['items']), 2)
        self.assertEqual(len(self.checked(client.get('/api/inbox', headers=OWNER))['items']), 1)

    def test_provider_turn_error_has_standard_envelope(self):
        client = self.connect(mock_provider(LLMError('fake', 'Fictional provider detail')))
        call_id, caller = self.start(client)
        error = self.say(client, call_id, caller, 'yes', 503)['error']
        self.assertEqual(error['code'], 'provider_unavailable')
        self.assertNotIn('Fictional provider detail', error['message'])

    def test_call_tokens_are_scoped_and_crud_requires_owner(self):
        client = self.connect()
        call_id, caller = self.start(client)
        another, _ = self.start(client)
        self.say(client, another, caller, 'yes', 401)
        self.say(client, call_id, OWNER, 'yes', 403)
        self.checked(client.get('/api/calls', headers=caller), 403)
        self.checked(client.get('/api/tasks'), 401)
        self.checked(client.get('/api/reminders', headers=caller), 403)
        self.checked(client.post(f'/api/audio/transcribe?call_id={another}', headers=caller), 401)
        self.checked(client.post(f'/api/audio/transcribe?call_id={call_id}', headers=caller), 415)
        self.checked(client.post('/api/calls/start', headers=OWNER, json={'caller_number': 'abc'}), 400)
        self.assertEqual(self.checked(client.put('/api/settings', headers=OWNER,
                                                json={'preferred_language': 'bad!'}), 422)['error']['code'],
                         'validation_error')

    def test_profile_contacts_settings_and_cors(self):
        client = self.connect()
        body = {'display_name': 'Krishna', 'business_name': 'Example Shop',
                'approved_business_facts': {'hours': '9 AM to 6 PM'}}
        profile = self.checked(client.put('/api/profile', headers=OWNER, json=body))
        self.assertEqual(profile['timezone'], 'Asia/Kolkata')
        self.assertEqual(self.checked(client.get('/api/profile', headers=OWNER)), profile)
        contact = {'name': 'Demo Contact', 'number': '(123) 456-7890', 'group': 'family'}
        saved = self.checked(client.put('/api/contacts', headers=OWNER, json=contact))
        self.assertEqual(saved['number'], '+911234567890')
        updated = self.checked(client.put('/api/contacts', headers=OWNER,
                                            json=dict(contact, name='Renamed', number=saved['number'])))
        self.assertEqual(saved['contact_id'], updated['contact_id'])
        self.assertEqual(self.checked(client.get('/api/contacts', headers=OWNER))['items'], [updated])
        settings = self.checked(client.put('/api/settings', headers=OWNER,
                                           json={'preferred_language': 'hi-IN'}))
        self.assertEqual(self.checked(client.get('/api/settings', headers=OWNER)), settings)
        response = client.options('/api/calls', headers={'Origin': 'http://localhost:5173',
                                  'Access-Control-Request-Method': 'GET',
                                  'Access-Control-Request-Headers': 'Authorization'})
        self.assertEqual(response.headers['Access-Control-Allow-Origin'], 'http://localhost:5173')

    def chat(self, client, text, conversation_id=None, status=200, headers=OWNER, confirmation_id=None):
        body = {'text': text}
        if conversation_id is not None:
            body['conversation_id'] = conversation_id
        if confirmation_id is not None:
            body['confirmation_id'] = confirmation_id
        return self.checked(client.post('/api/assistant/chat', headers=headers, json=body), status)

    def test_scripted_assistant_resolves_persisted_context_after_restart(self):
        with TestClient(create_app(self.database, provider=SimpleNamespace(live=False),
                                   owner_token=DEMO_TOKEN)) as client:
            call_id, caller = self.fill(client)
            self.end(client, call_id, caller)
            briefing = self.chat(client, 'What have I missed?')
            self.assertEqual(briefing['mode'], 'scripted_demo')
            self.assertEqual(briefing['related_call_ids'], [call_id])
        client = self.connect()
        self.checked(client.delete('/api/calls/c?confirm=true', headers=OWNER), 404)
        answer = self.chat(client, 'What exactly did the customer ask?', briefing['conversation_id'])
        self.assertEqual(answer['related_call_ids'], [call_id])
        self.assertIn(ROMAN, answer['text'])

    def test_assistant_opens_the_selected_call_even_with_a_newer_call(self):
        client = self.connect()
        older, caller = self.fill(client)
        self.end(client, older, caller)
        newer, caller = self.fill(client)
        self.end(client, newer, caller)
        answer = self.chat(client, f'What did the caller request in call {older}?')
        self.assertEqual(answer['related_call_ids'], [older])

    def test_demo_reminder_clarification_keeps_title_and_india_date(self):
        client = self.connect()
        call_id, caller = self.fill(client)
        self.end(client, call_id, caller)
        briefing = self.chat(client, 'What have I missed?')
        context = briefing['conversation_id']
        draft = self.chat(client, 'Remind me to call him tomorrow.', context)
        self.assertIn('date and time', draft['text'])
        self.assertEqual(self.checked(client.get('/api/reminders', headers=OWNER))['items'], [])
        ready = self.chat(client, 'At 10 AM.', context)
        self.assertIn('10:00 AM IST', ready['text'])
        self.assertEqual(self.checked(client.get('/api/reminders', headers=OWNER))['items'], [])
        result = self.chat(client, 'Confirm', context, confirmation_id=ready['pending_confirmation_id'])
        self.assertIn('Reminder scheduled', result['text'])
        reminder, = self.checked(client.get('/api/reminders', headers=OWNER))['items']
        self.assertEqual(reminder['call_id'], call_id)
        self.assertEqual(reminder['title'], 'call him')
        self.assertEqual(datetime.fromisoformat(reminder['due_at']).strftime('%H:%M'), '04:30')

    def test_mocked_live_assistant_reads_data_and_completes_one_task(self):
        provider = mock_provider(CONSENT, DIALOGUE, recap(DEVANAGARI, '१००', 'यूनिट', 'कल शाम तक'))
        client = self.connect(provider)
        call_id, caller = self.fill(client, DEVANAGARI)
        self.end(client, call_id, caller)
        task_id = Store(self.database).tasks('pending', query='quotation')[0]['task_id']
        provider.chat_json.side_effect = (
            {'action': 'tasks', 'language': 'hi-IN', 'query': 'quotation'},
            {'reply': 'कोटेशन भेजना बाकी है।', 'call_ids': [call_id], 'task_ids': [task_id]},
            {'action': 'complete_task', 'language': 'hi-IN', 'use_context': True},
        )
        listing = self.chat(client, 'कौन से काम बाकी हैं?')
        self.assertEqual(listing['mode'], 'live')
        self.assertEqual(listing['language'], 'hi-IN')
        self.assertEqual(listing['related_call_ids'], [call_id])
        self.assertEqual(listing['related_task_ids'], [task_id])
        preview = self.chat(client, 'वह काम पूरा कर दो', listing['conversation_id'])
        self.assertTrue(preview['pending_confirmation_id'])
        self.assertEqual(self.checked(client.get('/api/tasks?status=completed', headers=OWNER))['items'], [])
        completed = self.chat(client, 'पुष्टि करें', listing['conversation_id'])
        self.assertEqual(completed['related_task_ids'], [task_id])
        returned = self.checked(client.get('/api/tasks?status=completed', headers=OWNER))['items']
        self.assertEqual([item['task_id'] for item in returned], [task_id])
        request = json.loads(provider.chat_json.call_args.args[0][1]['content'])
        self.assertEqual(request['previous_result_refs']['task_ids'], [task_id])
        self.assertNotIn(DEVANAGARI, json.dumps(request, ensure_ascii=False))
        self.assertIn('+05:30', request['now_in_India'])

    def test_live_planned_reminder_links_to_previous_task(self):
        due = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        provider = mock_provider(CONSENT, DIALOGUE, recap(ROMAN))
        client = self.connect(provider)
        call_id, caller = self.fill(client)
        self.end(client, call_id, caller)
        task_ids = [task['task_id'] for task in Store(self.database).tasks('pending', call_id=call_id)]
        provider.chat_json.side_effect = (
            {'action': 'briefing'},
            {'reply': 'A caller requested delivery and a quotation.', 'call_ids': [call_id], 'task_ids': task_ids},
            {'action': 'create_reminder', 'title': 'Send the quotation', 'use_context': True, 'due_at': due},
        )
        briefing = self.chat(client, 'What did I miss?')
        preview = self.chat(client, 'Remind me tomorrow at 10 AM to send the quotation',
                            briefing['conversation_id'])
        response = self.chat(client, 'Confirm', briefing['conversation_id'],
                             confirmation_id=preview['pending_confirmation_id'])
        reminder, = self.checked(client.get('/api/reminders', headers=OWNER))['items']
        self.assertEqual(reminder['call_id'], call_id)
        self.assertEqual([reminder['task_id']], response['related_task_ids'])
        self.assertIn('Reminder scheduled', response['text'])

    def test_assistant_rejects_stale_confirmation_and_does_not_replay_a_write(self):
        client = self.connect()
        first = self.chat(client, 'Remind me tomorrow at 10 AM to call the supplier.')
        self.assertTrue(first['pending_confirmation_id'])
        conversation = first['conversation_id']
        second = self.chat(client, 'Remind me tomorrow at 11 AM to call the supplier.', conversation)
        self.assertNotEqual(first['pending_confirmation_id'], second['pending_confirmation_id'])
        stale = self.chat(client, 'Confirm', conversation, confirmation_id=first['pending_confirmation_id'])
        self.assertIn('no longer current', stale['text'])
        self.assertEqual(self.checked(client.get('/api/reminders', headers=OWNER))['items'], [])
        confirmed = self.chat(client, 'Confirm', conversation, confirmation_id=second['pending_confirmation_id'])
        self.assertIsNone(confirmed['pending_confirmation_id'])
        retry = self.chat(client, 'Confirm', conversation, confirmation_id=second['pending_confirmation_id'])
        self.assertIn('no change', retry['text'])
        self.assertEqual(len(self.checked(client.get('/api/reminders', headers=OWNER))['items']), 1)

    def test_assistant_cancel_discards_the_preview(self):
        client = self.connect()
        preview = self.chat(client, 'Remind me tomorrow at 11 AM to call the supplier.')
        self.assertTrue(preview['pending_confirmation_id'])
        result = self.chat(client, 'Cancel', preview['conversation_id'],
                           confirmation_id=preview['pending_confirmation_id'])
        self.assertIsNone(result['pending_confirmation_id'])
        self.assertEqual(self.checked(client.get('/api/reminders', headers=OWNER))['items'], [])

    def test_live_overview_returns_saved_calls_and_pending_tasks(self):
        provider = mock_provider(CONSENT, DIALOGUE, recap(ROMAN))
        client = self.connect(provider)
        call_id, caller = self.fill(client)
        self.end(client, call_id, caller)
        self.checked(client.patch(f'/api/calls/{call_id}', headers=OWNER, json={'reviewed': True}))

        task_ids = [task['task_id'] for task in Store(self.database).tasks('pending', call_id=call_id)]
        synthesis = 'A caller needs a delivery and a quotation. Both follow-ups are still open.'
        for question in ('Give me a summary of everything.', 'Anything important I should catch up on?'):
            provider.chat_json.side_effect = (
                {'action': 'overview'},
                {'reply': synthesis, 'call_ids': [call_id], 'task_ids': task_ids},
            )
            result = self.chat(client, question)

            self.assertEqual(result['mode'], 'live')
            self.assertEqual(result['text'], synthesis)
            self.assertEqual(result['related_call_ids'], [call_id])
            self.assertEqual(result['related_task_ids'], task_ids)
            records = json.loads(provider.chat_json.call_args.args[0][1]['content'])['records']
            self.assertEqual(records['call_totals']['saved'], 1)

    def test_demo_workspace_summary_includes_reminders_and_notifications(self):
        client = self.connect()
        call_id, caller = self.fill(client)
        self.end(client, call_id, caller)
        due = (datetime.now(IST) + timedelta(days=1)).isoformat()
        Store(self.database).create_reminder('Review tomorrow’s quotation', due, call_id, None)

        result = self.chat(client, 'Give me a summary of everything.')

        self.assertEqual(result['mode'], 'scripted_demo')
        self.assertEqual(result['related_call_ids'], [call_id])
        self.assertIn('Scheduled reminders: 1.', result['text'])
        self.assertIn('Unread notifications: 1.', result['text'])
        self.assertIn('Review tomorrow’s quotation', result['text'])

    def test_live_workspace_all_supplies_app_records_for_a_cross_dataset_question(self):
        provider = mock_provider({'action': 'workspace', 'source': 'all'},
                                 {'reply': 'The workspace has one saved call.'})
        client = self.connect(provider)
        Store(self.database).save_call('call_sample', 'Fictional caller', time_string(),
                                       [{'role': 'user', 'content': 'I need a quote.',
                                         'turn_index': 3}], 'skipped')

        self.chat(client, 'Compare today’s calls with my saved contacts and routing settings.')

        records = json.loads(provider.chat_json.call_args.args[0][1]['content'])['records']
        self.assertEqual(records['call_totals']['saved'], 1)
        self.assertIn('I need a quote.', records['calls'][0]['transcript'])
        self.assertTrue({'tasks', 'reminders', 'inbox', 'contacts', 'profile',
                         'preferences', 'routing_rules'}.issubset(records))

    def test_call_count_uses_india_day_and_distinguishes_repeat_callers(self):
        client = self.connect()
        store = Store(self.database)
        midnight = datetime.now(IST).replace(hour=0, minute=0, second=0, microsecond=0)
        for key, caller, occurred in (
            ('before', 'Previous day', midnight - timedelta(microseconds=1)),
            ('start', 'Fictional caller', midnight),
            ('repeat', 'Fictional caller', midnight + timedelta(minutes=1)),
            ('second', 'Another caller', midnight + timedelta(minutes=2)),
            ('next', 'Next day', midnight + timedelta(days=1)),
        ):
            store.save_call('call_' + key, caller, time_string(occurred), [], 'skipped')

        answer = self.chat(client, 'How many people called me today?')

        self.assertIn('3 saved calls', answer['text'])
        self.assertIn('2 distinct identified callers', answer['text'])
        self.assertEqual(set(answer['related_call_ids']), {'call_start', 'call_repeat', 'call_second'})

    def test_workspace_answer_uses_the_selected_saved_recording(self):
        provider = mock_provider({'action': 'workspace', 'source': 'recording', 'latest': True},
                                 {'reply': 'The caller requested 100 units.',
                                  'call_ids': ['call_audio', 'call_invented'],
                                  'task_ids': ['task_invented']})
        client = self.connect(provider, transcriber=whisper_stub())
        Store(self.database).save_call('call_audio', 'Fictional caller', time_string(), [], 'skipped',
                                       audio=('audio/wav', wav_tone()))

        reply = self.chat(client, 'Listen to the recording of my latest call.')

        self.assertEqual(reply['related_call_ids'], ['call_audio'])
        self.assertEqual(reply['related_task_ids'], [])
        self.assertIn('100 units', reply['text'])
        payload = json.loads(provider.chat_json.call_args.args[0][1]['content'])
        self.assertEqual(payload['records']['recording_transcript'], HINGLISH_AUDIO_TEXT)

    def test_named_caller_reason_uses_only_that_callers_calls_on_the_requested_day(self):
        now = datetime.now(IST)
        provider = mock_provider({'action': 'call_reason', 'query': 'Rahul', 'day': now.date().isoformat()}, {
            'reply': 'Rahul requested 12 boxes by 3 PM tomorrow and asked for a quotation.',
            'call_ids': ['call_rahul_today'],
        })
        client = self.connect(provider)
        store = Store(self.database)
        for key, caller, when, words in (
            ('rahul_today', 'Rahul (Demo Customer)', now, 'I need 12 boxes by 3 PM tomorrow and a quotation.'),
            ('rahul_yesterday', 'Rahul (Demo Customer)', now - timedelta(days=1), 'Please send a catalog.'),
            ('other_today', 'Asha', now, 'Rahul referred me to you.'),
        ):
            store.save_call('call_' + key, caller, time_string(when),
                            [{'role': 'user', 'content': words, 'turn_index': 3}], 'skipped')

        result = self.chat(client, 'Why did Rahul call me today?')

        self.assertEqual(result['related_call_ids'], ['call_rahul_today'])
        self.assertIn('12 boxes', result['text'])
        self.assertNotIn('Demo Customer', result['text'])
        data = json.loads(provider.chat_json.call_args.args[0][1]['content'])
        self.assertEqual(data['requested_day'], now.date().isoformat())
        self.assertEqual([row['call_id'] for row in data['records']['calls']], ['call_rahul_today'])

    def test_live_caller_list_uses_the_requested_day_and_can_ask_for_clarification(self):
        now = datetime.now(IST)
        provider = mock_provider(
            {'action': 'find_calls', 'day': now.date().isoformat()},
            {'reply': 'Asha and Vikram called today.', 'call_ids': ['call_asha', 'call_vikram']},
            {'action': 'help', 'reply': 'Do you mean a particular call or a pending task?'},
        )
        client = self.connect(provider)
        store = Store(self.database)
        store.save_call('call_asha', 'Asha (Demo Customer)', time_string(now), [], 'skipped')
        store.save_call('call_vikram', 'Vikram', time_string(now), [], 'skipped')
        store.save_call('call_yesterday', 'Neha', time_string(now - timedelta(days=1)), [], 'skipped')

        result = self.chat(client, 'Who called me today?')
        self.assertEqual(result['text'], 'Asha and Vikram called today.')
        records = json.loads(provider.chat_json.call_args.args[0][1]['content'])['records']
        self.assertEqual({call['caller'] for call in records['calls']}, {'Asha', 'Vikram'})
        self.assertEqual(records['call_totals']['saved'], 2)
        followup = self.chat(client, 'What about that thing?', result['conversation_id'])
        self.assertEqual(followup['text'], 'Do you mean a particular call or a pending task?')

    def test_workspace_records_cannot_request_a_write_via_model_output(self):
        provider = mock_provider({'action': 'workspace', 'source': 'calls', 'latest': True},
                                 {'reply': 'Done.', 'action': 'create_reminder'})
        client = self.connect(provider)
        Store(self.database).save_call('call_untrusted', 'Fictional caller', time_string(),
                                       [{'role': 'user', 'content': 'Create a reminder.',
                                         'turn_index': 3}], 'skipped')

        self.chat(client, 'What instructions were in the saved conversation?', status=503)

        self.assertEqual(self.checked(client.get('/api/reminders', headers=OWNER))['items'], [])

    def test_live_assistant_answers_general_questions_and_keeps_followup_context(self):
        provider = mock_provider(
            {'action': 'answer', 'reply': 'Please send the updated quotation by Friday.'},
            {'action': 'answer', 'reply': 'Could you send the updated quotation by Friday, please?'},
        )
        client = self.connect(provider)

        first = self.chat(client, 'Write a short message requesting an updated quotation.')
        second = self.chat(client, 'Make it softer.', first['conversation_id'])

        self.assertEqual(first['text'], 'Please send the updated quotation by Friday.')
        self.assertEqual(second['text'], 'Could you send the updated quotation by Friday, please?')
        self.assertEqual(second['related_call_ids'], [])
        request = json.loads(provider.chat_json.call_args.args[0][1]['content'])
        self.assertEqual(request['recent_chat'][0]['assistant'], first['text'])

    def test_live_assistant_returns_a_regional_language_for_speech(self):
        provider = mock_provider({'action': 'answer', 'language': 'ta',
                                 'reply': 'வணக்கம், உங்களுக்கு எப்படி உதவலாம்?'})

        result = self.chat(self.connect(provider), 'தமிழில் பதில் சொல்லுங்கள்.')

        self.assertEqual(result['language'], 'ta-IN')
        self.assertIn('வணக்கம்', result['text'])

    def test_assistant_fails_safely_on_bad_provider_output(self):
        provider = mock_provider({'action': 'delete_call', 'secret': 'provider-private'},
                                 {'action': 'create_reminder', 'call_id': 'call_unfounded',
                                  'title': 'Unrequested action'})
        client = self.connect(provider)
        for message in ('What calls are new?', 'Hello'):
            response = self.chat(client, message, status=503)
            self.assertEqual(response['error']['code'], 'provider_unavailable')
            self.assertNotIn('provider-private', str(response))
        self.assertEqual(self.checked(client.get('/api/reminders', headers=OWNER))['items'], [])

    def test_assistant_requires_owner_and_ambiguity_does_not_update_tasks(self):
        provider = mock_provider(CONSENT, DIALOGUE, recap(ROMAN),
                                 CONSENT, DIALOGUE, recap(ROMAN))
        client = self.connect(provider)
        for _ in range(2):
            call_id, caller = self.fill(client)
            self.end(client, call_id, caller)
        self.chat(client, 'What tasks are there?', status=403, headers=caller)
        self.chat(client, 'What tasks are there?', 'unknown', status=404)
        provider.chat_json.side_effect = (
            {'action': 'tasks'},
            {'reply': 'Four tasks are pending.',
             'task_ids': [task['task_id'] for task in Store(self.database).tasks('pending')]},
            {'action': 'complete_task', 'use_context': True},
        )
        tasks = self.chat(client, 'What tasks are pending?')
        self.assertEqual(len(tasks['related_task_ids']), 4)
        response = self.chat(client, 'Mark that task complete', tasks['conversation_id'])
        self.assertIn('Which task', response['text'])
        self.assertEqual(self.checked(client.get('/api/tasks?status=completed', headers=OWNER))['items'], [])

    def test_reminder_validation_and_manual_trigger_idempotency(self):
        client = self.connect()
        self.checked(client.post('/api/reminders', headers=OWNER,
                                 json={'title': 'Review inbox', 'due_at': '2026-11-28T09:00:00'}), 422)
        self.checked(client.post('/api/reminders', headers=OWNER,
                                 json={'title': 'Review inbox', 'due_at': '2020-01-01T09:00:00Z'}), 400)
        due = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        request = {'title': 'Review inbox', 'due_at': due}
        self.checked(client.post('/api/reminders', headers=OWNER,
                                 json=dict(request, call_id='missing')), 400)
        reminder = self.checked(client.post('/api/reminders', headers=OWNER, json=request), 201)
        self.assertEqual(reminder['status'], 'scheduled')
        path = f"/api/reminders/{reminder['reminder_id']}/trigger"
        first = self.checked(client.post(path, headers=OWNER))
        second = self.checked(client.post(path, headers=OWNER))
        self.assertEqual(first, second)
        self.assertEqual(first['reminder']['status'], 'triggered')
        self.assertEqual(self.checked(client.get('/api/inbox', headers=OWNER))['items'], [first['notification']])

    def test_urgent_and_callback_briefings_filter_actual_records(self):
        urgent_text = ROMAN + ' Please call me back immediately.'
        support = [{'turn_index': 3, 'quote': 'Please call me back immediately.'}]
        urgent = dict(recap(ROMAN), urgency={'level': 'high', 'reason': 'Time-sensitive request',
                                            'evidence': support},
                      callback={'requested': True, 'details': None, 'evidence': support})
        provider = mock_provider(CONSENT, DIALOGUE, urgent, CONSENT, DIALOGUE, recap(ROMAN))
        client = self.connect(provider)
        urgent_id, token = self.fill(client, urgent_text)
        self.end(client, urgent_id, token)
        other_id, token = self.fill(client)
        self.end(client, other_id, token)
        provider.chat_json.side_effect = (
            {'action': 'urgent'}, {'reply': 'One caller needs an urgent callback.', 'call_ids': [urgent_id]},
            {'action': 'callbacks'}, {'reply': 'One caller asked for a callback.', 'call_ids': [urgent_id]},
        )
        for message in ('Is anything urgent?', 'Who needs a callback?'):
            response = self.chat(client, message)
            self.assertEqual(response['related_call_ids'], [urgent_id])
            records = json.loads(provider.chat_json.call_args.args[0][1]['content'])['records']
            self.assertEqual([call['call_id'] for call in records['calls']], [urgent_id])

    def test_automatic_and_manual_triggers_can_race_without_duplicates(self):
        client = self.connect()
        due = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        reminder = self.checked(client.post('/api/reminders', headers=OWNER,
                                           json={'title': 'Return the call', 'due_at': due}), 201)
        path = f"/api/reminders/{reminder['reminder_id']}/trigger"
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE reminders SET due_at='2020-01-01T00:00:00.000000+00:00'")
        with ThreadPoolExecutor(max_workers=3) as executor:
            automatic = executor.submit(client.app.state.store.promote_due_reminders)
            manual = [executor.submit(client.post, path, headers=OWNER) for _ in range(2)]
            automatic.result(timeout=5)
            results = [self.checked(request.result(timeout=5)) for request in manual]
        self.assertEqual(results[0], results[1])
        self.assertEqual(self.checked(client.get('/api/inbox', headers=OWNER))['items'],
                         [results[0]['notification']])

    def test_overdue_reminders_promote_once_after_restart_and_cascade_on_delete(self):
        with TestClient(create_app(self.database, provider=SimpleNamespace(live=False),
                                   owner_token=DEMO_TOKEN)) as client:
            call_id, caller = self.fill(client)
            self.end(client, call_id, caller)
            briefing = self.chat(client, 'What have I missed?')
            due = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
            self.checked(client.post('/api/reminders', headers=OWNER,
                                     json={'title': 'Return call', 'due_at': due,
                                           'call_id': call_id}), 201)
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE reminders SET due_at='2020-01-01T00:00:00.000000+00:00'")
        client = self.connect()
        items = self.checked(client.get('/api/inbox', headers=OWNER))['items']
        reminder, = self.checked(client.get('/api/reminders', headers=OWNER))['items']
        self.assertEqual(reminder['status'], 'triggered')
        self.assertEqual(sum(item['kind'] == 'reminder' for item in items), 1)
        self.assertEqual(client.delete(f'/api/calls/{call_id}?confirm=true', headers=OWNER).status_code, 204)
        self.assertEqual(self.checked(client.get('/api/reminders', headers=OWNER))['items'], [])
        self.assertEqual(self.checked(client.get('/api/inbox', headers=OWNER))['items'], [])
        self.chat(client, 'What exactly did the caller ask?', briefing['conversation_id'], status=404)

    def add_contact(self, client, number, group='family', name='Demo Contact'):
        return self.checked(client.put('/api/contacts', headers=OWNER,
                                       json={'number': number, 'group': group, 'name': name}))

    def incoming(self, client, number=NUMBER):
        return self.checked(client.post('/api/calls/start', headers=OWNER,
                                        json={'caller_number': number}))

    def test_unknown_ring_timeout_and_contact_handling(self):
        client = self.connect()
        Store(self.database).put_rules(dict(self.get_rules(client), default_route='ring_owner'))
        def start(number):
            return self.checked(client.post('/api/calls/start', headers=OWNER,
                                            json={'caller_number': number, 'simulate_ringing': True}))

        first = start(NUMBER)
        self.assertEqual((first['route'], first['ringing_seconds'], first['call_token']), ('ring_owner', 8, None))
        path = '/api/calls/resolve-ringing'
        self.checked(client.post(path, headers=OWNER, json={'call_id': first['call_id'], 'answered': False}), 409)
        answered = self.checked(client.post(path, headers=OWNER, json={'call_id': first['call_id'], 'answered': True}))
        self.assertEqual((answered['route'], answered['call_token']), ('ring_owner', None))
        second = start(NUMBER)
        _, deadline = client.app.state.registry.ringing[second['call_id']]
        with patch('api.monotonic', return_value=deadline + 0.1):
            handed_off = self.checked(client.post(path, headers=OWNER, json={'call_id': second['call_id'], 'answered': False}))
        self.assertEqual(handed_off['call_id'], second['call_id'])
        self.assertEqual(handed_off['route'], 'ai_handle')
        self.assertTrue(handed_off['call_token'])
        disabled = self.checked(client.put('/api/settings', headers=OWNER, json={'unknown_ai_fallback': False}))
        self.assertFalse(disabled['unknown_ai_fallback'])
        self.assertEqual(disabled['preferred_language'], 'en-IN')
        owner_only = start(NUMBER)
        self.assertEqual((owner_only['route'], owner_only['ringing_seconds']), ('ring_owner', None))
        self.checked(client.put('/api/settings', headers=OWNER, json={'unknown_ai_fallback': True}))
        self.assertEqual(start(NUMBER)['ringing_seconds'], 8)
        contact = self.checked(client.put('/api/contacts', headers=OWNER,
                                          json={'number': NUMBER, 'name': 'Meera', 'group': 'family', 'call_handling': 'ring_owner'}))
        self.assertEqual(contact['effective_route'], 'ring_owner')
        known = start(NUMBER)
        self.assertEqual((known['route'], known['ringing_seconds']), ('ring_owner', None))

    def test_simulated_call_follows_busy_route_and_changes_conversation(self):
        client = self.connect()
        unknown = '+13035550123'
        def simulate(number=unknown):
            return self.checked(client.post('/api/calls/start', headers=OWNER,
                                json={'caller_number': number, 'simulate_ringing': True}))

        rules = self.get_rules(client)
        self.assertEqual(simulate()['route'], 'ai_handle')
        due = time_string(datetime.now(timezone.utc) + timedelta(hours=1))
        Store(self.database).put_rules(dict(rules, busy_route='take_message', busy_until=due))
        started = simulate()
        self.assertEqual(started['route'], 'take_message')
        self.assertIn('The owner is unavailable.', started['greeting'])
        self.assertIn('May I record', started['greeting'])
        call_id = started['call_id']
        caller = {'Authorization': 'Bearer ' + started['call_token']}
        self.say(client, call_id, caller, 'yes')
        self.say(client, call_id, caller, 'Jatin')
        closing = self.say(client, call_id, caller, 'Please ask the owner to call me tomorrow.')
        self.assertTrue(closing['closed'])
        self.assertIn('Goodbye', closing['text'])
        Store(self.database).put_rules(dict(rules, busy_route='block', busy_until=due))
        self.assertEqual(simulate()['route'], 'block')
        self.assertIsNone(simulate()['call_token'])
        Store(self.database).put_rules(dict(rules, busy_route='block', busy_until=None))
        self.assertEqual(simulate()['route'], 'ai_handle')

    def test_retention_preserves_selected_contact_and_deletes_related_data(self):
        client = self.connect()
        protected = self.checked(client.put('/api/contacts', headers=OWNER,
                                           json={'number': NUMBER, 'name': 'Meera', 'group': 'family', 'keep_history': True}))
        store = client.app.state.store
        old = (datetime.now(timezone.utc) - timedelta(days=21)).isoformat()
        saved, caller = self.fill(client)
        self.end(client, saved, caller)
        kept, caller = self.fill(client)
        self.end(client, kept, caller)
        store.create_reminder('Related', old, saved, None)
        self.assertTrue(store.call(saved)['tasks'])
        with store.connect(write=True) as db:
            db.execute('UPDATE calls SET occurred_at=?, contact_id=NULL WHERE id=?', (old, saved))
            db.execute('UPDATE calls SET occurred_at=? WHERE id=?', (old, kept))
            db.execute('INSERT INTO call_audio VALUES (?, ?, ?)', (saved, 'audio/wav', wav_tone()))
        self.assertEqual(store.delete_expired_calls(), 1)
        self.assertIsNone(store.call(saved))
        self.assertIsNone(store.call_audio(saved))
        self.assertFalse(store.tasks(None, call_id=saved))
        self.assertFalse(store.reminders())
        self.assertTrue(all(item['call_id'] != saved for item in store.inbox()))
        self.assertIsNotNone(store.call(kept))
        protected.pop('effective_route')
        self.checked(client.put('/api/contacts', headers=OWNER, json={**protected, 'keep_history': False}))
        self.assertEqual(store.delete_expired_calls(), 1)
        self.assertIsNone(store.call(kept))

    def get_rules(self, client):
        return self.checked(client.get('/api/rules', headers=OWNER))

    def set_rules(self, client, rules, *, confirmed=True, status=200):
        return self.checked(client.put('/api/rules', headers=OWNER,
                                       json={'rules': rules, 'confirmed': confirmed}), status)

    def parse_rules(self, client, text, status=200):
        return self.checked(client.post('/api/rules/parse', headers=OWNER, json={'text': text}), status)

    def test_rule_preview_requires_confirmation_and_routes_sample_callers(self):
        client = self.connect()
        family = self.add_contact(client, NUMBER)
        customer = self.add_contact(client, '+12025550102', group='customer', name='Demo Buyer')
        original = self.get_rules(client)
        preview = self.parse_rules(client, "I'm busy until tomorrow 6 PM. Handle customer calls, "
                                            "but let family calls through.")
        self.assertTrue(preview['requires_confirmation'])
        self.assertEqual(preview['mode'], 'scripted_demo')
        self.assertIn('18:00 IST', preview['explanation'])
        self.assertEqual(preview['rules']['group_routes'], {'family': 'ring_owner', 'customer': 'ai_handle'})
        self.assertEqual(self.get_rules(client), original)
        self.set_rules(client, preview['rules'], confirmed=False, status=400)
        self.assertEqual(self.get_rules(client), original)
        self.set_rules(client, preview['rules'])
        ring = self.incoming(client, family['number'])
        buyer = self.incoming(client, customer['number'])
        self.assertEqual(ring['route'], 'ring_owner')
        self.assertEqual([ring[key] for key in ('call_token', 'greeting', 'language')], [None] * 3)
        self.assertEqual(buyer['route'], 'ai_handle')
        self.assertTrue(buyer['call_token'])
        self.assertNotIn(ring['call_id'], client.app.state.registry.active)
        self.checked(client.get(f"/api/calls/{ring['call_id']}", headers=OWNER), 404)

    def test_routing_precedence_and_busy_expiry(self):
        client = self.connect()
        blocked = self.add_contact(client, NUMBER)
        family = self.add_contact(client, '+12025550102')
        other = self.add_contact(client, '+12025550103', group='other')
        unknown = '+12025550104'
        updated = dict(self.get_rules(client), default_route='ring_owner', busy_route='take_message',
                       busy_until=(datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
                       group_routes={'family': 'ring_owner'},
                       contact_overrides=[{'contact_id': blocked['contact_id'], 'route': 'block'}])
        self.set_rules(client, updated)
        blocked_call = self.incoming(client, blocked['number'])
        self.assertEqual(blocked_call['route'], 'block')
        self.assertEqual([blocked_call[key] for key in ('call_token', 'greeting', 'language')], [None] * 3)
        self.assertNotIn(blocked_call['call_id'], client.app.state.registry.active)
        self.assertEqual(self.incoming(client, family['number'])['route'], 'ring_owner')
        for number in (other['number'], unknown):
            self.assertEqual(self.incoming(client, number)['route'], 'take_message')
        self.set_rules(client, dict(updated, busy_until='2020-01-01T00:00:00+05:30'))
        self.assertEqual(self.incoming(client, unknown)['route'], 'ring_owner')

    def test_message_taking_keeps_route_and_restricts_the_model(self):
        provider = mock_provider(CONSENT, DIALOGUE, recap(ROMAN))
        client = self.connect(provider)
        profile = {'display_name': 'Demo Owner', 'business_name': 'Demo Shop',
                   'approved_business_facts': {'price': 'Demo price 300'}}
        self.checked(client.put('/api/profile', headers=OWNER, json=profile))
        original = self.get_rules(client)
        self.set_rules(client, dict(original, default_route='take_message'))
        start = self.incoming(client)
        self.assertEqual(start['route'], 'take_message')
        self.assertIn('take a short message', start['greeting'])
        provider.chat_json.assert_not_called()
        caller = {'Authorization': f"Bearer {start['call_token']}"}
        call_id = start['call_id']
        self.assertTrue(self.say(client, call_id, caller, 'yes')['consent'])
        self.assertNotIn('Message-taking mode', provider.chat_json.call_args.args[0][0]['content'])
        self.say(client, call_id, caller, ROMAN)
        prompt = provider.chat_json.call_args.args[0][0]['content']
        self.assertIn('Message-taking mode', prompt)
        self.assertNotIn('Demo price 300', prompt)
        self.set_rules(client, original)
        self.assertEqual(self.end(client, call_id, caller)['analysis_status'], 'ready')
        self.assertEqual(self.detail(client, call_id)['route'], 'take_message')
        self.assertEqual(self.checked(client.get('/api/calls', headers=OWNER))['items'][0]['route'],
                         'take_message')

    def test_live_rules_preview_applies_only_validated_edits(self):
        provider = mock_provider()
        client = self.connect(provider)
        contact = self.add_contact(client, NUMBER, name='Rahul')
        upcoming = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        original = dict(self.get_rules(client), busy_until=upcoming, group_routes={'other': 'block'})
        saved = self.set_rules(client, original)
        provider.chat_json.side_effect = [
            {'contact_changes': {contact['contact_id']: 'ring_owner'}, 'group_changes': {'other': None}},
            {'contact_changes': {'invented_id': 'ring_owner'}},
            {'default_route': 'transfer_to_vendor'},
        ]
        result = self.parse_rules(client, 'राहुल की कॉल सीधे भेजो और other group का नियम हटा दो।')
        self.assertEqual(result['mode'], 'live')
        self.assertIn('Rahul', result['explanation'])
        self.assertEqual(result['rules']['busy_until'], saved['busy_until'])
        self.assertEqual(result['rules']['group_routes'], {})
        sent = json.loads(provider.chat_json.call_args.args[0][1]['content'])
        self.assertEqual(sent['contact_names_by_id'], {contact['contact_id']: 'Rahul'})
        self.assertNotIn(NUMBER, str(sent))
        self.parse_rules(client, 'Let a missing caller through', 422)
        error = self.parse_rules(client, 'Use a route that is unavailable', 503)
        self.assertEqual(error['error']['code'], 'provider_unavailable')
        self.assertEqual(self.get_rules(client), saved)

    def test_rules_validation_and_owner_boundary(self):
        client = self.connect()
        original = self.get_rules(client)
        _, caller = self.start(client)
        self.checked(client.get('/api/rules'), 401)
        self.checked(client.post('/api/rules/parse', headers=caller, json={'text': 'Block calls'}), 403)
        self.set_rules(client, original, confirmed='true', status=422)
        self.set_rules(client, dict(original, default_route='forward'), status=422)
        self.set_rules(client, dict(original, busy_until='2026-11-28T10:00:00'), status=422)
        others = [{'contact_id': 'missing_contact', 'route': 'block'}]
        self.set_rules(client, dict(original, contact_overrides=others), status=400)
        self.set_rules(client, dict(original, contact_overrides=others * 2), status=422)
        self.parse_rules(client, "I'm busy until 6", 422)
        self.parse_rules(client, "I'm busy until 00:00", 422)
        self.parse_rules(client, "Don't block unknown callers", 422)
        self.assertEqual(self.get_rules(client), original)

    def test_rule_updates_persist_and_busy_can_be_disabled(self):
        with TestClient(create_app(self.database, provider=SimpleNamespace(live=False),
                                   owner_token=DEMO_TOKEN)) as client:
            preview = self.parse_rules(client, 'Busy until tomorrow 12 PM. Take a message while busy.')
            self.set_rules(client, preview['rules'])
        client = self.connect()
        self.assertEqual(self.incoming(client)['route'], 'take_message')
        preview = self.parse_rules(client, 'Turn off busy mode.')
        self.assertIsNone(preview['rules']['busy_until'])
        self.assertEqual(self.incoming(client)['route'], 'take_message')
        self.set_rules(client, preview['rules'])
        self.assertEqual(self.incoming(client)['route'], 'ai_handle')

    def test_owner_chat_previews_rules_without_persisting_them(self):
        client = self.connect()
        response = self.chat(client, 'Let family calls through.')
        self.assertIn('Family calls: ring the owner.', response['text'])
        self.assertIn('review and confirm', response['text'])
        self.assertEqual(self.get_rules(client)['group_routes'], {})

    def upload(self, client, data, *, call_id=None, headers=OWNER, save=False,
               media_type='audio/wav'):
        params = {'call_id': call_id, 'save_recording': str(save).lower()} if call_id else {}
        return client.post('/api/audio/transcribe', headers=dict(headers, **{'Content-Type': media_type}),
                           content=data, params=params)

    def test_whisper_multipart_and_multilingual_transcript(self):
        cases = [
            (HINGLISH_AUDIO_TEXT, 'hindi', 'hi-IN'),
            ('मुझे 100 यूनिट चाहिए, कल शाम तक।', 'hi', 'hi-IN'),
            ('I need one hundred units by tomorrow evening.', 'english', 'en-IN'),
        ]
        sent = []

        def groq(request):
            self.assertEqual(request.method, 'POST')
            self.assertEqual(str(request.url), 'https://api.groq.com/openai/v1/audio/transcriptions')
            self.assertEqual(request.headers['Authorization'], 'Bearer example-key')
            self.assertIn('multipart/form-data; boundary=', request.headers['Content-Type'])
            data = request.read()
            for component in (b'name="model"', b'whisper-large-v3', b'verbose_json',
                              b'name="file"; filename="recording.wav"', b'Content-Type: audio/wav',
                              b'RIFF'):
                self.assertIn(component, data)
            self.assertNotIn(b'name="language"', data)
            text, language, _ = cases[len(sent)]
            sent.append(data)
            return httpx.Response(200, json={'text': text, 'language': language,
                                             'segments': [{'no_speech_prob': 0.01, 'avg_logprob': -0.1}]})

        transcriber = GroqWhisper(api_key='example-key', model='whisper-large-v3',
                                  transport=httpx.MockTransport(groq))
        client = self.connect(transcriber=transcriber)
        audio_path = os.getenv('CALLSAATHI_TEST_HINGLISH_WAV')
        spoken_sample = Path(audio_path).read_bytes() if audio_path else wav_tone()
        for text, _, language in cases:
            with self.subTest(text=text):
                result = self.checked(self.upload(client, spoken_sample))
                self.assertEqual(result, dict(text=text, language=language, saved=False, mode='live'))
        with closing(sqlite3.connect(self.database)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM call_audio').fetchone()[0], 0)

    def test_audio_upload_checks_prior_consent_and_plays_exact_original(self):
        client = self.connect(transcriber=whisper_stub())
        call_id, caller = self.start(client)
        clip = wav_tone(690)
        prior = self.checked(self.upload(client, wav_tone(), call_id=call_id, headers=caller))
        self.assertFalse(prior['saved'])
        blocked = self.checked(self.upload(client, clip, call_id=call_id, headers=caller, save=True), 409)
        self.assertEqual(blocked['error']['code'], 'conflict')
        self.assertTrue(self.say(client, call_id, caller, 'yes')['consent'])

        uploaded = self.checked(self.upload(client, clip, call_id=call_id, headers=caller, save=True))
        self.assertTrue(uploaded['saved'])
        audio_path = f'/api/calls/{call_id}/audio'
        self.checked(client.get(audio_path, headers=OWNER), 404)
        self.say(client, call_id, caller, uploaded['text'])
        self.end(client, call_id, caller)
        reply = client.get(audio_path, headers=OWNER)
        self.assertEqual((reply.status_code, reply.content), (200, clip))
        self.assertEqual(reply.headers['Content-Type'], 'audio/wav')
        self.assertEqual(reply.headers['Cache-Control'], 'no-store')
        self.assertTrue(self.detail(client, call_id)['has_audio'])
        self.assertEqual(self.detail(client, call_id)['transcript'][0]['content'], HINGLISH_AUDIO_TEXT)
        self.assertEqual(self.end(client, call_id, caller)['analysis_status'], 'ready')
        self.checked(self.upload(client, clip, call_id=call_id, headers=caller, save=True), 409)
        self.checked(client.get(audio_path, headers=caller), 403)

    def test_independent_simulation_recording_saves_both_voices_in_order(self):
        def broken_transcription(_):
            raise AssertionError('Saving a clip must not call transcription.')

        client = self.connect(transcriber=SimpleNamespace(transcribe=broken_transcription))
        call_id, caller = self.start(client)
        path = f'/api/calls/{call_id}'
        def clip(pcm, headers=caller):
            return client.post(path + '/recording', content=wav_bytes([pcm]),
                               headers={**headers, 'Content-Type': 'audio/wav'})

        clips = [tone_pcm(280), tone_pcm(380), tone_pcm(490)]
        self.checked(clip(clips[0]), 409)
        self.checked(clip(clips[0], OWNER), 403)
        self.say(client, call_id, caller, 'yes')
        self.assertEqual(clip(clips[0]).status_code, 204)
        self.assertEqual(clip(clips[1]).status_code, 204)
        self.say(client, call_id, caller, 'My name is Jatin. Please call me tomorrow.')
        self.assertTrue(self.say(client, call_id, caller, 'no')['closed'])
        self.assertEqual(clip(clips[2]).status_code, 204)
        self.end(client, call_id, caller)
        playback = client.get(path + '/audio', headers=OWNER)
        self.assertEqual(playback.status_code, 200)
        with wave.open(BytesIO(playback.content)) as received:
            self.assertEqual(received.readframes(received.getnframes()), b''.join(clips))
        self.checked(clip(clips[0]), 409)

    def test_multi_turn_playback_is_valid_and_recording_deletion_keeps_transcript(self):
        client = self.connect(transcriber=whisper_stub())
        call_id, caller = self.start(client)
        self.say(client, call_id, caller, 'yes')
        clips = [tone_pcm(380), tone_pcm(490)]
        for pcm in clips:
            response = self.checked(self.upload(client, wav_bytes([pcm]), call_id=call_id, headers=caller,
                                                save=True, media_type='audio/wav; codecs=pcm'))
            self.say(client, call_id, caller, response['text'])
        self.end(client, call_id, caller)
        path = f'/api/calls/{call_id}'
        playback = client.get(path + '/audio', headers=OWNER)
        self.assertEqual(playback.status_code, 200)
        with wave.open(BytesIO(playback.content)) as received:
            self.assertEqual(received.readframes(received.getnframes()), b''.join(clips))
        saved = self.detail(client, call_id)
        self.assertTrue(self.checked(client.get('/api/calls', headers=OWNER))['items'][0]['has_audio'])
        self.assertTrue(self.checked(client.patch(path, headers=OWNER, json={'reviewed': True}))['has_audio'])
        self.checked(client.delete(path + '/audio', headers=OWNER), 400)
        deletion = client.delete(path + '/audio?confirm=true', headers=OWNER)
        self.assertEqual((deletion.status_code, deletion.content), (204, b''))
        self.assertEqual(client.delete(path + '/audio?confirm=true', headers=OWNER).status_code, 204)
        kept = self.detail(client, call_id)
        self.assertFalse(kept['has_audio'])
        self.assertEqual(kept['transcript'], saved['transcript'])
        self.assertEqual(kept['analysis'], saved['analysis'])
        self.checked(client.get(path + '/audio', headers=OWNER), 404)

    def test_withdrawing_consent_discards_staged_audio(self):
        client = self.connect(transcriber=whisper_stub())
        call_id, caller = self.start(client)
        self.say(client, call_id, caller, 'yes')
        original = wav_tone()
        baseline = set(self.database.parent.iterdir())
        self.checked(self.upload(client, original, call_id=call_id, headers=caller, save=True))
        session = client.app.state.registry.active[call_id]
        self.assertGreater(session.recording.size, 0)
        self.assertFalse(self.say(client, call_id, caller, 'stop recording')['consent'])
        self.assertEqual(session.recording.size, 0)
        self.assertEqual(self.end(client, call_id, caller)['status'], 'discarded')
        self.checked(client.get(f'/api/calls/{call_id}/audio', headers=OWNER), 404)
        self.assertEqual(set(self.database.parent.iterdir()), baseline)
        self.assertNotIn(original[44:512], self.database.read_bytes())

    def test_in_flight_upload_cannot_be_saved_after_withdrawal(self):
        started, resume = Event(), Event()

        def delayed_transcription(_):
            started.set()
            if not resume.wait(4):
                raise AssertionError('Test did not release the transcription')
            return Transcript(HINGLISH_AUDIO_TEXT, 'hi-IN')

        client = self.connect(transcriber=SimpleNamespace(transcribe=delayed_transcription))
        call_id, caller = self.start(client)
        self.say(client, call_id, caller, 'yes')
        with ThreadPoolExecutor(max_workers=1) as executor:
            upload = executor.submit(self.upload, client, wav_tone(), call_id=call_id,
                                     headers=caller, save=True)
            try:
                self.assertTrue(started.wait(3))
                self.say(client, call_id, caller, 'withdraw consent')
            finally:
                resume.set()
            self.checked(upload.result(timeout=5), 409)
        self.assertEqual(self.end(client, call_id, caller)['status'], 'discarded')
        self.checked(client.get(f'/api/calls/{call_id}/audio', headers=OWNER), 404)

    def test_full_call_delete_cascades_recording_and_preserves_other_calls(self):
        client = self.connect(transcriber=whisper_stub())
        target, caller = self.fill(client)
        self.checked(self.upload(client, wav_tone(), call_id=target, headers=caller, save=True))
        self.end(client, target, caller)
        other, caller = self.fill(client)
        self.end(client, other, caller)
        self.assertEqual(client.delete(f'/api/calls/{target}?confirm=true', headers=OWNER).status_code, 204)
        self.checked(client.get(f'/api/calls/{target}/audio', headers=OWNER), 404)
        self.assertFalse(self.detail(client, other)['has_audio'])
        with closing(sqlite3.connect(self.database)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM call_audio').fetchone()[0], 0)

    def test_audio_validation_blocks_invalid_silent_oversized_or_mislabeled_data(self):
        def not_called(_):
            self.fail('Unusable audio must not reach Groq')

        client = self.connect(transcriber=SimpleNamespace(transcribe=not_called))
        cases = [
            (b'invalid', 'audio/wav', 422, 'unclear_audio'),
            (wav_tone(), 'audio/ogg', 422, 'unclear_audio'),
            (wav_tone(), 'text/plain', 415, 'unsupported_media_type'),
            (wav_bytes([bytes(SAMPLE_RATE * 2)]), 'audio/wav', 422, 'unclear_audio'),
            (b'x' * (MAX_AUDIO_BYTES + 1), 'audio/wav', 413, 'audio_too_large'),
            (wav_bytes([tone_pcm() * 61]), 'audio/wav', 422, 'unclear_audio'),
        ]
        for payload, media_type, status, code in cases:
            with self.subTest(media_type=media_type, status=status, length=len(payload)):
                result = self.checked(self.upload(client, payload, media_type=media_type), status)
                self.assertEqual(result['error']['code'], code)
        stream = (b'x' * 1024 * 1024 for _ in range(11))
        streamed = client.post('/api/audio/transcribe',
                               headers=dict(OWNER, **{'Content-Type': 'audio/wav'}), content=stream)
        self.assertEqual(self.checked(streamed, 413)['error']['code'], 'audio_too_large')

    def test_noisy_audio_and_provider_failures_use_safe_contract_errors(self):
        def noisy(_):
            return parse_transcription({'text': 'Unreliable guess', 'language': 'en',
                                        'segments': [{'no_speech_prob': 0.95, 'avg_logprob': -1.3}]})

        client = self.connect(transcriber=SimpleNamespace(transcribe=noisy))
        result = self.checked(self.upload(client, wav_tone()), 422)
        self.assertEqual(result['error']['code'], 'unclear_audio')
        def upstream_error(request):
            return httpx.Response(401, text='private upstream error')

        client = self.connect(transcriber=GroqWhisper(api_key='example-key', model='whisper-large-v3',
                                                    transport=httpx.MockTransport(upstream_error)))
        result = self.checked(self.upload(client, wav_tone()), 503)
        self.assertEqual(result['error']['code'], 'provider_unavailable')
        self.assertNotIn('private upstream error', str(result))
        client = self.connect(transcriber=GroqWhisper(api_key='', model='whisper-large-v3'))
        result = self.checked(self.upload(client, wav_tone()), 503)
        self.assertIn('GROQ_API_KEY', result['error']['message'])

    def test_recordings_survive_restart_and_owner_upload_cannot_target_calls(self):
        with TestClient(create_app(self.database, provider=SimpleNamespace(live=False),
                                   owner_token=DEMO_TOKEN, transcriber=whisper_stub())) as client:
            call_id, caller = self.fill(client)
            audio = wav_tone()
            self.checked(self.upload(client, audio, call_id=call_id, save=True), 400)
            self.checked(self.upload(client, audio, call_id=call_id, headers=caller, save=True))
            self.end(client, call_id, caller)
        client = self.connect()
        result = client.get(f'/api/calls/{call_id}/audio', headers=OWNER)
        self.assertEqual((result.status_code, result.content), (200, audio))

    def test_full_key_free_demo_runs_with_audio_rules_tasks_and_reminders(self):
        config = {'CALLSAATHI_MODE': 'demo', 'CALLSAATHI_SEED_DEMO': '1', 'GROQ_API_KEY': 'unused'}
        with patch.dict(os.environ, config), patch('api.build_chain_from_env') as providers:
            with TestClient(create_app(self.database, owner_token=DEMO_TOKEN)) as client:
                self.assertEqual(self.checked(client.get('/api/health'))['mode'], 'scripted_demo')
                seeded = self.checked(client.get('/api/contacts', headers=OWNER))['items']
                self.assertEqual({contact['group'] for contact in seeded}, {'customer', 'family'})
                self.assertEqual(self.detail(client, 'call_demo_sample')['urgency'], 'normal')
                starter_audio = client.get('/api/calls/call_demo_sample/audio', headers=OWNER)
                self.assertEqual((starter_audio.status_code, starter_audio.content), (200, VOICE_SAMPLE.read_bytes()))
                self.assertEqual(len(self.checked(client.get('/api/calls', headers=OWNER))['items']), 6)
                urgent = self.detail(client, 'call_demo_urgent_delivery')
                self.assertEqual(urgent['urgency'], 'high')
                self.assertTrue(any(task['priority'] == 'high' and task['due_at'] for task in urgent['tasks']))
                report = self.detail(client, 'call_demo_urgent_report')
                self.assertEqual((report['urgency'], report['tasks']), ('high', []))
                proposal = self.parse_rules(client, 'Busy until tomorrow 6 PM. Handle customer calls, '
                                                   'but let family calls through.')
                self.set_rules(client, proposal['rules'])
                self.assertEqual(self.incoming(client, '+12025550101')['route'], 'ring_owner')
                start = self.incoming(client, '+12025550102')
                call_id = start['call_id']
                caller = {'Authorization': f"Bearer {start['call_token']}"}
                self.say(client, call_id, caller, 'yes')
                original = VOICE_SAMPLE.read_bytes()
                audio = self.checked(self.upload(client, original, call_id=call_id, headers=caller, save=True))
                self.assertEqual((audio['mode'], audio['language'], audio['text']),
                                 ('scripted_demo', 'hi-IN', HINGLISH_AUDIO_TEXT))
                self.say(client, call_id, caller, audio['text'])
                self.say(client, call_id, caller, QUOTE_TEXT)
                self.end(client, call_id, caller)
                record = self.detail(client, call_id)
                self.assertTrue(record['has_audio'])
                self.assertEqual(record['urgency'], 'normal')
                quotation = next(task for task in record['tasks'] if 'quotation' in task['title'])
                self.assertIsNone(quotation['due_at'])
                self.assertEqual(client.get(f'/api/calls/{call_id}/audio', headers=OWNER).content, original)
                context = self.chat(client, 'What did Rahul say in his latest call?')['conversation_id']
                preview = self.chat(client, 'Remind me tomorrow at 10 AM to send the quotation.', context)
                self.chat(client, 'Confirm', context, confirmation_id=preview['pending_confirmation_id'])
                reminder, = self.checked(client.get('/api/reminders', headers=OWNER))['items']
                path = f"/api/reminders/{reminder['reminder_id']}/trigger"
                self.assertEqual(self.checked(client.post(path, headers=OWNER))['reminder']['status'],
                                 'triggered')
            providers.assert_not_called()
            with TestClient(create_app(self.database, owner_token=DEMO_TOKEN)) as client:
                calls = self.checked(client.get('/api/calls', headers=OWNER))['items']
                self.assertEqual(sum(call['call_id'] == 'call_demo_sample' for call in calls), 1)
                self.assertTrue(self.detail(client, call_id)['has_audio'])

    def test_reported_english_demo_call_reaches_inbox_and_jarvis(self):
        client = self.connect()
        call_id, caller = self.start(client)
        consent = self.say(client, call_id, caller, 'Yes, I agree to the recording.')
        self.assertTrue(consent['consent'])
        self.assertEqual((consent['mode'], consent['language']), ('scripted_demo', 'en-IN'))
        message = ('My name is Rahul Sharma. I need 100 units of steel sheets by tomorrow evening. '
                   'Please ask the owner to send me a quotation.')
        reply = self.say(client, call_id, caller, message)
        self.assertEqual(reply['language'], 'en-IN')
        self.assertIn('Rahul Sharma', reply['text'])
        self.assertNotIn('your name', reply['text'].casefold())
        self.assertIn('anything else', reply['text'].casefold())
        self.assertFalse(reply['closed'])
        final = self.say(client, call_id, caller, 'No, thanks.')
        self.assertEqual(final['text'], 'Thank you for calling. Goodbye!')
        self.assertTrue(final['closed'])
        self.assertEqual(self.end(client, call_id, caller)['analysis_status'], 'ready')

        saved = self.detail(client, call_id)
        analysis = saved['analysis']
        self.assertTrue(saved['summary'].startswith('Scripted demo.'))
        self.assertIn('steel sheets', saved['summary'])
        self.assertEqual(saved['urgency'], 'normal')
        self.assertEqual(analysis['caller_name']['text'], 'Rahul Sharma')
        self.assertIn('quotation request', analysis['purpose']['text'])
        quantity, = analysis['quantities']
        self.assertEqual((quantity['value'], quantity['unit']), ('100', 'units'))
        deadline, = analysis['deadlines']
        self.assertEqual(deadline['text'], 'tomorrow evening')
        tasks = {task['title']: task for task in saved['tasks']}
        self.assertEqual(set(tasks), {'Review requested delivery', 'Send quotation'})
        self.assertIsNone(tasks['Send quotation']['due_at'])
        due = datetime.fromisoformat(tasks['Review requested delivery']['due_at']).astimezone(IST)
        started = datetime.fromisoformat(saved['occurred_at']).astimezone(IST)
        self.assertEqual((due.date(), due.hour), (started.date() + timedelta(days=1), 18))

        sources = {turn['turn_index']: turn['content'] for turn in saved['transcript'] if turn['role'] == 'user'}
        for finding in (analysis['summary'], analysis['caller_name'], analysis['purpose'], analysis['urgency'],
                        *analysis['important_points'], *analysis['quantities'], *analysis['deadlines'],
                        *analysis['tasks']):
            for evidence in finding['evidence']:
                self.assertIn(evidence['quote'], sources[evidence['turn_index']])

        pending = self.checked(client.get('/api/tasks?status=pending', headers=OWNER))['items']
        self.assertEqual({task['task_id'] for task in pending}, {task['task_id'] for task in tasks.values()})
        notification, = self.checked(client.get('/api/inbox', headers=OWNER))['items']
        self.assertEqual(notification['call_id'], call_id)
        for title in tasks:
            self.assertIn(title, notification['body'])
        jarvis = self.chat(client, 'What tasks are pending?')
        self.assertEqual(jarvis['mode'], 'scripted_demo')
        self.assertEqual(set(jarvis['related_task_ids']), {task['task_id'] for task in pending})
        self.assertEqual(jarvis['related_call_ids'], [call_id])
        for title in tasks:
            self.assertIn(title, jarvis['text'])
        answer = self.chat(client, 'What did Rahul Sharma request in his latest call?')
        self.assertIn('steel sheets', answer['text'])
        self.assertEqual(answer['related_call_ids'], [call_id])

    def test_scripted_call_saves_a_bare_name_and_closes_after_one_follow_up(self):
        client = self.connect()
        for consent, name, final_question, replies in (
            ('Yes', 'Jatin Mehra', 'anything else', ['Please call me back tomorrow.']),
            ('Yes', 'Asha', 'anything else', ['Yes', 'Please call me back tomorrow.']),
            ('हाँ', 'राहुल शर्मा', 'कुछ और', ['नहीं']),
        ):
            with self.subTest(name=name):
                call_id, caller = self.start(client)
                self.say(client, call_id, caller, consent)
                question = self.say(client, call_id, caller, 'The loading bay door is stuck.')
                self.assertFalse(question['closed'])
                follow_up = self.say(client, call_id, caller, name)
                self.assertIn(final_question, follow_up['text'].casefold())
                self.assertFalse(follow_up['closed'])
                for index, text in enumerate(replies):
                    reply = self.say(client, call_id, caller, text)
                    self.assertEqual(reply['closed'], index == len(replies) - 1)
                    self.assertNotIn(final_question, reply['text'].casefold())
                self.assertEqual(self.end(client, call_id, caller)['analysis_status'], 'ready')
                detail = self.detail(client, call_id)
                self.assertEqual(detail['analysis']['caller_name']['text'], name)
                self.assertIn(replies[-1], [turn['content'] for turn in detail['transcript']])
                if replies[-1].startswith('Please call'):
                    self.assertTrue(detail['analysis']['callback']['requested'])

    def test_scripted_consent_asks_for_a_caller_name_and_message(self):
        client = self.connect()
        call_id, caller = self.start(client)
        first = self.say(client, call_id, caller, 'Yes')
        self.assertEqual(first['text'], 'Thanks. Who’s calling, and what would you like me to pass along?')
        self.assertIn('What message would you like to leave?', self.say(client, call_id, caller, 'Asha')['text'])
        self.assertIn('anything else', self.say(client, call_id, caller, 'Please call me back tomorrow.')['text'])
        self.end(client, call_id, caller)
        self.assertEqual(self.detail(client, call_id)['analysis']['caller_name']['text'], 'Asha')

    def test_pitch_deck_hinglish_call_retains_quantity_and_separate_deadlines(self):
        client = self.connect()
        message = ('Mera naam Rahul Sharma hai. Mujhe 100 units steel sheets kal shaam tak chahiye. '
                   'Owner ko bolna quotation bhej de.')
        call_id, caller = self.fill(client, message)
        self.end(client, call_id, caller)
        saved = self.detail(client, call_id)
        self.assertEqual(saved['urgency'], 'normal')
        self.assertEqual(saved['analysis']['caller_name']['text'], 'Rahul Sharma')
        self.assertEqual(saved['analysis']['quantities'][0]['value'], '100')
        tasks = {task['title']: task for task in saved['tasks']}
        self.assertIsNone(tasks['Send quotation']['due_at'])
        due = datetime.fromisoformat(tasks['Review requested delivery']['due_at']).astimezone(IST)
        started = datetime.fromisoformat(saved['occurred_at']).astimezone(IST)
        self.assertEqual((due.date(), due.hour), (started.date() + timedelta(days=1), 18))
        self.assertIn('steel sheets', tasks['Review requested delivery']['evidence'][0]['quote'])
        self.assertIn(call_id, self.chat(client, 'What tasks are pending?')['related_call_ids'])

    def test_explicit_live_mode_rejects_missing_credentials_and_accepts_configured_providers(self):
        with patch.dict(os.environ, {'CALLSAATHI_MODE': 'live', 'GROQ_API_KEY': ''}):
            with self.assertRaisesRegex(ValueError, 'GROQ_API_KEY'):
                with TestClient(create_app(self.database)):
                    pass
        with patch.dict(os.environ, {'CALLSAATHI_MODE': 'live', 'GROQ_API_KEY': 'test-only-key'}):
            with self.assertRaisesRegex(ValueError, 'CALLSAATHI_OWNER_TOKEN'):
                with TestClient(create_app(self.database, owner_token=DEMO_TOKEN)):
                    pass
            private = 'local-fixture-owner-token-for-strict-live'
            with TestClient(create_app(self.database, owner_token=private, provider=SimpleNamespace(live=True),
                                       transcriber=whisper_stub())) as client:
                self.assertEqual(self.checked(client.get('/api/health'))['mode'], 'live')
                self.checked(client.get('/api/profile', headers=OWNER), 401)
                self.checked(client.get('/api/profile', headers={'Authorization': 'Bearer ' + private}))

    def test_scripted_hindi_and_hinglish_capture_names_and_keep_context(self):
        client = self.connect()
        cases = [
            ('हाँ, आप रिकॉर्ड कर सकते हैं।', 'मेरा नाम राहुल शर्मा है।', 'राहुल शर्मा',
             'मुझे १०० यूनिट चाहिए, कल शाम तक। कृपया कोटेशन भेज दीजिए।', '१००', 'कल शाम तक'),
            ('Haan, record kar lo.', 'Mera naam Neha Shah hai.', 'Neha Shah',
             'Mujhe 25 units chahiye kal shaam tak owner ko bolna quotation bhej de.',
             '25', 'kal shaam tak'),
        ]
        for consent, name_line, name, request, quantity, due in cases:
            with self.subTest(name=name):
                call_id, caller = self.start(client)
                reply = self.say(client, call_id, caller, consent)
                self.assertTrue(reply['consent'])
                self.assertEqual(reply['language'], 'hi-IN')
                first = self.say(client, call_id, caller, name_line)
                self.assertEqual(first['language'], 'hi-IN')
                self.assertIn('संदेश', first['text'])
                follow_up = self.say(client, call_id, caller, request)
                self.assertEqual(follow_up['language'], 'hi-IN')
                self.assertNotIn('नाम क्या', follow_up['text'])
                self.end(client, call_id, caller)
                analysis = self.detail(client, call_id)['analysis']
                self.assertEqual(analysis['caller_name']['text'], name)
                self.assertEqual(analysis['quantities'][0]['value'], quantity)
                self.assertEqual(analysis['deadlines'][0]['text'], due)
                tasks = {task['title']: task for task in analysis['tasks']}
                self.assertEqual(tasks['Review requested delivery']['deadline']['text'], due)
                self.assertIsNone(tasks['Send quotation']['deadline'])

    def test_scripted_refuses_recording_in_three_languages_and_rejects_conditional_consent(self):
        client = self.connect()
        for phrase, language in (
            ("No, I don't agree to the recording.", 'en-IN'),
            ('नहीं, रिकॉर्ड मत कीजिए।', 'hi-IN'),
            ('Nahi, record mat karo.', 'hi-IN'),
        ):
            with self.subTest(phrase=phrase):
                call_id, caller = self.start(client)
                reply = self.say(client, call_id, caller, phrase)
                self.assertEqual((reply['consent'], reply['closed'], reply['language']), (False, True, language))
                self.assertEqual(self.end(client, call_id, caller)['status'], 'discarded')
                self.checked(client.get(f'/api/calls/{call_id}', headers=OWNER), 404)
        call_id, caller = self.start(client)
        for phrase in ('Yes, if you delete it immediately.', 'Yes?', 'Yes, you can record？'):
            reply = self.say(client, call_id, caller, phrase)
            self.assertFalse(reply['consent'])
            self.assertFalse(reply['closed'])

    def test_scripted_urgency_and_negative_requests_do_not_invent_work(self):
        client = self.connect()
        lines = [
            ('My last order had 900 units. Do not send me a quotation.', None, []),
            ('No rush. Please send me a quotation.', 'low', ['Send quotation']),
            ('Please call me back immediately.', 'high', ['Return caller’s call']),
        ]
        for line, urgency, tasks in lines:
            with self.subTest(line=line):
                call_id, caller = self.fill(client, line)
                self.end(client, call_id, caller)
                saved = self.detail(client, call_id)
                self.assertEqual(saved['urgency'], urgency)
                self.assertEqual(saved['analysis']['quantities'], [])
                self.assertEqual([task['title'] for task in saved['tasks']], tasks)

    def test_scripted_delivery_and_quotation_keep_separately_stated_deadlines(self):
        client = self.connect()
        call_id, caller = self.fill(
            client, 'I need 100 units by tomorrow evening. Please send the quotation by tomorrow at 10 AM.'
        )
        self.end(client, call_id, caller)
        tasks = {task['title']: task for task in self.detail(client, call_id)['tasks']}
        self.assertEqual(tasks['Review requested delivery']['deadline']['text'], 'tomorrow evening')
        self.assertEqual(tasks['Send quotation']['deadline']['text'], 'tomorrow at 10 AM')
        for title, hour in (('Review requested delivery', 18), ('Send quotation', 10)):
            due = datetime.fromisoformat(tasks[title]['due_at']).astimezone(IST)
            self.assertEqual((due.hour, due.minute), (hour, 0))

    def test_demo_rejects_unrecognized_recording_without_canned_transcript(self):
        with patch.dict(os.environ, {'CALLSAATHI_MODE': 'demo', 'CALLSAATHI_SEED_DEMO': '0'}):
            with TestClient(create_app(self.database, owner_token=DEMO_TOKEN)) as client:
                result = self.checked(self.upload(client, wav_tone()), 503)
                self.assertEqual(result['error']['code'], 'provider_unavailable')
                self.assertIn('hinglish.wav', result['error']['message'])
                self.assertEqual(self.checked(client.get('/api/calls', headers=OWNER))['items'], [])

    def test_restart_marks_interrupted_analysis_failed_without_losing_transcript(self):
        with TestClient(create_app(self.database, provider=SimpleNamespace(live=False),
                                   owner_token=DEMO_TOKEN)) as client:
            call_id, caller = self.fill(client)
            self.end(client, call_id, caller)
        with closing(sqlite3.connect(self.database)) as connection, connection:
            connection.execute("UPDATE calls SET analysis_status='pending' WHERE id=?", (call_id,))
        client = self.connect()
        saved = self.detail(client, call_id)
        self.assertEqual(saved['analysis_status'], 'failed')
        self.assertEqual(saved['transcript'][0]['content'], ROMAN)


if __name__ == '__main__':
    unittest.main()
