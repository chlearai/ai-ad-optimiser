"""Bhago display names. The run UUID remains the internal identity."""
import datetime as dt
import json
import re

START = dt.date(2026, 12, 31)
MONTHS = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split()


def label(day, code, ordinal=1):
    if code not in ('LC', 'PR', 'IR', 'LCT', 'PRT') or ordinal < 1:
        raise ValueError('Unknown campaign type or sequence')
    base = f'{day.day:02}{MONTHS[day.month-1]}{day.year%100:02}_{code}'
    return base if ordinal == 1 else f'{base}_{ordinal:02}'


def matches(name, day, code):
    return bool(re.fullmatch(label(day, code) + r'(?:_[0-9]{2,})?', name))


def reserve(cur, day, code, run_id):
    # Caller holds the Bhago account lock. Re-reading a preview reuses its number.
    key = f'bhago:18:campaign-names:{day}:{code}'
    cur.execute('SELECT value FROM app_settings WHERE key=%s FOR UPDATE', (key,))
    row = cur.fetchone()
    ids = json.loads(row[0]) if row else []
    if run_id not in ids:
        ids.append(run_id)
        if row:
            cur.execute('UPDATE app_settings SET value=%s, updated_at=NOW() WHERE key=%s', (json.dumps(ids),key))
        else:
            cur.execute('INSERT INTO app_settings(key,value,created_at,updated_at) VALUES(%s,%s,NOW(),NOW())', (key,json.dumps(ids)))
    return label(day, code, ids.index(run_id)+1)


def preview_name(day, run, test, connect):
    payment = run['calling_type']=='payment'
    if day < START:
        name = (f'Payment_Reminder_{day}' if payment else
                f"Lead_Calling_{run['start_date'] or day}_to_{run['end_date'] or day}_{day}")
        return name + ('_TEST' if test else '') + '_' + run['id'][:8]
    code = 'IR' if run['calling_type']=='iride' else ('PR' if payment else 'LC') + ('T' if test else '')
    with connect() as db, db.cursor() as cur:
        cur.execute('SELECT id FROM accounts WHERE id=18 FOR UPDATE')
        return reserve(cur,day,code,run['id'])
