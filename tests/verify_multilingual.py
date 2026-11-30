"""Run repeatable multilingual call scenarios against a disposable SQLite database.

With --captures, replay the supplied JSON bundle offline. With --live, use Groq.
The bundled scenarios are controlled examples, independent of the historical report.
"""

import argparse
import json
import logging
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient

import api
from llm_client import LLMError, build_chain_from_env
from multilingual import language_tag, measurement_supported

FIXTURE_IDS = (
    'en-IN hi-IN hi-Latn-IN gu-IN gu-Latn-IN ta-IN te-IN ml-IN kn-IN pa-IN ur-IN mr-IN '
    'bn-IN as-IN or-IN ne-IN kok-IN mai-IN brx-IN mni-IN lus-IN kha-IN grt-IN trp-IN '
    'nag-IN sat-IN sa-IN sd-IN ks-IN doi-IN'
).split()
START = '2026-11-27T20:45:00Z'  # 28 November in India
OWNER = {'Authorization': f'Bearer {api.DEMO_TOKEN}'}
FUTURE_10_AM = '2026-11-29T04:30:00+00:00'
FUTURE_6_PM = '2026-11-29T12:30:00+00:00'
BASELINES = {
    'en-IN': ('My name is Maya Rao. Please send a quotation for 12 units by tomorrow at 10\u202fAM.',
              'Maya Rao', '12', 'units', {'Send quotation': FUTURE_10_AM}),
    'hi-IN': ('मेरा नाम आशा है। मुझे २५ यूनिट चाहिए, कल शाम तक। कृपया कोटेशन भेज दीजिए।',
              'आशा', '25', 'यूनिट', {'Review requested delivery': FUTURE_6_PM, 'Send quotation': None}),
    'hi-Latn-IN': ('Mera naam Neha hai. Mujhe 18 units chahiye kal shaam tak. Quotation bhej do.',
                   'Neha', '18', 'units', {'Review requested delivery': FUTURE_6_PM, 'Send quotation': None}),
}
REGIONAL = {
    'gu-IN': ('મારું નામ કાવ્યા છે.', 'કાવ્યા', '૨૦', 'યુનિટ',
              '૨૦ યુનિટ માટે કાલે સવારે ૧૦ વાગ્યે ભાવપત્રક મોકલો.',
              'કાલે સવારે ૧૦ વાગ્યે'),
    'gu-Latn-IN': ('Maru naam Kavya chhe.', 'Kavya', '20', 'units',
                   '20 units mate kale savare 10 vagye bhavpatrak moklo.',
                   'kale savare 10 vagye'),
    'te-IN': ('నా పేరు లత.', 'లత', '౨౦', 'యూనిట్లు',
              '౨౦ యూనిట్లు కావాలి. రేపు ఉదయం ౧౦ గంటలకు కొటేషన్ పంపండి.',
              'రేపు ఉదయం ౧౦ గంటలకు'),
}
# Short greetings give the shared code-switched transport cases regional input.
GREETINGS = {
    'ta-IN': 'வணக்கம்', 'ml-IN': 'നമസ്കാരം', 'kn-IN': 'ನಮಸ್ಕಾರ',
    'pa-IN': 'ਸਤਿ ਸ੍ਰੀ ਅਕਾਲ', 'ur-IN': 'السلام علیکم', 'mr-IN': 'नमस्कार',
    'bn-IN': 'নমস্কার', 'as-IN': 'নমস্কাৰ', 'or-IN': 'ନମସ୍କାର',
    'ne-IN': 'नमस्ते', 'kok-IN': 'नमस्कार', 'mai-IN': 'प्रणाम',
    'brx-IN': 'खुलुमबाय', 'mni-IN': 'ꯈꯨꯔꯨꯝꯖꯔꯤ', 'lus-IN': 'Chibai',
    'kha-IN': 'Khublei', 'grt-IN': 'Mitela', 'trp-IN': 'Khubul',
    'nag-IN': 'Nomoskar', 'sat-IN': 'ᱡᱚᱦᱟᱨ', 'sa-IN': 'नमस्ते',
    'sd-IN': 'سلام', 'ks-IN': 'آداب', 'doi-IN': 'नमस्कार',
}


