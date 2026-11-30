"""Batch 1 tests. The provider replies are local fixtures and use no credentials."""

import json
import re
import unittest
from datetime import timezone
from pathlib import Path
from unittest.mock import Mock

from deadlines import resolve_deadline
from llm_client import LLMError
from post_call import AnalysisError, CallAnalysis, analyze_call
from receptionist import Receptionist

ROMAN = 'Mujhe 100 units chahiye, kal shaam tak. Owner ko bolna quotation bhej de.'
DEVANAGARI = 'मुझे १०० यूनिट चाहिए, कल शाम तक। ओनर को बोलना कोटेशन भेज दे।'
CONTACT_TURN = 3


def evidence(text, index=CONTACT_TURN):
    return [{'turn_index': index, 'quote': text}]


def recap(sentence, value='100', unit='units', deadline='kal shaam tak'):
    support = evidence(sentence)
    request_by = {'text': deadline, 'evidence': support}
    return {
        'summary': {'text': 'Caller requests 100 units by tomorrow evening and asks for a quotation.',
                    'evidence': support},
        'important_points': [],
        'caller_name': None,
        'purpose': {'text': 'Wholesale quotation request', 'evidence': support},
        'quantities': [{'value': value, 'unit': unit, 'evidence': support}],
        'amounts': [],
        'deadlines': [request_by],
        'callback': None,
        'urgency': None,
        'tasks': [{'title': 'Send quotation for 100 units', 'deadline': None,
                   'priority': 'normal', 'evidence': support}],
    }


def mock_provider(*responses):
    return Mock(live=True, **{'chat_json.side_effect': responses})


def scripted_snapshot(sentence=ROMAN):
    bot = Receptionist('Demo Store')
    bot.handle('yes')
    bot.handle(sentence)
    bot.handle('bye')
    return bot.snapshot()


