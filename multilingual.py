"""Shared language tags and lossless matching for caller evidence."""

import re
import unicodedata


_LANGUAGE_NAMES = dict(zip(
    ('english hindi hinglish gujarati tamil telugu malayalam kannada punjabi urdu marathi '
     'bengali assamese odia nepali konkani maithili bodo manipuri mizo khasi garo kokborok '
     'nagamese santali sanskrit sindhi kashmiri dogri').split(),
    ('en hi hi gu ta te ml kn pa ur mr bn as or ne kok mai brx mni lus kha grt trp '
     'nag sat sa sd ks doi').split(),
))
_LANGUAGE_NAMES.update(oriya='or', meitei='mni')


def language_tag(value):
    if not isinstance(value, str):
        return None
    value = value.strip().lower().replace('_', '-')
    if value == 'mixed':
        return value
    value = _LANGUAGE_NAMES.get(value, value)
    if not re.fullmatch(r'[a-z]{2,3}(?:-[a-z]{4})?(?:-[a-z]{2}|-[0-9]{3})?', value):
        return None
    parts = value.split('-')
    if len(parts) == 1 or len(parts[-1]) == 4:
        parts.append('in')
    return '-'.join([parts[0], *(part.title() if len(part) == 4 else part.upper()
                                  for part in parts[1:])])


def needs_regional_review(tags, turns):
    if any(tag and tag.split('-')[0] not in {'en', 'hi'} for tag in tags):
        return True
    # These scripts are outside the original English/Hindi/Hinglish path.
    return any(re.search(r'[\u0600-\u06ff\u0980-\u0d7f\u1c50-\u1c7f\uaa00-\uaa5f\uabc0-\uabff]', turn)
               for turn in turns)


def source_span(value, source):
    if value in source:
        return value
    pattern = r'\s+'.join(re.escape(word) for word in value.split())
    match = re.search(pattern, source) if pattern else None
    return match[0] if match else None


def decimal_digits(value):
    return ''.join(str(unicodedata.decimal(char)) if char.isdecimal() else char for char in value)


_NUMERIC_TOKEN = re.compile(r'(?<!\w)[+-]?\d+(?:[.,]\d+)*(?!\d)')
_UNIT_ALIASES = (
    {'unit', 'units', 'यूनिट', 'इकाई', 'એકમ', 'યુનિટ', 'યુનિટ્સ', 'యూనిట్', 'యూనిట్లు',
     'ইউনিট', 'அலகு', 'யூனிட்', 'යුනිට්', 'یونٹ', 'ਯੂਨਿਟ', 'യൂണിറ്റ്', 'ಯುನಿಟ್', 'ୟୁନିଟ୍'},
    {'piece', 'pieces', 'pc', 'pcs', 'पीस', 'ટુકડા', 'ముక్కలు'},
    {'kg', 'kilogram', 'kilograms', 'किलो', 'કિલો', 'కిలో'},
    {'rs', 'inr', 'rupee', 'rupees', '₹', 'रुपये', 'रुपए', 'रुपया'},
)


def number_tokens(text):
    return [match[0] for match in _NUMERIC_TOKEN.finditer(decimal_digits(text))]


def numeric_value(text):
    text = decimal_digits(text).strip()
    if re.fullmatch(r'[+-]?\d{1,3}(?:,\d{2,3})*,\d{3}(?:\.\d+)?', text):
        return text.replace(',', '')
    return text


def measurement_supported(value, unit, source):
    value = numeric_value(value)
    source = decimal_digits(source)
    if not _NUMERIC_TOKEN.fullmatch(value):
        return False
    if unit is None:
        return value in {numeric_value(token) for token in number_tokens(source)}
    unit = unit.casefold()
    units = next((forms for forms in _UNIT_ALIASES if unit in forms), {unit})
    forms = sorted(units, key=lambda form: (-len(form), form))
    unit_pattern = r'\s*(?:-\s*)?(?:' + '|'.join(re.escape(form) for form in forms) + ')'
    for match in _NUMERIC_TOKEN.finditer(source):
        if value != numeric_value(match[0]):
            continue
        suffix = source[match.end():].casefold()
        unit_match = re.match(unit_pattern, suffix)
        if unit_match and (unit_match.end() == len(suffix) or
                           unicodedata.category(suffix[unit_match.end()])[0] not in 'LMN'):
            return True
        if '₹' in units and source[:match.start()].rstrip().endswith('₹'):
            return True
    return False


# Only expand a complete, bounded currency expression. The citation must contain
# the whole amount and currency, including when it quotes part of a longer turn.
_SMALL = {'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6,
          'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10, 'a': 1, 'एक': 1, 'ek': 1}
_SCALE = {'lakh': 100000, 'lakhs': 100000, 'lac': 100000, 'लाख': 100000,
          'crore': 10000000, 'crores': 10000000, 'करोड़': 10000000}
_SCALED = (r'(?P<count>\d{1,6}|' + '|'.join(_SMALL) + r')\s+(?P<scale>'
           + '|'.join(sorted(_SCALE, key=len, reverse=True)) + r')')
_RUPEES = r'(?:rupees?|INR|रुपये|रुपए|रुपया)'
_AMOUNT_WORDS = re.compile(_SCALED, re.I)
_AMOUNT_MENTION = re.compile(
    r'(?:^|[;:!?।]|(?<!\d)[.,]|\b(?:of|worth|lost|paid|received|totalled|totaled|cost|is|was|for)\b)'
    r'\s*(?P<amount>' + _SCALED + r'\s+' + _RUPEES + r')(?!\w)', re.I)


def _scale_amount(match):
    count = match['count'].casefold()
    multiplier = int(count) if count.isdecimal() else _SMALL[count]
    return multiplier * _SCALE[match['scale'].casefold()]


def spoken_rupees_supported(value, unit, quote, turn):
    if unit is not None and unit.casefold() not in _UNIT_ALIASES[-1]:
        return False
    words = _AMOUNT_WORDS.fullmatch(value)
    expected = str(_scale_amount(words)) if words else numeric_value(value)
    for match in _AMOUNT_MENTION.finditer(turn):
        # A fraction or percentage of a sum is a different amount.
        if re.search(r'(?:[%/]|\b(?:percent|percentage|half|quarter|third|fraction|part|portion))'
                     r'\s*$', turn[:match.start()], re.I):
            continue
        if str(_scale_amount(match)) == expected and match['amount'] in quote:
            return True
    return False