def controlled_case(tag):
    if tag in BASELINES:
        text, name, value, unit, tasks = BASELINES[tag]
        return dict(id=tag, turns=[text], name=name, value=value, unit=unit, tasks=tasks)
    if tag in REGIONAL:
        introduction, name, value, unit, request, timing = REGIONAL[tag]
    else:
        introduction, name, value, unit = f'{GREETINGS[tag]}. My name is Sam.', 'Sam', '20', 'units'
        timing = 'tomorrow at 10\u202fAM'
        request = f'Please send your quotation for 20 units {timing}.'
    return dict(id=tag, turns=[introduction, request], name=name, value=value, unit=unit,
                tasks={'Send quotation': FUTURE_10_AM}, deadline=timing)


def checked(response):
    response.raise_for_status()
    return response.json()


def run_case(case, provider=None):
    session_class = api.CallSession
    with TemporaryDirectory() as directory, patch(
        'api.CallSession', side_effect=lambda *args, **kwargs: session_class(*args, **kwargs, occurred_at=START)
    ):
        app = api.create_app(Path(directory) / 'check.sqlite3', provider=provider, owner_token=api.DEMO_TOKEN)
        with TestClient(app) as client:
            start = checked(client.post('/api/calls/start', headers=OWNER, json={'caller_number': '+12025550102'}))
            auth = {'Authorization': 'Bearer ' + start['call_token']}
            payload = {'call_id': start['call_id']}
            reminders = checked(client.get('/api/reminders', headers=OWNER))['items']
            granted = checked(client.post('/api/calls/message', headers=auth,
                                          json={**payload, 'text': case.get('consent', 'yes')}))
            if not granted['consent']:
                raise RuntimeError('consent_unconfirmed')
            tags = []
            for text in case['turns']:
                turn = checked(client.post('/api/calls/message', headers=auth, json={**payload, 'text': text}))
                tags.append(turn['language'])
            end = checked(client.post('/api/calls/end', headers=auth, json=payload))
            detail = checked(client.get('/api/calls/' + start['call_id'], headers=OWNER))
            after_call = checked(client.get('/api/reminders', headers=OWNER))['items']
            future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
            reminder = client.post('/api/reminders', headers=OWNER,
                                   json={'title': 'Owner-created verification reminder', 'due_at': future})
            after_create = checked(client.get('/api/reminders', headers=OWNER))['items']
    return assess(case, tags, end, detail, reminders == after_call,
                  reminder.is_success and len(after_create) == len(after_call) + 1)


def assess(case, tags, end, detail, no_auto_reminder, owner_reminder):
    analysis = detail['analysis'] or {}
    caller_turns = {t['turn_index']: t['content'] for t in detail['transcript'] if t['role'] == 'user'}
    name = analysis.get('caller_name')
    measures = analysis.get('quantities', [])
    tasks = {task['title']: task['due_at'] for task in detail['tasks']}

    def authentic_evidence(value):
        if isinstance(value, list):
            return all(authentic_evidence(item) for item in value)
        if isinstance(value, dict):
            return all(
                ev['quote'] in caller_turns.get(ev['turn_index'], '') for ev in value.get('evidence', [])
            ) and all(authentic_evidence(item) for key, item in value.items() if key != 'evidence')
        return True

    # Match the actual quotation/delivery action rather than an exact display label.
    def action(title):
        title = title.casefold()
        if 'quot' in title or 'price estimate' in title:
            return 'quotation'
        if any(word in title for word in ('deliver', 'ship', 'fulfill')):
            return 'delivery'
        return title

    expected = {action(title): datetime.fromisoformat(due) if due else None
                for title, due in case['tasks'].items()}
    observed = {action(title): datetime.fromisoformat(due) if due else None
                for title, due in tasks.items()}
    checks = dict(
        recap=end['analysis_status'] == 'ready' and bool(analysis.get('summary')),
        caller_name=bool(name and name['text'] == case['name']),
        quantity_unit=any(measurement_supported(case['value'], case['unit'],
                                                 f"{row['value']} {row['unit']}") for row in measures),
        action=len(tasks) == len(expected) and observed.keys() == expected.keys(),
        caller_evidence=bool(analysis) and list(caller_turns.values()) == case['turns']
        and authentic_evidence(analysis),
        task_due=observed == expected,
        no_automatic_reminder=no_auto_reminder,
        owner_reminder=owner_reminder,
    )
    return dict(id=case['id'], status='PASS' if all(checks.values()) else
                'PARTIAL' if any(checks.values()) else 'FAIL', checks=checks,
                failed_checks=[name for name, passed in checks.items() if not passed],
                reply_languages=tags, tasks=tasks)


