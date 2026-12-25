"""Fill in the UN Working Group's official Word form for one case.

communication_form_en.docx is the form published by OHCHR with each
dotted line replaced by a {{token}} and those lines left-aligned; the wording is
unchanged. To update it
when the UN changes the form, put the same tokens in the new file. Only the
standard library is used so that deploying needs no new packages.
"""

import io
import re
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

TEMPLATE = Path(__file__).parent / 'communication_form_en.docx'
BODY = 'word/document.xml'
TOKEN = re.compile(r'\{\{(\w+)\}\}')
NOT_XML = re.compile('[^\t\n\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]')

CHECKED, UNCHECKED = '_X_', '___'
BLANK = '.' * 40


def _date(value):
    return f'{value.day} {value:%B %Y}' if value else ''


def _boxes(prefix, value):
    return {
        f'{prefix}_yes': CHECKED if value == 'yes' else UNCHECKED,
        f'{prefix}_no': CHECKED if value == 'no' else UNCHECKED,
    }


def _was_minor(record):
    born, gone = record.date_of_birth, record.disappearance_date
    if born and gone:
        age = gone.year - born.year - ((gone.month, gone.day) < (born.month, born.day))
    else:
        age = record.age
    if age is None:
        return ''
    return 'yes' if age < 18 else 'no'


def form_values(record):
    """Text for every token. Empty text prints as a dotted line."""
    by_org = record.submitter_role == record.SubmitterRole.ORGANIZATION
    unidentified = record.perpetrator_type == record.PerpetratorType.UNIDENTIFIED

    given_names = record.given_names
    if record.name_original_language:
        given_names += f' (in the original language: {record.name_original_language})'

    when = _date(record.disappearance_date)
    if when and record.date_is_approximate:
        when = f'{record.disappearance_date:%B %Y} (exact day not known)'

    last_seen_date, last_seen_place = record.last_seen_date, record.last_seen_place
    if record.seen_after == 'no':
        last_seen_date = last_seen_place = 'Not seen since, as far as is known.'

    extra = record.additional_information
    if record.age is not None and not record.date_of_birth:
        extra = f'Age at the time of the disappearance: {record.age}.\n{extra}'.strip()

    values = {
        name: getattr(record, name) for name in (
            'family_names', 'aliases', 'occupation', 'father_name', 'mother_name',
            'place_of_birth', 'id_type', 'id_number', 'id_issue_place', 'nationality',
            'address', 'other_address', 'marital_status', 'disappearance_place',
            'circumstances', 'witnesses', 'complaints', 'other_steps',
            'no_action_reason', 'submitter_family_name', 'submitter_given_name',
            'submitter_relationship', 'submitter_contact',
        )
    }
    values |= {
        'given_names': given_names,
        'date_of_birth': _date(record.date_of_birth),
        'id_issue_date': _date(record.id_issue_date),
        'disappearance_date': when,
        'last_seen_date': last_seen_date,
        'last_seen_place': last_seen_place,
        'perpetrators': 'Not identified. See (g).' if unidentified
                        else record.perpetrator_details,
        'state_link': record.perpetrator_details if unidentified else '',
        'additional_information': extra,
        'organization_contact': '\n'.join(filter(None, (
            record.organization_name, record.organization_contact,
        ))) if by_org else '',
        'sex_male': CHECKED if record.gender == 'M' else UNCHECKED,
        'sex_female': CHECKED if record.gender == 'F' else UNCHECKED,
        'sex_other': CHECKED if record.gender == 'O' else UNCHECKED,
        'sex_undisclosed': UNCHECKED,
    }
    values |= _boxes('consent', record.family_consent if by_org else '')
    values |= _boxes('follow_up', record.can_follow_up if by_org else '')
    values |= _boxes('minor', _was_minor(record))
    values |= _boxes('indigenous', record.indigenous)
    values |= _boxes('pregnant', record.pregnant)
    values |= _boxes('confidential', record.keep_name_confidential)
    return values


def printed_text(record):
    """All answers that end up on the form, minus the original-language name."""
    text = '\n'.join(form_values(record).values())
    if record.name_original_language:
        text = text.replace(record.name_original_language, '')
    return text


def _xml(value):
    text = NOT_XML.sub('', value.replace('\r\n', '\n').replace('\r', '\n')).strip()
    return escape(text or BLANK).replace(
        '\n', '</w:t><w:br/><w:t xml:space="preserve">'
    )


def build_document(record):
    """Return the filled form as .docx bytes."""
    values = form_values(record)
    out = io.BytesIO()
    with zipfile.ZipFile(TEMPLATE) as source, \
            zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as target:
        for item in source.infolist():
            data = source.read(item)
            if item.filename == BODY:
                # One pass, so an answer containing {{...}} is never expanded
                data = TOKEN.sub(
                    lambda match: _xml(values[match[1]]), data.decode()
                ).encode()
            target.writestr(item, data)
    return out.getvalue()
