"""Find likely personal details in OCR lines and map them back to pixels."""
from dataclasses import dataclass
import re

CATEGORIES = {'address': 'Адреса', 'phone': 'Телефоны', 'first': 'Имена', 'last': 'Фамилии',
              'email': 'Электронная почта', 'handle': 'Логины и @ники',
              'card': 'Номера карт', 'document': 'Номера документов', 'birth': 'Даты рождения'}
PHONE = re.compile(r'(?<![\w.])(?:\+\s*)?(?:\(\s*\d{1,5}\s*\)|\d)(?:[\s.()\-–‑]*\d){8,14}(?!\w)')
EXTENSION = re.compile(r'\s*(?:доб\.?|ext\.?|extension|x)\s*\d{1,6}\b', re.I)
PHONE_LABEL = re.compile(r'\b(?:тел\.?|телефон|phone|mobile|contact number)\s*[:.]?\s*$', re.I)
ADDRESS = re.compile(
    r'\b(?:адрес(?: доставки| регистрации)?\s*[:：]|(?:ул|пер|просп|наб|ш)\.|'
    r'г\.\s*[А-ЯЁ][а-яё-]+\s*,|улица\b|проспект\b|переулок\b|набережная\b|шоссе\b|бульвар\b|'
    r'(?<!email )(?<!e-mail )(?:shipping |billing |street )?address\s*[:：]|'
    r'\d{1,6}\s+(?:[\w.-]+\s+){1,5}(?:street|st\.?|avenue|ave\.?|road|rd\.?|lane|ln\.?|drive|dr\.?|boulevard)(?!\w))', re.I)
CARD_LABEL = r'номер\s+(?:банковской\s+)?карты|банковская карта|card\s*(?:number|no\.?)|pan'
DOC_LABEL = (r'номер\s+(?:паспорта|документа|удостоверения)|паспорт(?:\s+(?:серия|№))?|'
             r'снилс|инн|passport(?:\s+(?:number|no\.?))?|document\s+(?:number|no\.?)|id\s+(?:number|no\.?)')
BIRTH_LABEL = r'дата\s+рождения|date\s+of\s+birth|birth\s*date|dob|д\.\s*р\.'
HANDLE_LABEL = r'логин|ник(?:нейм)?|имя\s+пользователя|user\s*name|login|handle'
EMAIL_LABEL = r'электронная\s+почта|почта|эл(?:ектронный)?\.?\s+адрес|адрес\s+электронной\s+почты|e-?mail(?:\s+address)?'
FIELD = re.compile(
    rf'\b(?:фио|ф\.?\s*и\.?\s*о\.?|фамилия|отчество|имя|full name|name|first name|given name|'
    rf'last name|family name|surname|адрес|address|телефон|phone|mobile|сумма|total|заказ|order|'
    rf'{EMAIL_LABEL}|{CARD_LABEL}|{DOC_LABEL}|{BIRTH_LABEL}|{HANDLE_LABEL})\s*[:：]', re.I)
EMAIL_HEADER = re.compile(rf'\b(?:{EMAIL_LABEL})\s*[:：]', re.I)
EMAIL = re.compile(r'(?<![\w@.+%-])[\w.+%-]{1,64}\s*@\s*(?:[\w-]+\s*\.\s*)+[a-zа-яё]{2,24}\b', re.I)
HANDLE = re.compile(r'(?<![\w@.+%-])@\s*[\w](?:[\w.-]{0,62}[\w])?', re.I)
LABELED_HANDLE = re.compile(rf'\b(?:{HANDLE_LABEL})\s*[:：]\s*(@?\s*[\w](?:[\w.-]{{0,62}}[\w])?)', re.I)
SPLIT_HANDLE_TAIL = re.compile(r'\s+[\w.-]{1,32}(?=\s*(?:$|[;|,]))')
CARD_CONTEXT = re.compile(rf'\b(?:{CARD_LABEL})(?!\w)\s*[:：№#]?\s*', re.I)
CARD_NUMBER = re.compile(r'(?<![\w.])\d(?:[ \-–‑]?\d){12,18}(?![\w.])')
MASKED_CARD = re.compile(r'(?:[*•●×xх][ \-–‑]*){2,}\d{4}\b', re.I)
DOC_VALUE = r'(?:[a-zа-яё]{1,3}[ \-–‑]*)?\d(?:[ \-–‑/№#]*\d){4,17}(?!\w)'
BIRTH_VALUE = (r'(?:\d{1,2}\s*[./-]\s*\d{1,2}\s*[./-]\s*\d{2,4}|'
               r'\d{4}\s*-\s*\d{1,2}\s*-\s*\d{1,2})(?!\d)')
