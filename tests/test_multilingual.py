"""Controlled multilingual regression tests with no provider credentials."""

import unittest
from io import BytesIO
from unittest.mock import Mock
from urllib.error import HTTPError

from audio import _transcription_language
from llm_client import LLMClient, LLMError, preset_config
from multilingual import measurement_supported
from post_call import analyze_call
from test_post_call import evidence, mock_provider, recap, scripted_snapshot
from verify_multilingual import (BASELINES, FIXTURE_IDS, REGIONAL, START, CapturedProvider,
                                 controlled_case, run_case)


def controlled_result(tag):
    case = controlled_case(tag)
    if tag in BASELINES:
        return run_case(case)
    intro, request = case['turns']
    timing = case['deadline']
    quote = dict(text=timing.replace('\u202f', ' '), evidence=evidence(request, 5))
    result = recap(request)
    result.update(
        summary=dict(text='Caller asks for a quotation.', evidence=evidence(request, 5)),
        purpose=None, caller_name=dict(text=case['name'], evidence=evidence(intro)),
        quantities=[dict(value=str(int(case['value'])), unit='unit', evidence=evidence(request, 5))],
        deadlines=[quote],
        tasks=[dict(title='Send price estimate', deadline=quote, priority='normal', evidence=evidence(request, 5))],
    )
    case.update(
        # English on the last turn exercises keeping the earlier regional tag.
        reply_languages=[tag, 'en-IN'],
        extraction_responses=[result],
        review_responses=[dict(
            accepted=['summary', 'caller_name', 'quantities.0', 'deadlines.0', 'tasks.0', 'tasks.0.deadline'],
            deadline_phrases={'tasks.0.deadline': 'tomorrow at 10 AM'},
        )],
    )
    return run_case(case, CapturedProvider(case))


