"""Provider layer for CallSaathi: OpenAI-compatible chat completions, stdlib only.

Fixes over the first version:
* Sends a real User-Agent. Python's default "Python-urllib/3.x" is rejected by
  Cloudflare (error 1010), which is what Groq returned as HTTP 403.
* Surfaces the provider's error body (with keys redacted) instead of a generic hint.
* Retries transient failures (429/5xx/timeouts) with backoff, honouring Retry-After.
* Asks for JSON mode, and drops optional parameters automatically if the provider
  rejects them with HTTP 400.
* Parses JSON even if the model wraps it in markdown fences.
* Falls back to the next configured provider (e.g. Groq -> Gemini).
* No global state: one LLMChain can be shared by many call sessions / threads.
"""
from __future__ import annotations

import json
import logging
import os
import random
import re
import time
from dataclasses import dataclass, field
from email.utils import parsedate_to_datetime
from typing import Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

log = logging.getLogger('callsaathi.llm')

USER_AGENT = os.getenv('LLM_USER_AGENT', 'CallSaathi/1.0')
RETRYABLE_STATUS = {408, 425, 429, 500, 502, 503, 504}

# Model IDs change often. Override with GROQ_MODEL / GEMINI_MODEL, and run
# diagnose.py to list the IDs your key can actually use.
PRESETS = {
    'groq': dict(base_url='https://api.groq.com/openai/v1', model='openai/gpt-oss-120b',
                 key_env='GROQ_API_KEY', model_env='GROQ_MODEL',
                 extra={'reasoning_effort': 'low'}),
    'gemini': dict(base_url='https://generativelanguage.googleapis.com/v1beta/openai',
                   model='gemini-3.5-flash-lite',
                   key_env='GEMINI_API_KEY', model_env='GEMINI_MODEL',
                   extra={'reasoning_effort': 'low'}),
}

_SECRET_PATTERNS = [re.compile(p) for p in (
    r'Bearer\s+[A-Za-z0-9._\-]+', r'gsk_[A-Za-z0-9]+',
    r'AIza[0-9A-Za-z_\-]{20,}', r'sk-[A-Za-z0-9_\-]{16,}')]


def redact(text, *secrets):
    """Remove API keys from any text before it is printed or logged."""
    text = str(text)
    for secret in secrets:
        if secret:
            text = text.replace(secret, '[REDACTED]')
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub('[REDACTED]', text)
    return text


def _hint(status, body):
    if status == 403 and 'error code: 1010' in body:
        return ('Blocked by Cloudflare (error 1010): the client signature was rejected. '
                'This is not your key or model permission.')
    return {400: 'Bad request: model or parameter not accepted.',
            401: 'API key rejected.',
            403: 'Forbidden: key, model or organisation permission (see body).',
            404: 'Not found: check base URL and model ID.',
            408: 'Request timed out at the provider.',
            429: 'Rate limit or quota exceeded.',
            500: 'Provider internal error.',
            502: 'Provider gateway error.',
            503: 'Provider unavailable or overloaded (usually temporary).',
            504: 'Provider gateway timeout.'}.get(status, 'Provider request failed.')


class LLMError(Exception):
    def __init__(self, provider, message, status=None, detail='', retryable=False, code=None):
        super().__init__(f'[{provider}] {message}')
        self.provider, self.status, self.detail, self.retryable = provider, status, detail, retryable
        self.code = code or (f'http_{status}' if status else 'provider_error')

    def debug(self):
        parts = [str(self)]
        if self.status is not None:
            parts.append(f'status={self.status}')
        if self.detail:
            parts.append(f'body={self.detail[:400]}')
        return ' | '.join(parts)


def extract_json(text) -> Optional[dict]:
    """Return the first JSON object in text, tolerating ```json fences and chatter."""
    if not isinstance(text, str):
        return None
    text = text.strip()
    text = re.sub(r'^```(?:json)?\s*|\s*```$', '', text, flags=re.I).strip()
    for candidate in (text, text[text.find('{'):text.rfind('}') + 1] if '{' in text else ''):
        try:
            obj = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(obj, dict):
            return obj
    return None