class CapturedProvider:
    live = True

    def __init__(self, case):
        self.tags = iter(case.get('reply_languages', [case['id']] * len(case['turns'])))
        self.responses = {stage: iter(case.get(stage + '_responses', []))
                          for stage in ('extraction', 'review')}
        self.replayed_stages = []

    def chat_json(self, messages):
        stage = request_stage(messages)
        if stage == 'consent':
            return {'decision': 'granted', 'language': 'en-IN', 'reply': 'Please continue.'}
        if stage == 'caller_turn':
            return {'action': 'continue', 'language': next(self.tags), 'reply': 'I have noted that.'}
        result = next(self.responses[stage])
        self.replayed_stages.append(stage)
        return result


def request_stage(messages):
    prompt = messages[0]['content']
    if prompt.startswith('Classify the caller'):
        return 'consent'
    if prompt.startswith('You are a polite AI telephone receptionist'):
        return 'caller_turn'
    return 'review' if prompt.startswith('Independently verify') else 'extraction'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--live', action='store_true', help='Use locally configured Groq credentials.')
    mode.add_argument('--captures', type=Path, help='JSON array of cases with captured provider responses.')
    parser.add_argument('--cases', type=Path, help='With --live, run the inputs in this JSON file.')
    parser.add_argument('--fixture', choices=FIXTURE_IDS, action='append')
    parser.add_argument('--interval', type=float, default=15, help='Live pacing between provider requests.')
    args = parser.parse_args()
    if args.interval < 0:
        parser.error('--interval must be nonnegative')
    if args.cases and not args.live:
        parser.error('--cases requires --live')
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(name)s %(message)s')
    selected = args.fixture or FIXTURE_IDS
    cases = {tag: controlled_case(tag) for tag in selected}
    case_file = args.captures or args.cases
    if case_file:
        cases = {case['id']: case for case in json.loads(case_file.read_text(encoding='utf-8'))}
    chain = build_chain_from_env(['groq']) if args.live else None

    class PacedGroq:
        live = True
        last_request = None
        failures = []

        def chat_json(self, messages):
            if self.last_request is not None:
                time.sleep(max(0, args.interval - (time.monotonic() - self.last_request)))
            self.last_request = time.monotonic()
            try:
                return chain.chat_json(messages)
            except LLMError as exc:
                self.failures.append({'stage': request_stage(messages), 'code': exc.code})
                raise

    groq = PacedGroq()
    status = 0
    for tag in selected:
        case = cases.get(tag)
        if args.live and not chain.live:
            result = dict(id=tag, status='UNTESTED', reason='GROQ_API_KEY is unavailable')
        elif not case or (args.captures and not case.get('extraction_responses')):
            result = dict(id=tag, status='UNTESTED', reason='original capture is unavailable')
        else:
            try:
                provider = groq if args.live else CapturedProvider(case)
                groq.failures.clear()
                result = run_case(case, provider)
                if args.live:
                    result.update(provider='groq', model=chain.clients[0].cfg.model,
                                  inputs='supplied cases' if args.cases else 'controlled examples')
                    if result['status'] == 'PASS' and tag not in BASELINES and tag not in {
                        language_tag(value) for value in result['reply_languages']
                    }:
                        result.update(status='PARTIAL', language_tag_expected=tag)
                else:
                    result.update(replayed_stages=provider.replayed_stages)
                    if case.get('review_responses') and 'review' not in provider.replayed_stages:
                        result.update(status='PARTIAL', reason='review capture not used by this call path')
            except StopIteration:
                result = dict(id=tag, status='UNTESTED', reason='capture is incomplete')
            except Exception as exc:
                result = dict(id=tag, status='FAIL', reason=type(exc).__name__)
            if args.live and groq.failures:
                result['provider_failures'] = groq.failures
        print(json.dumps(result, ensure_ascii=False), flush=True)
        if result['status'] != 'PASS':
            status = 1
    return status


if __name__ == '__main__':
    raise SystemExit(main())