class MultilingualTests(unittest.TestCase):
    def test_controlled_api_fixtures(self):
        for tag in FIXTURE_IDS:
            with self.subTest(tag=tag):
                result = controlled_result(tag)
                self.assertEqual(result['status'], 'PASS', result)
                if tag not in BASELINES:
                    self.assertEqual(result['reply_languages'], [tag, 'en-IN'])

    def test_regional_review_rejects_corrections_and_keeps_unrelated_facts(self):
        sentence = ('મારું નામ કાવ્યા છે. I need 123 units delivered tomorrow at 6 PM. '
                    'Please send a quotation. Actually, cancel delivery.')
        model = recap(sentence, value='12', unit='units', deadline='tomorrow at 6 PM')
        model['caller_name'] = dict(text='કાવ્યા', evidence=evidence(sentence))
        model['important_points'] = [dict(text='invented fact', evidence=evidence('receptionist only', 4))]
        model['tasks'][0]['deadline'] = model['deadlines'][0]
        model['tasks'][0]['evidence'] = evidence('Please send a quotation.')
        model['tasks'].append(dict(title='Deliver the order', deadline=None,
                                   priority='normal', evidence=evidence(sentence)))
        review = dict(accepted=['caller_name', 'quantities.0', 'important_points.0',
                                'tasks.0', 'tasks.0.deadline'], deadline_phrases={})
        result = analyze_call(scripted_snapshot(sentence), mock_provider(model, review), occurred_at=START)
        self.assertEqual(result.caller_name.text, 'કાવ્યા')
        self.assertEqual(result.quantities, [])
        self.assertEqual(result.important_points, [])
        self.assertEqual(len(result.tasks), 1)
        self.assertIsNone(result.tasks[0].deadline)

    def test_original_timing_and_whitespace_survive_normalization(self):
        sentence = 'Please send a quotation for २५ यूनिट tomorrow at 10\u202fAM.'
        candidate = recap(sentence, value='25', unit='unit', deadline='tomorrow at 10 AM')
        candidate['quantities'][0]['evidence'] = evidence('२५ यूनिट tomorrow at 10 AM')
        candidate['tasks'][0]['deadline'] = candidate['deadlines'][0]
        result = analyze_call(scripted_snapshot(sentence), mock_provider(candidate), occurred_at=START)
        self.assertEqual(result.quantities[0].evidence[0].quote, '२५ यूनिट tomorrow at 10\u202fAM')
        self.assertEqual(result.task_time(0), 'tomorrow at 10\u202fAM')
        self.assertFalse(measurement_supported('12', 'units', '123 units'))
        self.assertFalse(measurement_supported('12', 'units', '12 apples and 123 units'))

    def test_regional_translation_preserves_source_and_rejects_changed_numeric_time(self):
        _, _, value, unit, sentence, timing = REGIONAL['gu-IN']
        candidate = recap(sentence, value=str(int(value)), unit=unit, deadline=timing)
        candidate['tasks'][0]['deadline'] = candidate['deadlines'][0]
        for normalized, expected in [('tomorrow at 10 AM', 'tomorrow at 10 AM'), ('tomorrow at 9 AM', timing)]:
            with self.subTest(normalized=normalized):
                review = dict(accepted=['summary', 'quantities.0', 'tasks.0', 'tasks.0.deadline'],
                              deadline_phrases={'tasks.0.deadline': normalized})
                result = analyze_call(scripted_snapshot(sentence), mock_provider(candidate, review), occurred_at=START)
                self.assertEqual(result.tasks[0].deadline.text, timing)
                self.assertEqual(result.task_time(0), expected)

    def test_bad_metadata_and_vague_deadlines_keep_supported_quotation(self):
        sentence = 'வணக்கம். Please send a quotation for 20 units tomorrow.'
        candidate = recap(sentence, value='20', unit='unit', deadline='tomorrow')
        candidate['tasks'][0]['deadline'] = candidate['deadlines'][0]
        candidate['quantities'].append({'value': 20, 'unit': 'unit', 'evidence': evidence(sentence)})
        candidate['tasks'].append({**candidate['tasks'][0], 'title': 'Send price estimate', 'deadline': 'tomorrow'})
        review = dict(accepted=['summary', 'quantities.0', 'tasks.0', 'tasks.0.deadline', 'tasks.1'],
                      deadline_phrases={'tasks.0.deadline': 'tomorrow at 10 AM'})
        result = analyze_call(scripted_snapshot(sentence), mock_provider(candidate, review), occurred_at=START)
        self.assertEqual(len(result.quantities), 1)
        self.assertEqual(result.task_time(0), 'tomorrow')
        self.assertIsNone(result.task_time(1))

    def test_transcription_keeps_provider_language_for_shared_scripts(self):
        self.assertEqual(_transcription_language('marathi', 'मराठी'), 'mr-IN')
        self.assertEqual(_transcription_language('Telugu', 'తెలుగు'), 'te-IN')
        self.assertEqual(_transcription_language('gu_latn_in', 'Kem cho?'), 'gu-Latn-IN')

    def test_provider_validation_retry_is_bounded_and_long_rate_limit_does_not_repeat(self):
        provider = LLMClient(preset_config('groq', 'fixture-key'))
        for status, headers, body, expected, attempts in (
            (400, {}, b'{"error":{"code":"json_validate_failed"}}', 'json_validate_failed', 2),
            (429, {'Retry-After': '30'}, b'{"error":{"code":"rate_limit_exceeded"}}', 'rate_limit_exceeded', 1),
        ):
            with self.subTest(status=status):
                provider._post = Mock(side_effect=[
                    HTTPError('https://example.test', status, 'failed', headers, BytesIO(body))
                    for _ in range(attempts)
                ])
                with self.assertRaises(LLMError) as error:
                    provider.chat_json([])
                self.assertEqual(error.exception.code, expected)
                self.assertEqual(provider._post.call_count, attempts)


if __name__ == '__main__':
    unittest.main()
