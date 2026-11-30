"""Decode, transcribe and assemble bounded caller audio without writing temp files."""

from __future__ import annotations

import os
import sys
import wave
from array import array
from dataclasses import dataclass, field
from io import BytesIO

import av
import httpx

from llm_client import USER_AGENT
from multilingual import language_tag

MAX_AUDIO_BYTES = 10 * 1024 * 1024
SAMPLE_RATE = 16_000
MAX_CLIP_PCM = SAMPLE_RATE * 2 * 60
MAX_CALL_PCM = SAMPLE_RATE * 2 * 300
MAX_PENDING_AUDIO = 64 * 1024 * 1024
MEDIA_FORMATS = {
    'audio/webm': 'matroska,webm',
    'audio/ogg': 'ogg',
    'audio/mp4': 'mov',
    'audio/wav': 'wav',
}
CODECS = {
    'audio/webm': {'opus', 'vorbis'},
    'audio/ogg': {'opus', 'vorbis', 'flac'},
    'audio/mp4': {'aac', 'alac', 'opus', 'mp3'},
    'audio/wav': set(),
}
GROQ_AUDIO_URL = 'https://api.groq.com/openai/v1/audio/transcriptions'


class AudioError(ValueError):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code = status, code


def oversized() -> AudioError:
    return AudioError(413, 'audio_too_large', 'Audio must be at most 10 MiB per request.')


def unclear(message: str = 'Could not understand the audio. Try recording again.') -> AudioError:
    return AudioError(422, 'unclear_audio', message)


def audio_type(content_type: str) -> str:
    media_type = content_type.partition(';')[0].strip().lower()
    if media_type not in MEDIA_FORMATS:
        raise AudioError(415, 'unsupported_media_type', 'Use WebM, Ogg, MP4, or WAV audio.')
    return media_type


def _matches_container(blob: bytes, media_type: str) -> bool:
    if media_type == 'audio/wav':
        return blob[:4] in (b'RIFF', b'RF64') and blob[8:12] == b'WAVE'
    if media_type == 'audio/webm':
        return blob.startswith(b'\x1a\x45\xdf\xa3') and b'webm' in blob[:256]
    if media_type == 'audio/ogg':
        return blob.startswith(b'OggS')
    return blob[4:8] == b'ftyp'


def decode_audio(blob: bytes, media_type: str, *, require_speech: bool = True) -> bytes:
    """Return validated mono 16 kHz PCM from a seekable, memory-only source."""
    if len(blob) > MAX_AUDIO_BYTES:
        raise oversized()
    if not _matches_container(blob, media_type):
        raise unclear('The audio does not match its Content-Type or could not be decoded.')

    pcm = bytearray()

    def append_frame(frame):
        bytes_used = frame.samples * 2
        if len(pcm) + bytes_used > MAX_CLIP_PCM:
            raise unclear('Record at most 60 seconds of audio per turn.')
        pcm.extend(bytes(frame.planes[0])[:bytes_used])

    try:
        with av.open(BytesIO(blob), format=MEDIA_FORMATS[media_type], mode='r',
                     options={'protocol_whitelist': 'pipe', 'max_streams': '1'}) as source:
            if len(source.streams) != 1 or len(source.streams.audio) != 1:
                raise unclear('Upload an audio-only file with one audio stream.')
            stream = source.streams.audio[0]
            codec = stream.codec_context.name
            if codec not in CODECS[media_type] and not (media_type == 'audio/wav' and codec.startswith('pcm_')):
                raise unclear('Use a browser recording or a PCM WAV file.')
            # Prevent a tiny malformed container from requesting an extreme decode/resample rate.
            if not 1 <= stream.codec_context.channels <= 8 or not 8_000 <= stream.codec_context.sample_rate <= 192_000:
                raise unclear('Use an audio file with a standard sample rate and channel count.')
            resampler = av.AudioResampler(format='s16', layout='mono', rate=SAMPLE_RATE)
            for decoded in source.decode(stream):
                for frame in resampler.resample(decoded):
                    append_frame(frame)
            for frame in resampler.resample(None):
                append_frame(frame)
    except (av.error.FFmpegError, ValueError, EOFError) as exc:
        if isinstance(exc, AudioError):
            raise
        raise unclear('The audio file could not be decoded. Try recording it again.') from None

    if not pcm:
        raise unclear('The recording contains no audio.')
    if not require_speech and sys.byteorder == 'little':
        return bytes(pcm)
    samples = array('h')
    samples.frombytes(pcm)
    if require_speech and len(samples) < SAMPLE_RATE // 4:
        raise unclear('Record at least a quarter second of clear speech.')
    # PyAV emits native-endian s16. WAV requires little-endian PCM.
    if sys.byteorder != 'little':
        samples.byteswap()
        pcm = bytearray(samples.tobytes())
        samples.byteswap()
    if require_speech:
        mean = sum(samples) / len(samples)
        if sum((value - mean) ** 2 for value in samples) / len(samples) < 60 ** 2:
            raise unclear('The recording is silent or too quiet. Speak closer to the microphone.')
    return bytes(pcm)