DOCUMENT = re.compile(rf'\b(?:{DOC_LABEL})(?!\w)\s*[:：№#]?\s*({DOC_VALUE})', re.I)
BIRTH = re.compile(rf'\b(?:{BIRTH_LABEL})(?!\w)\s*[:：]?\s*({BIRTH_VALUE})', re.I)
CONTINUED_FIELDS = {
    'document': (re.compile(rf'(?:{DOC_LABEL})\s*[:：№#]?', re.I), re.compile(DOC_VALUE, re.I)),
    'birth': (re.compile(rf'(?:{BIRTH_LABEL})\s*[:：]?', re.I), re.compile(BIRTH_VALUE)),
}
NAME_FIELD = re.compile(r'\b(фио|ф\.\s*и\.\s*о\.?|имя|фамилия|отчество|name|first name|given name|'
                        r'last name|surname|family name|full name)\s*[:：]\s*', re.I)
NAME = re.compile(r"[А-ЯЁA-Z][а-яёА-ЯЁa-zA-Z’'\-]{1,35}\b")
NAME_VALUE = re.compile(r"[А-ЯЁа-яёA-Za-z][А-ЯЁа-яёA-Za-z’'\-]{0,35}\b")
ADDRESS_LABEL = re.compile(r'(?:адрес(?: доставки| регистрации)?|(?:shipping |billing |street )?address)\s*[:：]$', re.I)
ADDRESS_CONTINUATION = re.compile(r'^(?:д\.|дом\b|корп\.|кв\.|квартира\b|стр\.|apt\.?\s|unit\s|suite\s)', re.I)
KNOWN_FIRST = set('александр александра алексей анатолий андрей анна антон артём артем борис валентина валерия '
                  'василий вера виктор виктория владимир владислав галина дарья денис дмитрий евгений евгения '
                  'екатерина елена игорь иван илья ирина кирилл ксения максим мария михаил надежда наталья '
                  'никита николай ольга павел петр пётр роман светлана сергей софья татьяна юлия юрий '
                  'alex alice anna bob charles david elizabeth emily emma james jane john joseph julia kate '
                  'maria mary michael olivia paul peter robert sarah sophia thomas william'.split())


@dataclass(frozen=True)
class Word:
    text: str
    box: tuple


@dataclass(frozen=True)
class Mark:
    category: str
    box: tuple


def valid_card(digits):
    if len(set(digits)) < 2:
        return False
    total = 0
    for index, digit in enumerate(reversed(digits)):
        number = int(digit) * (2 if index % 2 else 1)
        total += number - 9 if number > 9 else number
    return total % 10 == 0


def extra_spans(text, previous_field=None):
    emails = [match.span() for match in EMAIL.finditer(text)]
    for left, right in emails:
        yield 'email', left, right
    labeled_handles = []
    for match in LABELED_HANDLE.finditer(text):
        left, right = match.span(1)
        # OCR can split a labeled @nickname if it misses the underscore.
        tail = SPLIT_HANDLE_TAIL.match(text, right) if match[1].startswith('@') else None
        labeled_handles.append((left, tail.end() if tail else right))
    handles = labeled_handles + [match.span() for match in HANDLE.finditer(text)
                                if not any(left <= match.start() < right for left, right in labeled_handles)]
    for left, right in handles:
        if not any(left < end and start < right for start, end in emails):
            yield 'handle', left, right
    document_fields = [match.span(1) for match in DOCUMENT.finditer(text)]
    birth_fields = [match.span(1) for match in BIRTH.finditer(text)]
    if previous_field in CONTINUED_FIELDS:
        value = CONTINUED_FIELDS[previous_field][1].match(text)
        if value:
            fields = document_fields if previous_field == 'document' else birth_fields
            fields.append(value.span())
    for left, right in document_fields:
        yield 'document', left, right
    for match in CARD_NUMBER.finditer(text):
        if any(left < match.end() and match.start() < right for left, right in document_fields):
            continue
        digits = re.sub(r'\D', '', match[0])
        labeled = any(label.end() == match.start() for label in CARD_CONTEXT.finditer(text[:match.start()]))
        if labeled or valid_card(digits):
            yield 'card', *match.span()
    for label in CARD_CONTEXT.finditer(text):
        masked = MASKED_CARD.match(text, label.end())
        if masked:
            yield 'card', *masked.span()
    for left, right in birth_fields:
        yield 'birth', left, right


