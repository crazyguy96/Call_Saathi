"""Explicitly scripted, key-free fixtures for the simulated CallSaathi demo."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from post_call import (FIRST_CALL_TURN, CallAnalysis, Callback, Evidence, ExtractedTask,
                       Finding, Measurement, apply_analysis_policy)

if TYPE_CHECKING:
    from audio import Transcript
    from storage import Store

VOICE_TEXT = 'Mujhe 100 units chahiye, kal shaam tak.'
QUOTE_TEXT = 'Owner ko bolna quotation bhej de.'
VOICE_SAMPLE = Path(__file__).with_name('demo_assets') / 'hinglish.wav'
CONTACTS = (
    ('contact_demo_family', '+12025550101', 'Meera (Demo Family)', 'family'),
    ('contact_demo_customer', '+12025550102', 'Rahul (Demo Customer)', 'customer'),
)
class DemoWhisper:
    mode = 'scripted_demo'

    def __init__(self):
        self.sample = VOICE_SAMPLE.read_bytes()

    def transcribe(self, wav: bytes) -> Transcript:
        from audio import AudioError, Transcript

        if wav != self.sample:
            raise AudioError(503, 'provider_unavailable',
                             'Use the bundled demo_assets/hinglish.wav sample or configure GROQ_API_KEY.')
        return Transcript(VOICE_TEXT, 'hi-IN')


def demo_transcript() -> list[dict]:
    return [{'turn_index': 3, 'role': 'user', 'content': VOICE_TEXT},
            {'turn_index': 4, 'role': 'assistant', 'content': 'Thank you. Is there anything else?'},
            {'turn_index': 5, 'role': 'user', 'content': QUOTE_TEXT}]


def seed_demo_history(store: Store) -> None:
    """Create fictional examples with the same analysis and storage used by simulated calls."""
    from storage import time_string

    now = datetime.now(ZoneInfo('Asia/Kolkata'))
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    urgent_delivery_time = min(max(midnight, now - timedelta(minutes=12)), midnight + timedelta(hours=17))
    cases = (
        ('sample', 'Rahul (Demo Customer)', now, demo_transcript(), 'ai_handle', False),
        ('urgent_delivery', 'Asha Menon', urgent_delivery_time,
         [{'turn_index': 3, 'role': 'user', 'content': 'I urgently need 25 units delivered by today evening.'}], 'ai_handle', False),
        ('urgent_report', 'Dev Patel', max(midnight, now - timedelta(minutes=45)),
         [{'turn_index': 3, 'role': 'user', 'content': 'This is urgent. The loading bay door is stuck.'}], 'take_message', False),
        ('quotation', 'Neha Gupta', midnight - timedelta(hours=8),
         [{'turn_index': 3, 'role': 'user', 'content': 'Please send me a quotation for the packing supplies. No rush.'}], 'ai_handle', True),
        ('delivery', 'Kabir Rao', midnight - timedelta(hours=13),
         [{'turn_index': 3, 'role': 'user', 'content': 'I need 40 units delivered tomorrow evening.'}], 'ai_handle', True),
        ('hours', 'Isha Kapoor', midnight - timedelta(days=2, hours=7),
         [{'turn_index': 3, 'role': 'user', 'content': 'I wanted to check what time the shop opens on Saturday.'}], 'take_message', True),
    )
    records = []
    for key, name, timestamp, transcript, route, reviewed in cases:
        occurred_at = time_string(timestamp)
        analysis = scripted_recap(transcript, occurred_at)
        if key == 'urgent_delivery':
            analysis = analysis.model_copy(update={
                'tasks': [task.model_copy(update={'priority': 'high'}) for task in analysis.tasks],
            })
        audio = ('audio/wav', VOICE_SAMPLE.read_bytes()) if key == 'sample' else None
        records.append((f'call_demo_{key}', name, occurred_at, transcript, route, reviewed, analysis, audio))
    store.seed_demo(CONTACTS, records)


_ROMAN_HINDI = re.compile(
    r'\b(?:haan|han|nahi|nahin|ji|bilkul|mujhe|chahiye|chahie|mera|meraa|'
    r'kal|shaam|sham|tak|bhej|bolna|dhanyavaad|theek|karo|kijiye|mat)\b', re.I,
)
_ENGLISH = re.compile(
    r"\b(?:i|my|we|yes|no|please|need|want|thank|thanks|bye|send|record|consent|delivery)\b", re.I,
)


def scripted_language(message: str, previous: str | None = None) -> str:
    if re.search(r'[\u0900-\u097f]', message) or _ROMAN_HINDI.search(message):
        return 'hi-IN'
    return 'en-IN' if _ENGLISH.search(message) else previous or 'en-IN'


def _speech_key(message: str) -> str:
    text = unicodedata.normalize('NFKC', message).casefold().replace('’', "'")
    return ' '.join(re.sub(r'[,!.?;:।॥]+', ' ', text).split())


# Whole-utterance matches keep conditional permission and questions from granting consent.
_YES = {
    'yes', 'yes sure', 'sure', 'i consent', 'yes i consent', 'i agree',
    'i agree to the recording', 'yes i agree to the recording', 'yes i agree to recording',
    'yes i agree to save the recording', 'yes you can record', 'yes you can record this call',
    'you can record', 'go ahead and record', 'yes please record', 'yes please',
    'haan', 'han', 'ji haan', 'haan bilkul', 'haan record kar lo', 'haan record kar sakte ho',
    'हाँ', 'हां', 'जी हाँ', 'हाँ रिकॉर्ड कर लीजिए', 'हाँ आप रिकॉर्ड कर सकते हैं',
    'हां रिकॉर्ड कर सकते हो', 'मैं रिकॉर्डिंग के लिए सहमत हूँ',
}
_WITHDRAW = {
    'stop recording', 'stop the recording', 'please stop recording', 'withdraw consent',
    'i withdraw consent', 'i withdraw my consent', "don't record", 'do not record',
    "don't record this call", 'do not record this call', "please don't record",
    'record mat karo', 'recording band karo', 'रिकॉर्ड मत करो', 'रिकॉर्ड मत कीजिए',
    'रिकॉर्डिंग बंद करो', 'रिकॉर्डिंग बंद कीजिए', 'मैं अपनी सहमति वापस लेता हूँ',
}
_NO_ACKS = {'no', 'no thanks', 'nahi', 'nahin', 'नहीं', 'जी नहीं'}
_REFUSALS = _WITHDRAW | {
    "i don't agree", 'i do not agree', 'i do not consent', "i don't consent",
    'i do not agree to the recording', "i don't agree to the recording",
    'record nahi karna', 'रिकॉर्ड नहीं करना',
}
_END = {'bye', 'goodbye', 'end call', 'thank you goodbye', 'thanks bye', 'alvida', 'अलविदा', 'कॉल बंद करो'}
_NAME_QUESTIONS = {
    'en-IN': 'I’ve noted your message. May I know your name?',
    'hi-IN': 'मैंने आपकी बात नोट कर ली है। आपका नाम क्या है?',
}
_FOLLOW_UP_QUESTIONS = {
    'en-IN': 'Is there anything else you’d like to add?',
    'hi-IN': 'क्या आप कुछ और कहना चाहेंगे?',
}
_FOLLOW_UP_YES = {'yes', 'yes please', 'sure', 'haan', 'han', 'ji haan', 'हाँ', 'हां', 'जी हाँ'}
_NO_MESSAGE = _YES | _NO_ACKS | _END | {'ok', 'okay', 'thanks', 'thank you'}


def _refuses_recording(key: str) -> bool:
    return key in _REFUSALS or any(key.removeprefix(prefix) in _REFUSALS
                                   for prefix in ('no ', 'nahi ', 'nahin ', 'नहीं '))


def scripted_consent(message: str, language: str) -> tuple[str, str]:
    key = _speech_key(message)
    if key in _NO_ACKS or _refuses_recording(key):
        return 'denied', ('ठीक है। बातचीत सहेजी नहीं जाएगी।' if language == 'hi-IN'
                          else 'Understood. Nothing will be saved. Goodbye.')
    if key in _YES and '?' not in unicodedata.normalize('NFKC', message):
        return 'granted', ('धन्यवाद। आपका नाम क्या है और मालिक के लिए आप क्या संदेश छोड़ना चाहेंगे?'
                           if language == 'hi-IN' else 'Thanks. Who’s calling, and what would you like me to pass along?')
    return 'unclear', ('क्या मैं यह बातचीत सहेज सकता हूँ?' if language == 'hi-IN'
                       else 'Could you confirm whether I may save this conversation?')


def scripted_call_action(message: str) -> str | None:
    key = _speech_key(message)
    if _refuses_recording(key):
        return 'withdraw'
    if key in _END:
        return 'end'
    return None


_CLAUSE = re.compile(
    r'[!?।॥;\n]+|(?<![ap]\.m)\.(?=\s|$)'
    r'|[, ]+\b(?:and|also|but|aur|lekin)\b\s*(?=(?:please|i |owner|send|deliver|call|mujhe|quote))'
    r'|\s+(?:और|लेकिन)\s+(?=(?:कृपया|मुझे|मालिक|कोटेशन|फोन|कॉल))'
    r'|,\s*(?=(?:please|owner|send|i (?:need|want)|mujhe|मुझे|भेज|मालिक|ओनर|कोटेशन))'
    r'|\s+(?=(?:owner|ओनर|मालिक)\s+(?:ko|को)(?:\s|$))', re.I,
)
_NAME = re.compile(
    r"^(?:my name is|mera+ naam|मेरा नाम)\s+(?P<name>.+?)(?:\s+(?:hai|है))?$", re.I,
)
_NAME_WORD = re.compile(r"[^\W\d_][\w\u0900-\u097f’'-]*", re.UNICODE)
_MESSAGE_START = re.compile(
    r'^(?:i|we|my|our|the|a|an|this|that|please|can|could|would|do|did|is|are|what|when|where|why|how|'
    r'call|tell|ask|send|deliver|need|want|yes|no|mujhe|main|hum|haan|nahi)\b'
    r'|^(?:मैं|हम|मुझे|मेरा|मेरी|कृपया|क्या|हाँ|नहीं)(?:\s|$)', re.I,
)
_MESSAGE_TOPIC = re.compile(r'\b(?:urgent|delivery|order|callback|invoice|appointment|question|problem)\b'
                            r'|ऑर्डर|संदेश|समस्या|डिलीवरी', re.I)
_QUANTITY = re.compile(
    r'(?<![\w.])(?P<value>\d+(?:,\d{3})*(?:\.\d+)?)\s*'
    r'(?P<unit>(?:units?|pieces?|pcs?|sheets?|boxes|kg|kilograms?|sets?)\b'
    r'|(?:यूनिट|इकाइयाँ|इकाई|पीस|शीट|किलो|बॉक्स))', re.I,
)
_ORDER_REQUEST = re.compile(
    r'\b(?:need|want|require|would like|chahiye|chahie)\b|चाहिए|चाहिये', re.I,
)
_DELIVERY = re.compile(
    r'^(?:(?:please|can you|could you|would you)\s+)?(?:deliver|ship|supply)\b'
    r'|(?:कृपया\s+)?(?:डिलीवर|पहुंचा|पहुँचा)\s+(?:कर|दे|दीजिए)', re.I,
)
_QUOTE = re.compile(r'\b(?:quote|quotation)\b|कोटेशन|क्वोटेशन', re.I)
_QUOTE_REQUEST = re.compile(
    r'\b(?:send|share|provide|need|want|chahiye|chahie|bhej|please|can you)\b|भेज|चाहिए|चाहिये|दीजिए|कृपया', re.I,
)
_CALLBACK_REQUEST = re.compile(
    r'\b(?:please call (?:me )?back|call me back|could you call back|need a callback|call back kar)\b'
    r'|वापस\s+(?:कॉल|फोन)|(?:कॉल|फोन)\s+(?:करना|कर दीजिए|करें|कर देना)', re.I,
)
_UNREQUESTED = re.compile(
    r"\b(?:do not|don't|no longer|not needed|not asking|if i|cancel|nahi chahiye|chahiye nahi|mat bhej)\b"
    r'|नहीं\s+चाहिए|चाहिए\s+नहीं|(?<!\S)(?:मत|न)\s+भेज', re.I,
)

_DAY = r'(?:day after tomorrow|tomorrow|today|aaj|kal|आज|कल)'
_PART = r'(?:morning|afternoon|evening|night|subah|dopahar|shaam|sham|raat|सुबह|दोपहर|शाम|रात)'
_CLOCK = r'(?:\d{1,2}(?::[0-5]\d)?\s*(?:a\.?m\.?|p\.?m\.?|baje|बजे)|\d{1,2}:[0-5]\d)'
_DEADLINE = re.compile(
    rf'(?<!\w)(?:{_DAY}(?!\w)(?:\s+(?:at|in the|in|को|की|ki|ke))?'
    rf'(?:\s+{_PART})?(?:\s+(?:at\s+)?{_CLOCK})?(?:\s+{_PART})?(?:\s+(?:tak|तक|से पहले))?'
    rf'|(?:by|before|until)\s+{_CLOCK})(?!\w)', re.I,
)
_TITLES = {'delivery': 'Review requested delivery', 'quotation': 'Send quotation', 'callback': 'Return caller’s call'}
_PURPOSE = {'delivery': 'delivery request', 'quotation': 'quotation request', 'callback': 'callback request'}


@dataclass
class DemoFacts:
    name: Finding | None = None
    message: Evidence | None = None
    requests: dict[str, Evidence] = field(default_factory=dict)
    deadlines: dict[str, Finding] = field(default_factory=dict)
    quantities: dict[tuple[str, str], Measurement] = field(default_factory=dict)


def _deadline(clause: str, evidence: Evidence) -> Finding | None:
    # Repeated or alternative time phrases in the same clause have no clear association.
    matches = list(_DEADLINE.finditer(clause))
    if len(matches) != 1:
        return None
    match = matches[0]
    if re.match(r'\s*(?:or\b|ya\b|या(?:\s|$))', clause[match.end():], re.I):
        return None
    return Finding(text=match[0].strip(), evidence=[evidence])


def _facts(transcript: list[dict]) -> DemoFacts:
    facts = DemoFacts()
    name_answers = {turn['turn_index'] + 1 for turn in transcript
                    if turn['role'] == 'assistant' and turn['content'] in _NAME_QUESTIONS.values()}
    for turn in transcript:
        if turn['role'] != 'user':
            continue
        index, message = turn['turn_index'], turn['content']
        if _speech_key(message) in _NO_MESSAGE or scripted_call_action(message):
            continue
        for position, raw in enumerate(_CLAUSE.split(message)):
            clause = raw.strip(' ,')
            if not clause or len(clause) > 600:
                continue
            source = Evidence(turn_index=index, quote=clause)
            match = _NAME.fullmatch(clause)
            name_expected = (index == FIRST_CALL_TURN and position == 0 or
                             index in name_answers and clause == message.rstrip(' .!।॥'))
            if match or (name_expected and not facts.name and not message.endswith('?')
                         and not _MESSAGE_START.search(clause)
                         and not _MESSAGE_TOPIC.search(clause)
                         and not _QUOTE.search(clause) and not _DEADLINE.search(clause)):
                candidate = match['name'].strip() if match else clause
                parts = candidate.split()
                if len(candidate) <= 100 and 1 <= len(parts) <= 5 and all(
                    _NAME_WORD.fullmatch(word) and not any(char.isdigit() for char in word)
                    for word in parts
                ):
                    facts.name = Finding(text=candidate, evidence=[source])
                    continue
            if facts.message is None:
                facts.message = source
            if _UNREQUESTED.search(clause):
                continue

            quantities = list(_QUANTITY.finditer(clause))
            actions = []
            quote = bool(_QUOTE.search(clause))
            if quote and _QUOTE_REQUEST.search(clause):
                actions.append('quotation')
            elif not quote and (_DELIVERY.search(clause) or (quantities and _ORDER_REQUEST.search(clause))):
                actions.append('delivery')
            if _CALLBACK_REQUEST.search(clause):
                actions.append('callback')
            for action in actions:
                facts.requests.setdefault(action, source)
                if len(actions) == 1 and action not in facts.deadlines:
                    if deadline := _deadline(clause, source):
                        facts.deadlines[action] = deadline
            if actions:
                for quantity in quantities:
                    value, unit = quantity['value'], quantity['unit']
                    digits = ''.join(str(unicodedata.decimal(char)) if char.isdecimal() else char
                                     for char in value)
                    key = (digits.replace(',', ''), unit.casefold())
                    if len(facts.quantities) < 12 and len(value) <= 40:
                        facts.quantities.setdefault(key, Measurement(value=value, unit=unit, evidence=[source]))
    return facts


def scripted_reply(message: str, history: list[dict], language: str, *,
                   message_only: bool = False) -> tuple[str, bool]:
    follow_ups = tuple(_FOLLOW_UP_QUESTIONS.values())
    if any(turn['role'] == 'assistant' and turn['content'].endswith(follow_ups)
           for turn in history):
        if history[-1]['content'].endswith(follow_ups) and _speech_key(message) in _FOLLOW_UP_YES:
            return ('जी, बताइए।' if language == 'hi-IN' else 'Please go ahead.'), False
        return ('कॉल करने के लिए धन्यवाद। अलविदा!' if language == 'hi-IN'
                else 'Thank you for calling. Goodbye!'), True

    transcript = [dict(turn, turn_index=index) for index, turn in
                  enumerate(history[FIRST_CALL_TURN:], FIRST_CALL_TURN)]
    transcript.append({'turn_index': len(history), 'role': 'user', 'content': message})
    facts = _facts(transcript)
    if facts.name is None:
        return _NAME_QUESTIONS[language], False
    if facts.message is None:
        return ('धन्यवाद। मालिक के लिए आपका क्या संदेश है?' if language == 'hi-IN'
                else f'Thank you, {facts.name.text}. What message would you like to leave?'), False
    acknowledgement = ('मैंने आपका संदेश नोट कर लिया है।' if language == 'hi-IN'
                       else f'I’ve noted your message, {facts.name.text}.')
    if message_only:
        goodbye = 'कॉल करने के लिए धन्यवाद। अलविदा!' if language == 'hi-IN' else 'Thank you for calling. Goodbye!'
        return f'{acknowledgement} {goodbye}', True
    return f'{acknowledgement} {_FOLLOW_UP_QUESTIONS[language]}', False


def scripted_recap(transcript: list[dict], occurred_at: str) -> CallAnalysis:
    turns = {turn['turn_index']: turn['content'] for turn in transcript if turn['role'] == 'user'}
    facts = _facts(transcript)
    fallback = next(((index, line) for index, line in turns.items() if _speech_key(line) not in _END),
                    next(iter(turns.items())))
    initial = facts.message or Evidence(turn_index=fallback[0], quote=fallback[1][:300].strip())
    requests = list(dict.fromkeys((source.turn_index, source.quote) for source in facts.requests.values()))
    evidence = [Evidence(turn_index=index, quote=quote) for index, quote in requests]
    points = [Finding(text=source.quote, evidence=[source]) for source in evidence] or [
        Finding(text=initial.quote, evidence=[initial])
    ]
    purpose = (Finding(text=' and '.join(_PURPOSE[action] for action in facts.requests), evidence=evidence)
               if evidence else None)
    tasks = [ExtractedTask(title=_TITLES[action], deadline=facts.deadlines.get(action),
                           priority='normal', evidence=[source]) for action, source in facts.requests.items()]
    summary_head = f'{facts.name.text} called.' if facts.name else 'Caller left a message.'
    details = [
        f'{_TITLES[action]}: “{source.quote[:125]}”.' for action, source in facts.requests.items()
    ] or [f'“{initial.quote}”']
    summary = Finding(
        text=' '.join(['Scripted demo.', summary_head, *details]),
        evidence=[*(facts.name.evidence if facts.name else []), *(evidence or [initial])],
    )
    recap = CallAnalysis(
        summary=summary, important_points=points, caller_name=facts.name, purpose=purpose,
        quantities=list(facts.quantities.values()), amounts=[], deadlines=list(facts.deadlines.values()),
        callback=(Callback(requested=True, details=None, evidence=[facts.requests['callback']])
                  if 'callback' in facts.requests else None),
        urgency=None, tasks=tasks,
    )
    # Reuse Batch 6's evidence checks for urgency and task/deadline association.
    result = apply_analysis_policy(recap, turns, occurred_at)
    return result.model_copy(update={'summary': summary, 'important_points': points})