def wav_bytes(chunks: list[bytes]) -> bytes:
    buffer = BytesIO()
    with wave.open(buffer, 'wb') as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(SAMPLE_RATE)
        writer.setnframes(sum(map(len, chunks)) // 2)
        for chunk in chunks:
            writer.writeframesraw(chunk)
    return buffer.getvalue()


@dataclass
class PendingRecording:
    pcm: list[bytes] = field(default_factory=list, repr=False)
    first_original: tuple[str, bytes] | None = field(default=None, repr=False)
    pcm_size: int = 0

    @property
    def size(self) -> int:
        return self.pcm_size + (len(self.first_original[1]) if self.first_original else 0)

    def add(self, media_type: str, original: bytes, pcm: bytes) -> None:
        self.first_original = None if self.pcm else (media_type, original)
        self.pcm.append(pcm)
        self.pcm_size += len(pcm)

    def playback(self) -> tuple[str, bytes] | None:
        if self.first_original:
            return self.first_original
        if self.pcm:
            return 'audio/wav', wav_bytes(self.pcm)
        return None


@dataclass(frozen=True)
class Transcript:
    text: str
    language: str | None


def _transcription_language(detected: object, text: str) -> str | None:
    tag = language_tag(detected)
    if tag and tag not in {'en-IN', 'hi-IN', 'mixed'}:
        return tag
    if any('\u0900' <= char <= '\u097f' for char in text):
        return 'hi-IN'
    return 'hi-IN' if tag == 'mixed' else tag


def _number(segment: dict, key: str, default: float) -> float:
    value = segment.get(key)
    return value if type(value) in (int, float) else default


def parse_transcription(payload: dict) -> Transcript:
    text = payload.get('text')
    if not isinstance(text, str) or not any(c.isalnum() for c in text):
        raise unclear()
    segments = payload.get('segments')
    if isinstance(segments, list):
        usable = any(
            isinstance(segment, dict)
            and _number(segment, 'no_speech_prob', 0) < 0.60
            and _number(segment, 'avg_logprob', 0) >= -1.0
            and _number(segment, 'compression_ratio', 0) <= 2.4
            for segment in segments
        )
        if not usable:
            raise unclear('Speech was too unclear or noisy. Try recording in a quieter place.')
    return Transcript(text.strip(), _transcription_language(payload.get('language'), text))


class GroqWhisper:
    mode = 'live'

    def __init__(self, *, api_key: str, model: str, transport: httpx.BaseTransport | None = None):
        self._api_key = api_key
        self.model = model
        self._transport = transport

    @classmethod
    def from_env(cls):
        return cls(api_key=os.getenv('GROQ_API_KEY', '').strip(),
                   model=os.getenv('GROQ_WHISPER_MODEL', '').strip() or 'whisper-large-v3')

    def transcribe(self, wav: bytes) -> Transcript:
        if not self._api_key:
            raise AudioError(503, 'provider_unavailable', 'Configure GROQ_API_KEY to transcribe audio.')
        try:
            with httpx.Client(timeout=30, follow_redirects=False, transport=self._transport) as client:
                response = client.post(
                    GROQ_AUDIO_URL,
                    headers={'Authorization': f'Bearer {self._api_key}', 'User-Agent': USER_AGENT},
                    data={'model': self.model, 'response_format': 'verbose_json', 'temperature': '0'},
                    files={'file': ('recording.wav', wav, 'audio/wav')},
                )
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError):
            raise AudioError(503, 'provider_unavailable',
                             'The transcription provider is unavailable. Please retry shortly.') from None
        if not isinstance(payload, dict) or 'text' not in payload:
            raise AudioError(503, 'provider_unavailable', 'The transcription provider returned an invalid response.')
        return parse_transcription(payload)