@dataclass
class LLMConfig:
    name: str
    api_key: str = field(repr=False)
    model: str = ''
    base_url: str = ''
    extra_body: dict = field(default_factory=dict)
    timeout: float = 20.0
    max_attempts: int = 3

    def __post_init__(self):
        url = urlparse(self.base_url)
        local = url.hostname in {'localhost', '127.0.0.1'}
        if (not url.hostname or url.username or url.password or url.query or url.fragment
                or (url.scheme != 'https' and not (local and url.scheme == 'http'))):
            raise ValueError('Base URL must be https (http only for localhost) '
                             'with no credentials or query string.')
        self.base_url = self.base_url.rstrip('/')


class LLMClient:
    def __init__(self, cfg: LLMConfig):
        self.cfg = cfg

    @property
    def name(self):
        return self.cfg.name

    def _post(self, payload):
        req = Request(self.cfg.base_url + '/chat/completions',
                      data=json.dumps(payload).encode('utf-8'), method='POST',
                      headers={'Authorization': 'Bearer ' + self.cfg.api_key,
                               'Content-Type': 'application/json',
                               'Accept': 'application/json',
                               'User-Agent': USER_AGENT})
        with urlopen(req, timeout=self.cfg.timeout) as response:
            try:
                return json.load(response)
            except ValueError:
                raise LLMError(self.name, 'Provider returned an invalid JSON response.',
                               retryable=True) from None

    def _http_error(self, exc: HTTPError):
        try:
            body = exc.read().decode('utf-8', 'replace')[:1500]
        except Exception:  # body may be unreadable
            body = ''
        body = redact(body, self.cfg.api_key)
        try:
            code = json.loads(body).get('error', {}).get('code')
        except (ValueError, AttributeError):
            code = None
        if code not in ('json_validate_failed', 'rate_limit_exceeded'):
            code = None
        return LLMError(self.name, _hint(exc.code, body), exc.code, body,
                        exc.code in RETRYABLE_STATUS, code)

    def _parse(self, data):
        try:
            choice = data['choices'][0]
            content = choice['message'].get('content')
            finish = choice.get('finish_reason')
        except (KeyError, IndexError, TypeError, AttributeError):
            raise LLMError(self.name, 'Unexpected response shape',
                           detail=redact(json.dumps(data)[:300], self.cfg.api_key))
        if not isinstance(content, str) or not content.strip():
            raise LLMError(self.name, f'Empty reply (finish_reason={finish}). Reasoning models '
                           'can spend the whole token budget thinking.', retryable=True)
        obj = extract_json(content)
        if obj is None:
            raise LLMError(self.name, 'Reply was not a JSON object',
                           detail=redact(content[:300], self.cfg.api_key), retryable=True)
        return obj

    def chat_json(self, messages) -> dict:
        """One JSON-object completion. Raises LLMError with a redacted, useful message."""
        base = {'model': self.cfg.model, 'messages': messages}
        optional = {'response_format': {'type': 'json_object'}, **self.cfg.extra_body}
        degraded, repaired, last = False, False, None
        for attempt in range(1, self.cfg.max_attempts + 1):
            payload = base if degraded else {**base, **optional}
            delay = 0.5 * 2 ** (attempt - 1) + random.random() * 0.3
            try:
                return self._parse(self._post(payload))
            except HTTPError as exc:
                last = self._http_error(exc)
                if last.code == 'json_validate_failed':
                    if not repaired and attempt < self.cfg.max_attempts:
                        repaired = True
                        base['messages'] = [
                            {'role': 'system', 'content': 'Return a single valid JSON object matching the requested fields. '
                             'Escape quotation marks and newlines inside JSON strings. Write only the JSON object.'},
                            *messages,
                        ]
                        log.warning('%s rejected the generated JSON, retrying with explicit JSON guidance.', self.name)
                        continue
                    raise last from None
                if exc.code == 400 and not degraded:
                    degraded = True  # retry at once without response_format / extras
                    log.warning('%s rejected optional params, retrying without them.', self.name)
                    continue
                retry_after = exc.headers.get('Retry-After') if exc.headers else None
                if retry_after:
                    try:
                        delay = int(retry_after) if retry_after.isdigit() else max(
                            0, parsedate_to_datetime(retry_after).timestamp() - time.time()
                        )
                    except (ValueError, OverflowError):
                        pass
                    if delay > 5:
                        raise last from None
            except LLMError as exc:
                last = exc
            except (URLError, OSError) as exc:  # URLError, timeouts, resets
                reason = getattr(exc, 'reason', exc)
                last = LLMError(self.name, f'Connection problem: {type(reason).__name__}',
                                detail=redact(reason, self.cfg.api_key), retryable=True)
            if not last.retryable:
                raise last
            if attempt < self.cfg.max_attempts:
                log.warning('%s attempt %d failed (%s); retrying in %.1fs',
                            self.name, attempt, str(last), delay)
                time.sleep(delay)
        raise last

    def ping(self):
        """Startup check. Returns (ok, message)."""
        try:
            self.chat_json([{'role': 'user', 'content': 'Return a JSON object: {"ok": true}'}])
            return True, f'{self.name}: OK ({self.cfg.model})'
        except LLMError as exc:
            return False, f'{self.name}: FAILED ({self.cfg.model}) {exc.debug()}'