class PostCallTests(unittest.TestCase):
    def test_conversation_then_analysis_in_both_scripts(self):
        cases = [
            (ROMAN, '100', 'units', 'kal shaam tak'),
            (DEVANAGARI, '१००', 'यूनिट', 'कल शाम तक'),
        ]
        for sentence, units, unit, deadline in cases:
            with self.subTest(sentence=sentence):
                provider = mock_provider(
                    {'decision': 'granted', 'language': 'hi-IN', 'reply': 'जी, बताइए।'},
                    {'action': 'continue', 'language': 'hi-IN', 'reply': 'क्या आपको 100 यूनिट चाहिए?'},
                    {'action': 'end', 'language': 'hi-IN', 'reply': 'धन्यवाद।'},
                    recap(sentence, units, unit, deadline),
                )
                bot = Receptionist('Demo Store', llm=provider)
                bot.handle('haan, save kar lo')
                self.assertEqual(bot.handle(sentence).language, 'hi-IN')
                self.assertTrue(bot.handle('Haan, bas itna hi.').closed)
                result = analyze_call(bot.snapshot(), provider)
                self.assertEqual(provider.chat_json.call_count, 4)
                self.assertEqual(result.quantities[0].value, units)
                self.assertEqual(result.deadlines[0].text, deadline)
                self.assertEqual(result.tasks[0].title, 'Send quotation for 100 units')
                self.assertIsNone(result.tasks[0].deadline)
                self.assertIsNone(result.callback)
                self.assertIsNone(result.caller_name)
                sent = provider.chat_json.call_args.args[0]
                turns = json.loads(sent[1]['content'])
                self.assertEqual(turns[0], {'turn_index': CONTACT_TURN, 'role': 'caller',
                                            'text': sentence})

    def test_denied_withdrawn_and_no_business_dialogue_skip_analysis(self):
        provider = mock_provider()
        denied, withdrawn, empty = (Receptionist('Demo Store') for _ in range(3))
        denied.handle('no')
        withdrawn.handle('yes')
        withdrawn.handle(ROMAN)
        withdrawn.handle('stop recording')
        empty.handle('yes')
        snapshot = empty.snapshot()
        # Represents a simulator hang-up immediately after the caller grants consent.
        snapshot['closed'] = True
        for state in (denied.snapshot(), withdrawn.snapshot(), snapshot):
            self.assertIsNone(analyze_call(state, provider))
        provider.chat_json.assert_not_called()

    def test_open_call_is_rejected(self):
        bot = Receptionist('Demo Store')
        bot.handle('yes')
        provider = mock_provider()
        with self.assertRaisesRegex(AnalysisError, 'Finish'):
            analyze_call(bot.snapshot(), provider)
        provider.chat_json.assert_not_called()

    def test_assistant_quote_and_invented_quantity_are_rejected(self):
        from_assistant = recap(ROMAN)
        from_assistant['summary']['evidence'] = evidence('I will note your request.', 4)
        invented_quantity = recap(ROMAN)
        invented_quantity['quantities'][0]['value'] = '10'
        invented_deadline = recap(ROMAN)
        invented_deadline['deadlines'][0]['text'] = 'tomorrow at 18:00'
        for bad in (from_assistant, invented_quantity, invented_deadline):
            with self.subTest(output=bad):
                with self.assertRaisesRegex(AnalysisError, 'invalid recap'):
                    analyze_call(scripted_snapshot(), mock_provider(bad))

    def test_invalid_shapes_are_rejected_without_echoing_content(self):
        wrong_type = recap(ROMAN)
        wrong_type['quantities'][0]['value'] = 100
        extra = recap(ROMAN)
        extra['owner_secrets'] = 'sensitive-response'
        for invalid in (wrong_type, extra, {'summary': 'sensitive-response'}):
            with self.assertRaises(AnalysisError) as error:
                analyze_call(scripted_snapshot(), mock_provider(invalid))
            self.assertNotIn('sensitive-response', str(error.exception))

    def test_provider_error_is_retryable_and_does_not_consume_snapshot(self):
        snapshot = scripted_snapshot()
        provider = mock_provider(LLMError('fake', 'sensitive-response'), recap(ROMAN))
        with self.assertRaisesRegex(AnalysisError, 'Please retry'):
            analyze_call(snapshot, provider)
        self.assertIsInstance(analyze_call(snapshot, provider), CallAnalysis)

    def test_urgency_requires_evidence_even_when_recap_is_ready(self):
        for line, expected in (
            ('Please email the quotation.', None),
            ('I am in Pune right now.', None),
            ('This is not that urgent. Please email the quotation.', 'low'),
            ('Please call back immediately.', 'high'),
            ('जल्दी नहीं, जब समय मिले तब फोन कर देना।', 'low'),
            ('तुरंत कॉल करें।', 'high'),
        ):
            with self.subTest(line=line):
                reply = {'summary': {'text': line, 'evidence': evidence(line)},
                         'important_points': [], 'caller_name': None, 'purpose': None,
                         'quantities': [], 'amounts': [], 'deadlines': [], 'callback': None,
                         'urgency': {'level': 'high', 'reason': 'Provider claims high', 'evidence': evidence(line)},
                         'tasks': []}
                result = analyze_call(scripted_snapshot(line), mock_provider(reply))
                self.assertEqual(result.urgency.level if result.urgency else None, expected)
                if result.urgency:
                    self.assertIn(result.urgency.evidence[0].quote, line)

    def test_deadline_uses_original_india_day_and_preserves_ambiguous_time(self):
        occurred = '2026-11-27T20:45:00Z'  # 28 Nov in India.
        examples = {
            'कल शाम तक': '2026-11-29T12:30:00+00:00',
            'kal shaam tak': '2026-11-29T12:30:00+00:00',
            'tomorrow evening': '2026-11-29T12:30:00+00:00',
            'कल सुबह १० बजे तक': '2026-11-29T04:30:00+00:00',
            'कल 6 PM तक': '2026-11-29T12:30:00+00:00',
            'by 09:15': '2026-11-28T03:45:00+00:00',
        }
        for phrase, expected in examples.items():
            with self.subTest(phrase=phrase):
                due = resolve_deadline(phrase, occurred)
                self.assertEqual(due.astimezone(timezone.utc).isoformat(), expected)
        for phrase in ('tomorrow', 'कल सुबह', 'कल १० बजे तक', 'by 01:00', 'tomorrow or evening'):
            self.assertIsNone(resolve_deadline(phrase, occurred), phrase)

    def test_misassigned_hinglish_deadline_is_removed_from_quote_and_added_to_delivery(self):
        line = 'मुझे 100 units चाहिए कल शाम तक उनर को बोलना quotation भेज दे'
        reply = recap(line, deadline='कल शाम तक')
        reply['summary']['text'] = 'Send the quotation by कल शाम तक.'
        reply['tasks'][0]['deadline'] = reply['deadlines'][0]
        result = analyze_call(scripted_snapshot(line), mock_provider(reply),
                              occurred_at='2026-11-27T20:45:00Z')
        quote, delivery = result.tasks
        self.assertIsNone(quote.deadline)
        self.assertEqual(delivery.deadline.text, 'कल शाम तक')
        self.assertEqual(result.urgency.level, 'normal')
        self.assertIn('Delivery request', result.summary.text)
        self.assertNotIn('कल शाम तक', result.summary.text.split('Quotation request:')[1])

    def test_separately_stated_quotation_deadline_binds_to_the_quote(self):
        line = 'मुझे 100 units चाहिए, कल शाम तक। मुझे quotation कल सुबह १० बजे तक चाहिए।'
        response = recap(line, deadline='कल शाम तक')
        quote_deadline = dict(text='कल सुबह १० बजे तक', evidence=evidence('मुझे quotation कल सुबह १० बजे तक चाहिए'))
        response['tasks'][0]['deadline'] = quote_deadline
        response['deadlines'].append(quote_deadline)
        result = analyze_call(scripted_snapshot(line), mock_provider(response),
                              occurred_at='2026-11-27T20:45:00Z')
        self.assertEqual(result.tasks[0].deadline.text, quote_deadline['text'])
        self.assertEqual(result.tasks[1].deadline.text, 'कल शाम तक')

    def test_ambiguous_joint_action_does_not_copy_the_deadline_to_the_quote(self):
        line = 'Please send the quotation for delivery by tomorrow evening.'
        reply = {'summary': None, 'important_points': [], 'caller_name': None, 'purpose': None,
                 'quantities': [], 'amounts': [], 'callback': None, 'urgency': None,
                 'deadlines': [{'text': 'tomorrow evening', 'evidence': evidence(line)}],
                 'tasks': [{'title': 'Send quotation', 'deadline': {
                     'text': 'tomorrow evening', 'evidence': evidence(line)},
                     'priority': 'normal', 'evidence': evidence(line)}]}
        result = analyze_call(scripted_snapshot(line), mock_provider(reply),
                              occurred_at='2026-11-27T20:45:00Z')
        self.assertIsNone(result.tasks[0].deadline)
        self.assertEqual(len(result.tasks), 1)
        self.assertEqual(result.deadlines[0].text, 'tomorrow evening')

    def test_mock_recap_matches_analysis_schema(self):
        path = Path(__file__).resolve().parents[1] / 'docs' / 'frontend_mocks.json'
        fixtures = json.loads(path.read_text(encoding='utf-8'))
        detail = fixtures['operations']['GET /api/calls/{id}']
        self.assertTrue(detail['mock'])
        analysis = detail['response']['analysis']
        self.assertEqual(analyze_call(scripted_snapshot(), mock_provider(analysis)).model_dump(),
                         analysis)

    def test_mock_operations_match_contract(self):
        root = Path(__file__).resolve().parents[1] / 'docs'
        fixtures = json.loads((root / 'frontend_mocks.json').read_text(encoding='utf-8'))
        contract = (root / 'API_CONTRACT.md').read_text(encoding='utf-8')
        routes = re.findall(r'^\| `((?:GET|POST|PUT|PATCH|DELETE) /api/[^ `]+)` \|',
                            contract, re.MULTILINE)
        self.assertEqual(len(routes), len(set(routes)))
        self.assertEqual(set(routes), set(fixtures['operations']))
        for item in fixtures['operations'].values():
            self.assertIs(item['mock'], True)
            self.assertIn('request', item)
            self.assertIn('response', item)


if __name__ == '__main__':
    unittest.main()
