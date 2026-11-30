"""Offline tests: a local mock provider reproduces the real failure modes. No keys, no internet.
Run: python -m unittest test_offline -v
"""
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

import llm_client
from llm_client import LLMChain, LLMClient, LLMConfig, LLMError, extract_json, redact
from receptionist import Receptionist

llm_client.time.sleep = lambda s: None  # no real backoff delays in tests


def reply_json(obj, fenced=False):
    text = json.dumps(obj, ensure_ascii=False)
    return {'choices': [{'message': {'content': f'```json\n{text}\n```' if fenced else text},
                         'finish_reason': 'stop'}]}


class Mock(BaseHTTPRequestHandler):
    mode, hits = 'ok', 0

    def log_message(self, *a):
        pass

    def do_POST(self):
        cls = type(self)
        cls.hits += 1
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        ua = self.headers.get('User-Agent', '')
        status, out = 200, reply_json({'decision': 'granted', 'reply': 'धन्यवाद, बताइए?',
                                       'language': 'hi-IN'}, fenced=True)
        if cls.mode == 'cloudflare' and ua.startswith('Python-urllib'):
            status, out = 403, 'error code: 1010'
        elif cls.mode == 'flaky' and cls.hits <= 2:
            status, out = 503, {'error': {'message': 'The model is overloaded'}}
        elif cls.mode == 'strict' and 'reasoning_effort' in body:
            status, out = 400, {'error': {'message': 'unknown parameter reasoning_effort'}}
        elif cls.mode == 'invalid_json' and (
            body['response_format'] != {'type': 'json_object'}
            or 'single valid JSON object' not in body['messages'][0]['content']
        ):
            status, out = 400, {'error': {'code': 'json_validate_failed'}}
        elif cls.mode == 'down':
            status, out = 503, {'error': {'message': 'overloaded'}}
        elif cls.mode == 'echo_key':
            status, out = 401, 'bad key ' + self.headers['Authorization']
        data = out if isinstance(out, str) else json.dumps(out)
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(data.encode('utf-8'))