class LLMChain:
    """Tries providers in order; one shared, thread-safe object for all calls."""

    def __init__(self, clients):
        self.clients = list(clients)

    @property
    def live(self):
        return bool(self.clients)

    def chat_json(self, messages) -> dict:
        errors = []
        for client in self.clients:
            try:
                return client.chat_json(messages)
            except LLMError as exc:
                errors.append(exc)
                log.warning('provider %s failed, trying next: %s', client.name, exc)
        last = errors[-1] if errors else None
        raise LLMError('chain', 'All providers failed: ' + '; '.join(str(e) for e in errors),
                       last.status if last else None,
                       ' || '.join(e.detail[:200] for e in errors if e.detail),
                       code=last.code if last else None)


def config_from_env(name) -> Optional[LLMConfig]:
    """Build a provider config from environment variables, or None if no key is set."""
    if name == 'custom':
        key, model = os.getenv('LLM_API_KEY', ''), os.getenv('LLM_MODEL', '')
        if not (key and model):
            return None
        extra = json.loads(os.getenv('LLM_EXTRA_JSON', '{}'))
        return LLMConfig('custom', key, model,
                         os.getenv('LLM_BASE_URL', 'https://api.openai.com/v1'), extra)
    preset = PRESETS.get(name)
    key = os.getenv(preset['key_env'], '').strip() if preset else ''
    if not key:
        return None
    extra = json.loads(os.getenv(name.upper() + '_EXTRA_JSON', 'null') or 'null') or dict(preset['extra'])
    return LLMConfig(name, key, os.getenv(preset['model_env'], preset['model']),
                     preset['base_url'], extra)


def preset_config(name, api_key, model=None) -> LLMConfig:
    preset = PRESETS[name]
    return LLMConfig(name, api_key, model or preset['model'], preset['base_url'],
                     dict(preset['extra']))


def build_chain_from_env(order=None) -> LLMChain:
    """Order comes from the argument or LLM_PROVIDERS (default: groq,gemini,custom)."""
    names = order or [n.strip() for n in
                      os.getenv('LLM_PROVIDERS', 'groq,gemini,custom').split(',') if n.strip()]
    configs = [config_from_env(n) for n in names]
    return LLMChain(LLMClient(c) for c in configs if c)
