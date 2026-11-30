"""Check configured live conversation and speech services using fictional input."""

import sys

from audio import AudioError, GroqWhisper
from demo import VOICE_SAMPLE
from llm_client import LLMError, build_chain_from_env


def main() -> int:
    chain = build_chain_from_env()
    if not chain.live:
        print('No conversation provider is configured. Fill GROQ_API_KEY in the backend .env.')
        return 1
    prompt = [{'role': 'user', 'content': 'Return only this JSON object: {"ok":true}'}]
    print('Conversation providers: ' + ', '.join(client.name for client in chain.clients))
    try:
        conversation = chain.chat_json(prompt).get('ok') is True
    except LLMError as error:
        conversation = False
        print(f'Conversation check failed (HTTP {error.status or "unavailable"}).')
    try:
        transcript = GroqWhisper.from_env().transcribe(VOICE_SAMPLE.read_bytes())
        speech = bool(transcript.text)
    except AudioError as error:
        speech = False
        print(f'Whisper check failed (HTTP {error.status}).')
    print('Conversation: ' + ('ready' if conversation else 'failed'))
    print('Whisper: ' + ('ready' if speech else 'failed'))
    return 0 if conversation and speech else 1


if __name__ == '__main__':
    sys.exit(main())