def start(mode):
    handler = type('H', (Mock,), {'mode': mode, 'hits': 0})
    server = HTTPServer(('127.0.0.1', 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, handler


def client(server, name='mock', extra=None):
    return LLMClient(LLMConfig(name, 'sk-secret-key-123456789012', 'm',
                               f'http://127.0.0.1:{server.server_port}/v1',
                               extra if extra is not None else {'reasoning_effort': 'low'}))


class FakeLLM:
    live = True

    def __init__(self, *items):
        self.items = list(items)

    def chat_json(self, messages):
        item = self.items.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class ClientTests(unittest.TestCase):
    def test_fenced_json_and_unicode_parse(self):
        self.assertEqual(extract_json('```json\n{"a": "हिन्दी"}\n```'), {'a': 'हिन्दी'})
        self.assertEqual(extract_json('Sure! {"a": 1} done'), {'a': 1})
        self.assertIsNone(extract_json('no json'))

    def test_user_agent_not_blocked(self):  # the Groq 403 / Cloudflare 1010 root cause
        server, h = start('cloudflare')
        result = client(server).chat_json([{'role': 'user', 'content': 'JSON please'}])
        self.assertEqual(result['decision'], 'granted')

    def test_default_urllib_ua_is_what_gets_blocked(self):
        from urllib.request import Request, urlopen
        from urllib.error import HTTPError
        server, h = start('cloudflare')
        req = Request(f'http://127.0.0.1:{server.server_port}/v1/chat/completions',
                      data=b'{}', headers={'Content-Type': 'application/json'})
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req)
        self.assertEqual(ctx.exception.code, 403)

    def test_retries_transient_503(self):
        server, h = start('flaky')
        self.assertEqual(client(server).chat_json([{'role': 'user', 'content': 'x'}])['decision'], 'granted')
        self.assertEqual(h.hits, 3)

    def test_drops_rejected_optional_params(self):
        server, h = start('strict')
        self.assertEqual(client(server).chat_json([{'role': 'user', 'content': 'x'}])['decision'], 'granted')

    def test_retries_provider_json_validation_with_explicit_guidance(self):
        server, handler = start('invalid_json')
        self.assertEqual(client(server).chat_json([{'role': 'user', 'content': 'x'}])['decision'], 'granted')
        self.assertEqual(handler.hits, 2)

    def test_error_body_exposed_and_key_redacted(self):
        server, h = start('echo_key')
        with self.assertRaises(LLMError) as ctx:
            client(server).chat_json([{'role': 'user', 'content': 'x'}])
        self.assertEqual(ctx.exception.status, 401)
        self.assertIn('bad key', ctx.exception.detail)
        self.assertNotIn('sk-secret', ctx.exception.debug())
        self.assertEqual(h.hits, 1)  # 401 is not retried

    def test_chain_falls_back(self):
        bad, _ = start('down')
        good, _ = start('ok')
        chain = LLMChain([client(bad, 'groq'), client(good, 'gemini')])
        self.assertEqual(chain.chat_json([{'role': 'user', 'content': 'x'}])['decision'], 'granted')

    def test_chain_all_fail(self):
        bad, _ = start('down')
        with self.assertRaises(LLMError) as ctx:
            LLMChain([client(bad, 'a'), client(bad, 'b')]).chat_json([{'role': 'user', 'content': 'x'}])
        self.assertIn('All providers failed', str(ctx.exception))

    def test_redact(self):
        self.assertNotIn('gsk_abc123', redact('key gsk_abc123 Bearer zzz.yyy'))

    def test_bad_base_url_rejected(self):
        with self.assertRaises(ValueError):
            LLMConfig('x', 'k', 'm', 'http://evil.example.com/v1')


class ReceptionistTests(unittest.TestCase):
    def test_full_live_flow_multilingual(self):
        llm = FakeLLM({'decision': 'granted', 'reply': 'धन्यवाद, बताइए?', 'language': 'hi-IN'},
                      {'action': 'continue', 'reply': 'जी, आपका नाम?', 'language': 'hi-IN'},
                      {'action': 'end', 'reply': 'धन्यवाद। मैं संदेश दे दूँगा।', 'language': 'hi-IN'})
        bot = Receptionist('Store', {'hours': '9-7'}, llm)
        self.assertTrue(bot.live)
        r1 = bot.handle('haan bilkul')
        self.assertTrue(r1.consent)
        self.assertEqual(r1.text, 'धन्यवाद। आपका नाम क्या है और मालिक के लिए आप क्या संदेश छोड़ना चाहेंगे?')
        self.assertEqual(bot.handle('mujhe delivery chahiye').language, 'hi-IN')
        self.assertTrue(bot.handle('bas itna hi, dhanyavaad').closed)
        self.assertEqual(len(bot.transcript()), 7)

    def test_single_failure_keeps_call_and_does_not_store_turn(self):
        llm = FakeLLM({'decision': 'granted', 'reply': 'ok?'}, LLMError('p', 'overloaded', 503),
                      {'action': 'continue', 'reply': 'Sure.'})
        bot = Receptionist('S', llm=llm)
        bot.handle('yes')
        before = len(bot.history)
        r = bot.handle('secret info')
        self.assertFalse(r.closed)
        self.assertIn('repeat', r.text)
        self.assertEqual(len(bot.history), before)  # failed turn not retained
        self.assertEqual(bot.handle('again').text, 'Sure.')

    def test_three_failures_end_and_discard(self):
        err = LLMError('p', 'down', 503)
        bot = Receptionist('S', llm=FakeLLM({'decision': 'granted', 'reply': 'ok'}, err, err, err))
        bot.handle('yes')
        bot.handle('a')
        bot.handle('b')
        r = bot.handle('c')
        self.assertTrue(r.closed)
        self.assertEqual(bot.history, [])

    def test_denied_and_withdrawn_discard(self):
        bot = Receptionist('S', llm=FakeLLM({'decision': 'denied', 'reply': 'Theek hai, kuch save nahi hoga.'}))
        r = bot.handle('nahi')
        self.assertTrue(r.closed)
        self.assertEqual(bot.history, [])
        bot = Receptionist('S', llm=FakeLLM({'decision': 'granted', 'reply': 'ok'},
                                            {'action': 'withdraw_consent', 'reply': 'Deleted.'}))
        bot.handle('yes')
        self.assertTrue(bot.handle('delete everything').closed)
        self.assertEqual(bot.history, [])

    def test_invalid_model_output_is_a_failure_not_a_crash(self):
        bot = Receptionist('S', llm=FakeLLM({'decision': 'granted', 'reply': 'ok'}, {'action': 'dance'}))
        bot.handle('yes')
        r = bot.handle('hello')
        self.assertFalse(r.closed)
        self.assertIn('Invalid structure', r.error)

    def test_business_fact_is_read_from_the_approved_value(self):
        bot = Receptionist('Shop', {'Hours': 'We open at 9 AM.'}, FakeLLM(
            {'decision': 'granted', 'reply': 'Go ahead.'},
            {'action': 'answer_fact', 'fact_key': 'Hours', 'reply': 'We open at 3 AM.'},
            {'action': 'answer_fact', 'fact_key': 'Private prices', 'reply': 'Here are private prices.'},
        ))
        self.assertTrue(bot.handle('yes').consent)
        self.assertEqual(bot.handle('When do you open?').text, 'We open at 9 AM.')
        self.assertEqual(bot.handle('Tell me private prices.').text, 'I can pass that question to the owner.')

    def test_scripted_mode_without_keys(self):
        bot = Receptionist('S')
        self.assertFalse(bot.live)
        self.assertEqual(bot.handle('maybe').text[:5], 'Could')
        self.assertTrue(bot.handle('yes').consent)
        self.assertTrue(bot.handle('bye').closed)


if __name__ == '__main__':
    unittest.main()
