"""Actual caller dialogue; provider outputs below are controlled, not captured."""
import unittest
from datetime import datetime, timedelta
from unittest.mock import Mock
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient
from api import DEMO_TOKEN, create_app
from multilingual import spoken_rupees_supported

from deadlines import resolve_deadline
from post_call import AnalysisError, analyze_call

DIALOGUE = [
    'how are you ?', 'I’m doing well, thank you! How may I help you today?',
    'I wanna inform the owner about the recent loss.', 'May I have your name, please?',
    'My name is Shahre', 'And what would you like to tell the owner?',
    'that we have a major loss of one lakh rupees. This is urgent, please.',
    'Could you let me know the deadline for informing the owner?',
    'Half an hour is at max only 30 minutes.',
    'Would you like me to pass this message to the owner now, or would you prefer a callback?',
    'Try to inform the owner as soon as possible.',
    'Your message will be forwarded to the owner promptly. Thank you, Shahre. Have a good day!',
]
START = '2026-11-29T18:09:00+00:00'


def ev(i):
    return {'turn_index': 3 + i, 'quote': DIALOGUE[i]}


def finding(text, i):
    return {'text': text, 'evidence': [ev(i)]}


def proposal():
    deadline = finding('30 minutes', 8)
    return dict(summary=finding('Shahre reports an urgent loss.', 6), caller_name=finding('Shahre', 4),
                important_points=[], purpose=None, quantities=[],
                amounts=[dict(value='100000', unit='INR', evidence=[ev(6)])],
                deadlines=[deadline], callback=None, urgency=None,
                tasks=[dict(title='Inform the owner about the loss', deadline=deadline,
                            priority='high', evidence=[ev(2), ev(10)])])


def run(proposed, dialogue=DIALOGUE):
    snapshot = dict(closed=True, consent=True, language='en-IN', transcript=[None]*3 + [
        dict(role='assistant' if i % 2 else 'user', content=text) for i, text in enumerate(dialogue)])
    return analyze_call(snapshot, Mock(chat_json=Mock(return_value=proposed)), occurred_at=START)


class RecapRepairTests(unittest.TestCase):
    def test_saved_loss_report(self):
        r = run(proposal())
        self.assertEqual((r.caller_name.text, r.amounts[0].value, r.urgency.level),
                         ('Shahre', '100000', 'high'))
        self.assertEqual(len(r.tasks), 1)
        self.assertIsNone(r.callback)
        self.assertEqual(resolve_deadline(r.task_time(0), START),
                         datetime.fromisoformat(START) + timedelta(minutes=30))

    def test_wrong_action_or_ambiguous_time_stays_unassigned(self):
        for question in ('When should the customer call back?', 'Should I inform the owner or call back in 30 minutes?'):
            turns = DIALOGUE.copy()
            turns[7] = question
            self.assertIsNone(run(proposal(), turns).tasks[0].deadline)

    def test_spoken_money_requires_the_correct_complete_citation(self):
        for value in ('100000', '1,00,000', 'one lakh'):
            self.assertTrue(spoken_rupees_supported(value, 'INR', 'one lakh rupees', DIALOGUE[6]))
        for fragment, turn in (
            ('one lakh rupees', 'We lost twenty one lakh rupees.'),
            ('one lakh rupees', 'The loss was half of one lakh rupees.'),
            ('one lakh rupees', 'We lost two crore and one lakh rupees.'),
            ('one lakh', 'The loss was one lakh rupees.'),
        ):
            self.assertFalse(spoken_rupees_supported('100000', 'INR', fragment, turn))

    def test_finalization_persists_loss_and_task_via_owner_api(self):
        replies = [dict(decision='granted', reply='Thank you.', language='en-IN')]
        replies.extend(dict(action='continue', reply=t, language='en-IN') for t in DIALOGUE[1::2])
        provider = Mock(live=True, chat_json=Mock(side_effect=[*replies, proposal()]))
        auth = {'Authorization': 'Bearer ' + DEMO_TOKEN}
        with TemporaryDirectory() as tmp, TestClient(create_app(Path(tmp)/'recap.db', provider=provider,
                                                                owner_token=DEMO_TOKEN)) as client:
            call = client.post('/api/calls/start', headers=auth, json={'caller_number': '+12025550102'}).json()
            caller = {'Authorization': 'Bearer ' + call['call_token']}
            body = {'call_id': call['call_id']}
            for text in ['yes', *DIALOGUE[::2]]:
                client.post('/api/calls/message', headers=caller, json={**body, 'text': text}).raise_for_status()
            self.assertEqual(client.post('/api/calls/end', headers=caller, json=body).json()['analysis_status'], 'ready')
            saved = client.get('/api/calls/' + call['call_id'], headers=auth).json()
            self.assertEqual(saved['analysis']['amounts'][0]['value'], '100000')
            self.assertEqual(saved['urgency'], 'high')
            self.assertEqual(len(saved['tasks']), 1)
            self.assertEqual(datetime.fromisoformat(saved['tasks'][0]['due_at']),
                             datetime.fromisoformat(saved['occurred_at']) + timedelta(minutes=30))

    def test_schema_and_evidence_diagnostics_are_private(self):
        p = proposal()
        p['tasks'][0]['priority'] = 'PRIVATE-CALLER-TEXT'
        with self.assertLogs('post_call', 'WARNING') as logs, self.assertRaises(AnalysisError):
            run(p)
        self.assertIn('stage=schema', str(logs.output))
        self.assertIn('tasks.0.priority', str(logs.output))
        self.assertNotIn('PRIVATE-CALLER-TEXT', str(logs.output))
        p = proposal()
        p['amounts'][0]['value'] = '10000'
        with self.assertLogs('post_call', 'WARNING') as logs, self.assertRaises(AnalysisError):
            run(p)
        self.assertIn('stage=grounding', str(logs.output))
        self.assertIn('amounts.0', str(logs.output))
        self.assertNotIn('lakh', str(logs.output))