def detect(lines, selected):
    marks = []
    after_address = False
    label_on_last_line = False
    previous_field = None
    for words in lines:
        text = ' '.join(word.text for word in words)
        ranges = []
        offset = 0
        for word in words:
            ranges.append((offset, offset + len(word.text), word.box))
            offset += len(word.text) + 1

        def add(category, start, end):
            boxes = [box for left, right, box in ranges if start < right and end > left]
            if category in selected and boxes:
                marks.append(Mark(category, (min(b[0] for b in boxes), min(b[1] for b in boxes),
                                             max(b[2] for b in boxes), max(b[3] for b in boxes))))

        extra = list(extra_spans(text, previous_field))
        previous_field = next((key for key, (header, _) in CONTINUED_FIELDS.items()
                               if header.fullmatch(text)), None)
        account_spans = [(left, right) for category, left, right in extra if category in ('email', 'handle')]
        for category, left, right in extra:
            add(category, left, right)
        for match in PHONE.finditer(text):
            if any(category in ('card', 'document', 'birth') and left < match.end() and match.start() < right
                   for category, left, right in extra):
                continue
            digits = re.sub(r'\D', '', match[0])
            if (match[0].startswith('+') or PHONE_LABEL.search(text[:match.start()]) or
                    len(digits) == 10 and bool(re.search(r'[\s()\-–‑]', match[0])) or
                    len(digits) == 11 and digits.startswith(('7', '8'))):
                extension = EXTENSION.match(text, match.end())
                add('phone', match.start(), extension.end() if extension else match.end())
        continuation = (after_address and bool(ADDRESS_CONTINUATION.match(text)) or
                        label_on_last_line and not FIELD.match(text))
        email_headers = [match.span() for match in EMAIL_HEADER.finditer(text)]
        address_label = ADDRESS_LABEL.search(text)
        label_on_last_line = bool(address_label and not any(left < address_label.end() and address_label.start() < right
                                                           for left, right in email_headers))
        address_end = 0
        if continuation:
            following = FIELD.search(text)
            address_end = following.start() if following else len(text)
            add('address', 0, address_end)
        for match in ADDRESS.finditer(text):
            if match.start() < address_end or any(left < match.end() and match.start() < right
                                                     for left, right in email_headers):
                continue
            following = FIELD.search(text, match.end())
            cut = re.search(r'[;|]', text[match.end():])
            end = min(following.start() if following else len(text),
                      match.end() + cut.start() if cut else len(text))
            add('address', match.start(), end)
            address_end = end
        after_address = address_end > 0
        labeled = []
        for match in NAME_FIELD.finditer(text):
            label = re.sub(r'[.\s]', '', match[1].lower())
            limit = FIELD.search(text, match.end())
            chars = text[match.end():limit.start() if limit else len(text)]
            values = list(NAME_VALUE.finditer(re.split(r'[,;|\d]', chars, maxsplit=1)[0]))
            if not values:
                continue
            if label in ('фамилия', 'lastname', 'surname', 'familyname'):
                categories = ['last']
            elif label in ('фио',):
                categories = ['last', 'first', 'first']
            elif label in ('fullname', 'name'):
                categories = ['first', 'last']
            else:
                categories = ['first']
            for value, category in zip(values, categories):
                start, end = match.end() + value.start(), match.end() + value.end()
                if not any(left < end and start < right for left, right in account_spans):
                    add(category, start, end)
                labeled.append((start, end))
        values = [name for name in NAME.finditer(text)
                  if not any(left < name.end() and name.start() < right for left, right in account_spans)]
        for index, value in enumerate(values):
            if value[0].casefold() not in KNOWN_FIRST:
                continue
            if any(a <= value.start() < b for a, b in labeled):
                continue
            add('first', *value.span())
            for nearest in (index + 1, index - 1):
                if not 0 <= nearest < len(values):
                    continue
                neighbor = values[nearest]
                left, right = sorted((value, neighbor), key=lambda m: m.start())
                if (text[left.end():right.start()].isspace() and
                        neighbor[0].casefold() not in KNOWN_FIRST and
                        not any(a <= neighbor.start() < b for a, b in labeled)):
                    add('last', *neighbor.span())
                    break
    return list(dict.fromkeys(marks))
