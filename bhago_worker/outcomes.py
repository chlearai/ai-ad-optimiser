"""Idempotent call-history reconciliation and exact-row Google result writes."""
import collections
import csv
import datetime as dt
import hashlib
import io
import json
import re
import uuid
from pathlib import Path
from openpyxl.utils import get_column_letter
from google_access import READ_ONLY_WORKBOOKS, SheetsWriter, google_session, a1

COMMON = ['Call ID','Campaign Name','Called At (IST)','Call Status','Duration (seconds)',
          'Outcome','Call Summary','Callback At','Recording Link']
EXTRA = {'lead':['Interest Level','Qualified For Followup'],
         'payment':['Payment Commitment','Promised Payment Date','Promised Amount']}
EMPTY = {'', '-', 'null', 'none', 'unknown'}
TERMINAL = {'ended','completed','failed','busy','no-answer','no_answer','unanswered','cancelled','canceled','not_connected','not connected'}
CALL_FIELDS = {'Session ID','Campaign Name','Time','Status','Duration','End Reason','Outcome','Call Summary',
               'Callback Time','Recording URL','Interest Level','qualified_for_followup',
               'call_disposition','payment_commitment_status','promised_payment_date','promised_amount','WhatsApp Delivery Status',
               'payment_declined_reason'}


def merge_calls(prior, current):
    """Retain only approved outcome fields; Session IDs deduplicate across campaigns/days."""
    found={r['Session ID']:{k:v for k,v in r.items() if k in CALL_FIELDS} for r in prior+current}
    return sorted(found.values(),key=lambda r:(r['Time'],r['Session ID']))


def calls_complete(calls, kind):
    return len(calls)>=2 or any(c.get('Status','').casefold() in ('ended','completed') and
        result_values(c,kind)['Duration (seconds)'] not in (0,'') for c in calls)


def lead_has_connected(calls):
    # A connected status remains a connection even if duration telemetry is missing/zero.
    return any(c.get('Status','').casefold() in ('ended','completed') or
               result_values(c,'lead')['Duration (seconds)'] not in (0,'') for c in calls)


def lead_is_unconnected(calls):
    """Only explicit no-answer, busy or declined evidence may authorize a repeat."""
    if not calls or lead_has_connected(calls):return False
    statuses={'busy','no-answer','no_answer','unanswered','declined'}
    reasons={'no answer','no_answer','unanswered','busy','declined','call declined','callee declined','dial_no_answer','dial_busy','user_declined'}
    return all(c.get('Status','').casefold() in statuses or
               (c.get('Status','').casefold()=='failed' and
                str(c.get('End Reason','')).strip().casefold() in reasons) for c in calls)


def lead_phone_key(phone):
    digits=re.sub(r'\D','',phone)[-10:]
    if len(digits)!=10:raise ValueError('Invalid lead phone history identity')
    return 'bhago:18:lead-phone:'+hashlib.sha256(digits.encode()).hexdigest()


def load_lead_phone_history():
    from insightdesk_bridge import connect
    from credential_store import cipher
    with connect() as db,db.cursor() as cur:
        cur.execute('SELECT value FROM app_settings WHERE key LIKE %s',('bhago:18:lead-phone:%',))
        codec=cipher();records=[json.loads(codec.decrypt(v.encode())) for (v,) in cur.fetchall()]
    return {r['phone']:r['calls'] for r in records}


def remember_lead_phone_history(history):
    """Append immutable call IDs per normalized phone, independently of editable source rows."""
    from insightdesk_bridge import connect,now
    from credential_store import cipher
    from psycopg2.extras import execute_values
    items={lead_phone_key(p):{'phone':'+91'+re.sub(r'\D','',p)[-10:],'calls':merge_calls(cs,[])}
           for p,cs in history.items() if cs}
    if not items:return
    codec=cipher()
    with connect() as db,db.cursor() as cur:
        cur.execute('SELECT pg_advisory_xact_lock(%s)',(184183,))
        cur.execute('SELECT key,value FROM app_settings WHERE key = ANY(%s)',(list(items),))
        for key,value in cur.fetchall():
            old=json.loads(codec.decrypt(value.encode()))
            items[key]['calls']=merge_calls(old.get('calls',[]),items[key]['calls'])
        payload=[(k,codec.encrypt(json.dumps(dict(v,updated_at=now())).encode()).decode()) for k,v in items.items()]
        execute_values(cur,'INSERT INTO app_settings(key,value,created_at,updated_at) VALUES %s ON CONFLICT(key) DO UPDATE SET value=EXCLUDED.value,updated_at=NOW()',
                       payload,template='(%s,%s,NOW(),NOW())')


def clean(value):
    value = str(value or '').strip()
    return '' if value.casefold() in EMPTY else value


def parse_export(text):
    """Repair only the observed unquoted dynamic 'city, Area, Town' header."""
    records = list(csv.reader(io.StringIO(text.lstrip('\ufeff'))))
    if not records:
        return []
    headers = records.pop(0)
    widths = {len(r) for r in records if r}
    if widths and widths != {len(headers)}:
        for i in range(len(headers)-2):
            if [h.strip().casefold() for h in headers[i:i+3]] == ['city','area','town'] and widths == {len(headers)-2}:
                headers[i:i+3] = ['city, Area, Town']
                break
        if widths != {len(headers)}:
            raise ValueError('Samvaad export columns changed; no results will be mapped until reviewed.')
    rows = []
    for fields in records:
        if not fields:
            continue
        row = dict(zip(headers, fields))
        if row.get('Direction','').casefold() != 'outbound':
            continue
        if not clean(row.get('Session ID')) or not clean(row.get('Campaign Name')):
            continue
        # Only the approved outbound callers; inbound/support records are never written.
        if re.sub(r'\D','',row.get('From Number','')) not in ('918069458173','918069458175'):
            continue
        # Explicit lead-only extraction fields avoid collision with Samvaad's built-in columns.
        if re.sub(r'\D','',row.get('From Number',''))=='918069458173':
            if clean(row.get('lead_callback_at_ist')):
                row['Callback Time']=clean(row['lead_callback_at_ist'])
            requested=clean(row.get('lead_callback_requested')).casefold()
            if requested in ('yes','true','1'):
                row['call_disposition']='callback_requested'
            elif requested in ('no','false','0'):
                row['Callback Time']=''
                if clean(row.get('call_disposition')).casefold()=='callback_requested':row['call_disposition']=''
        rows.append(row)
    return rows


def result_values(row, kind):
    minutes = str(row.get('Duration','0')).split(':')
    try:
        seconds = sum(int(n) * 60**i for i,n in enumerate(reversed(minutes)))
    except ValueError:
        seconds = ''
    outcome = clean(row.get('Interest Level')) if kind == 'lead' else clean(row.get('call_disposition')) or clean(row.get('payment_commitment_status'))
    values = {'Call ID':clean(row.get('Session ID')), 'Campaign Name':clean(row.get('Campaign Name')),
              'Called At (IST)':clean(row.get('Time')), 'Call Status':clean(row.get('Status')),
              'Duration (seconds)':seconds,'Outcome':outcome or clean(row.get('Outcome')),
              'Call Summary':clean(row.get('Call Summary')), 'Callback At':clean(row.get('Callback Time')),
              'Recording Link':clean(row.get('Recording URL'))}
    if kind == 'lead':
        values.update({'Interest Level':clean(row.get('Interest Level')),
                       'Qualified For Followup':clean(row.get('qualified_for_followup'))})
    else:
        # An outstanding amount is NOT a promised amount, and a paid claim is not proof of payment.
        values.update({'Payment Commitment':clean(row.get('payment_commitment_status')),
                       'Promised Payment Date':clean(row.get('promised_payment_date')),
                       'Promised Amount':clean(row.get('promised_amount'))})
    return values


def columns(kind, attempt_limit=2):
    if attempt_limit not in (2,3) or (attempt_limit==3 and kind!='lead'):
        raise ValueError('Unsupported result attempt limit')
    return ['Bhago Row ID'] + [f'Attempt {i} - {field}' for i in range(1,attempt_limit+1) for field in COMMON+EXTRA[kind]] + ['Bhago Last Synced At']


def schema(writer, ref, kind, attempt_limit=2):
    sid = ref['spreadsheet_id']
    cache=getattr(writer,'_bhago_schemas',{})
    cache_key=(sid,ref['sheet_id'],kind,attempt_limit)
    if cache_key in cache:return cache[cache_key]
    if not writer.can_edit(sid):
        raise ValueError('This source has no Editor access; no campaign will be started.')
    meta = writer.metadata(sid)
    sheet = next((s for s in meta['sheets'] if s['properties']['sheetId'] == ref['sheet_id']), None)
    if not sheet:
        raise ValueError('Source tab no longer exists.')
    props = sheet['properties']; title = props['title']; width = props['gridProperties']['columnCount']
    headers = writer.values(sid, [a1(title,f'A1:{get_column_letter(width)}1')])[0]
    headers = list(headers[0]) if headers else []
    if len(set(h for h in headers if h)) != len([h for h in headers if h]):
        raise ValueError('Duplicate source column names need review before result updates.')
    missing = [c for c in columns(kind,attempt_limit) if c not in headers]
    targets=[i for i,h in enumerate(headers) if h in columns(kind,attempt_limit)]+list(range(width,width+len(missing)))
    for protection in sheet.get('protectedRanges', []):
        area=protection.get('range',{})
        if protection.get('requestingUserCanEdit') is False and any(area.get('startColumnIndex',0)<=i<area.get('endColumnIndex',width+len(missing)) for i in targets):
            raise ValueError('The result columns are protected against this Google account; calling is held for review.')
    if missing:
        # Append after the existing grid: no source formula, value or blank-header column is overwritten.
        start = width
        writer.request('POST', sid, ':batchUpdate', json={'requests':[{'appendDimension':{'sheetId':ref['sheet_id'],'dimension':'COLUMNS','length':len(missing)}}]})
        writer.write(sid,[{'range':a1(title,f'{get_column_letter(start+1)}1:{get_column_letter(start+len(missing))}1'),'values':[missing]}])
        headers += ['']*(start-len(headers)) + missing
        # Format only the added output area; client columns and row heights stay untouched.
        writer.request('POST',sid,':batchUpdate',json={'requests':[
            {'repeatCell':{'range':{'sheetId':ref['sheet_id'],'startRowIndex':0,'endRowIndex':1,'startColumnIndex':start,'endColumnIndex':start+len(missing)},'cell':{'userEnteredFormat':{'backgroundColor':{'red':0.07,'green':0.2,'blue':0.3},'textFormat':{'bold':True,'fontSize':10,'foregroundColor':{'red':1,'green':1,'blue':1}},'wrapStrategy':'CLIP'}},'fields':'userEnteredFormat'}},
            {'updateDimensionProperties':{'range':{'sheetId':ref['sheet_id'],'dimension':'COLUMNS','startIndex':start,'endIndex':start+len(missing)},'properties':{'pixelSize':280},'fields':'pixelSize'}}]})
    result=title, {str(h):i for i,h in enumerate(headers) if h}
    cache[cache_key]=result;writer._bhago_schemas=cache
    return result


def identity_matches(row, recipient, indices):
    from insightdesk_bridge import mobile, normalized
    try:
        source_name = row[indices[1]] if indices[1] is not None and indices[1] < len(row) else None
        if mobile(row[indices[0]]) != recipient['phone'] or normalized(str(source_name or '').strip() or 'Customer') != normalized(recipient['name']):
            return False
        if recipient.get('sourceDate'):
            from insightdesk_bridge import lead_date
            from openpyxl.utils.datetime import from_excel
            if indices[3] is None:
                return False
            value = row[indices[3]]
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                value = from_excel(value)
            if lead_date(value).isoformat() != recipient['sourceDate']:
                return False
        return True
    except (ValueError, IndexError, OverflowError):
        return False


def bind_read_only_row(recipient):
    ref = recipient['source_ref']
    identity = f"{ref['spreadsheet_id']}:{ref['sheet_id']}:{signature(recipient)}"
    ref['row_id'] = 'readonly:' + hashlib.sha256(identity.encode()).hexdigest()


def bind_rows(recipients, kind, writer, skip_duplicate_ids=False):
    """Assign a durable row UUID before dialing, with re-read identity checks."""
    from insightdesk_bridge import field_indices
    grouped = collections.defaultdict(list);accepted=[]
    for recipient in recipients:
        ref = recipient.get('source_ref')
        if not ref or ref.get('source') == 'qwqer':
            raise ValueError('Source-row provenance is missing or suspended. Reread the source before calling.')
        if ref['spreadsheet_id'] in READ_ONLY_WORKBOOKS:
            bind_read_only_row(recipient)
            accepted.append(recipient)
            continue
        grouped[(ref['spreadsheet_id'],ref['sheet_id'])].append(recipient)
    for group in grouped.values():
        ref=group[0]['source_ref']; title, mapping=schema(writer,ref,kind); width=max(mapping.values())+1
        ranges=[a1(title,f'A{r["source_ref"]["row"]}:{get_column_letter(width)}{r["source_ref"]["row"]}') for r in group]
        current=writer.values(ref['spreadsheet_id'],ranges,serial_dates=True)
        headers=writer.values(ref['spreadsheet_id'],[a1(title,f'A1:{get_column_letter(width)}1')])[0][0]
        indices=field_indices(headers,{'source':ref['source'],'calling_type':kind})
        updates=[]
        idcol=get_column_letter(mapping['Bhago Row ID']+1)
        props=next(s['properties'] for s in writer.metadata(ref['spreadsheet_id'])['sheets'] if s['properties']['sheetId']==ref['sheet_id'])
        ids=writer.values(ref['spreadsheet_id'],[a1(title,f'{idcol}2:{idcol}{props["gridProperties"]["rowCount"]}')])[0]
        counts=collections.Counter(str(r[0]) for r in ids if r and r[0])
        for recipient, data in zip(group,current):
            row=data[0] if data else []
            col=mapping['Bhago Row ID']; old=str(row[col]).strip() if len(row)>col else ''
            if old and counts[old]>1:
                if skip_duplicate_ids:continue
                raise ValueError('Selected row has a duplicate Bhago Row ID; this row must be excluded before calling.')
            if not identity_matches(row,recipient,indices):
                if skip_duplicate_ids:
                    continue
                raise ValueError('A source row moved or changed before dialing; no campaign was started.')
            col=mapping['Bhago Row ID']; old=str(row[col]).strip() if len(row)>col else ''
            if old and not re.fullmatch(r'[a-f0-9]{32}',old):
                raise ValueError('Bhago Row ID contains unexpected data; review the source.')
            recipient['source_ref'].update(row_id=old or uuid.uuid4().hex,title=title)
            accepted.append(recipient)
            if not old:
                updates.append({'range':a1(title,f'{get_column_letter(col+1)}{recipient["source_ref"]["row"]}'),'values':[[recipient['source_ref']['row_id']]]})
        writer.write(ref['spreadsheet_id'],updates)
    return accepted


def state_key(row_id):
    return 'bhago:18:row:'+row_id


def save_state(key, value):
    from insightdesk_bridge import connect
    from credential_store import cipher
    encrypted=cipher().encrypt(json.dumps(value).encode()).decode()
    with connect() as db, db.cursor() as cur:
        cur.execute('INSERT INTO app_settings(key,value,created_at,updated_at) VALUES(%s,%s,NOW(),NOW()) ON CONFLICT(key) DO UPDATE SET value=EXCLUDED.value,updated_at=NOW()', (key,encrypted))


def load_state(key):
    from insightdesk_bridge import get_value
    from credential_store import cipher
    value=get_value(key)
    return json.loads(cipher().decrypt(value.encode())) if value else None


def load_states(keys):
    from insightdesk_bridge import connect
    from credential_store import cipher
    if not keys:return {}
    with connect() as db,db.cursor() as cur:
        cur.execute('SELECT key,value FROM app_settings WHERE key = ANY(%s)',(list(keys),))
        codec=cipher()
        return {key:json.loads(codec.decrypt(value.encode())) for key,value in cur.fetchall()}


def signature(recipient):
    ref=recipient.get('source_ref',{})
    values=[recipient['phone'],recipient['name'],recipient.get('sourceDate',''),recipient.get('value2','')]
    return hashlib.sha256(json.dumps(values).encode()).hexdigest()


def register_manifest(job):
    save_state('bhago:18:manifest:'+job['runId'],job)


def mark_submitted(job, state='submitted'):
    if job.get('type')=='lead' and not job.get('test'):
        # Preserve the old manifest's actual phone before a source-row state is replaced.
        keys=[state_key(r['source_ref']['row_id']) for r in job['recipients'] if r.get('source_ref',{}).get('row_id')]
        previous=load_states(keys);old_jobs={j['runId']:j for _,j in pending_manifests()}
        history=collections.defaultdict(list)
        for r in job['recipients']:
            if r.get('source_ref',{}).get('source') not in ('swiggy','zomato'):continue
            history[r['phone']].extend(r.get('prior_calls',[]))
            prior=previous.get(state_key(r['source_ref'].get('row_id',''))) or {}
            old=old_jobs.get(prior.get('run_id'),{})
            for old_row in old.get('recipients',[]):
                if old_row.get('source_ref',{}).get('row_id')==r['source_ref'].get('row_id'):
                    history[old_row['phone']].extend(prior.get('calls',[]));break
        remember_lead_phone_history(history)
    for r in job['recipients']:
        ref=r.get('source_ref') or {}
        if not ref.get('row_id'):
            continue
        carried=merge_calls(r.get('prior_calls',[]),[])
        save_state(state_key(ref['row_id']),{'signature':signature(r),'state':state,'run_id':job['runId'],
                    'campaign':job['campaignName'],'source':ref['source'],'attempts':[c['Session ID'] for c in carried],'calls':carried})


def pending_manifests():
    from insightdesk_bridge import connect
    from credential_store import cipher
    with connect() as db,db.cursor() as cur:
        cur.execute('SELECT key,value FROM app_settings WHERE key LIKE %s',('bhago:18:manifest:%',))
        return [(key,json.loads(cipher().decrypt(value.encode()))) for key,value in cur.fetchall()]


def write_attempts(writer, recipient, kind, calls):
    from insightdesk_bridge import field_indices, now
    ordered=sorted({c['Session ID']:c for c in calls}.values(),key=lambda c:(c['Time'],c['Session ID']))
    limit=3 if kind=='lead' and recipient.get('approved_attempt_limit')==3 else 2
    if len(ordered)>limit:
        raise ValueError('More than two attempts found for this campaign/recipient; results held for review.')
    ref=recipient['source_ref']
    if ref['spreadsheet_id'] in READ_ONLY_WORKBOOKS:
        # The caller persists these outcomes in Bhago state, including for legacy campaigns.
        return [call['Session ID'] for call in ordered]
    title,mapping=schema(writer,ref,kind,limit);width=max(mapping.values())+1
    metadata=writer.metadata(ref['spreadsheet_id']);props=next(s['properties'] for s in metadata['sheets'] if s['properties']['sheetId']==ref['sheet_id'])
    idcol=get_column_letter(mapping['Bhago Row ID']+1)
    ids=writer.values(ref['spreadsheet_id'],[a1(title,f'{idcol}2:{idcol}{props["gridProperties"]["rowCount"]}')])[0]
    matches=[n+2 for n,row in enumerate(ids) if row and str(row[0])==ref['row_id']]
    if len(matches)!=1:
        raise ValueError('Source row ID was removed or duplicated; result held without changing any row.')
    number=matches[0]
    current=writer.values(ref['spreadsheet_id'],[a1(title,f'A{number}:{get_column_letter(width)}{number}'),a1(title,f'A1:{get_column_letter(width)}1')],serial_dates=True)
    row=current[0][0] if current[0] else [];headers=current[1][0]
    if any(col>=len(headers) or headers[col]!=label for label,col in mapping.items() if label in columns(kind,limit)):
        raise ValueError('Result columns moved during sync; updates held for a fresh source read.')
    indices=field_indices(headers,{'source':ref['source'],'calling_type':kind})
    if not identity_matches(row,recipient,indices):
        raise ValueError('Phone or name changed on the matched row; results held for review.')
    if kind=='payment':
        from insightdesk_bridge import vehicle_column
        if str(row[vehicle_column(headers)] or '').strip()!=recipient.get('value2',''):
            raise ValueError('Vehicle changed on the matched payment row; results held for review.')
    ordered=sorted({c['Session ID']:c for c in calls}.values(),key=lambda c:(c['Time'],c['Session ID']))
    if len(ordered)>limit:
        raise ValueError('More than two attempts found for this campaign/recipient; results held for review.')
    updates=[]
    first_campaign_col=mapping['Attempt 1 - Campaign Name']
    first_campaign=row[first_campaign_col] if len(row)>first_campaign_col else ''
    if first_campaign and first_campaign!=ordered[0]['Campaign Name']:
        for label,col in mapping.items():
            if label.startswith('Attempt 2 - ') and len(row)>col and row[col]!='':
                updates.append({'range':a1(title,f'{get_column_letter(col+1)}{number}'),'values':[['']]})
    for attempt, call in enumerate(ordered,1):
        values=result_values(call,kind)
        for label,value in values.items():
            col=mapping[f'Attempt {attempt} - {label}'];existing=row[col] if len(row)>col else ''
            if label=='Call ID' and existing and existing!=value:
                # A newer explicit manual test may replace the displayed campaign, but never a different row.
                old_campaign_col=mapping[f'Attempt {attempt} - Campaign Name']
                old_campaign=row[old_campaign_col] if len(row)>old_campaign_col else ''
                if old_campaign==call['Campaign Name']:
                    raise ValueError('Call-attempt order changed; refusing to overwrite another call ID.')
            if str(existing)!=str(value):
                updates.append({'range':a1(title,f'{get_column_letter(col+1)}{number}'),'values':[[value]]})
    if updates:
        updates.append({'range':a1(title,f'{get_column_letter(mapping["Bhago Last Synced At"]+1)}{number}'),'values':[[now()]]})
        writer.write(ref['spreadsheet_id'],updates)
        actual=writer.values(ref['spreadsheet_id'],[u['range'] for u in updates])
        if any(str(rows[0][0] if rows and rows[0] else '')!=str(u['values'][0][0]) for rows,u in zip(actual,updates)):
            raise ValueError('Google result read-back failed; sync remains pending.')
    return [c['Session ID'] for c in ordered]


def reconcile_export(text):
    from insightdesk_bridge import mobile
    calls=parse_export(text); grouped=collections.defaultdict(list)
    for call in calls:
        if clean(call.get('Status')).casefold() not in TERMINAL:
            continue
        try:phone=mobile(call.get('To Number'))
        except ValueError:continue
        grouped[(call['Campaign Name'],phone)].append(call)
    result={'synced_rows':0,'held_rows':0}
    with google_session(write=True) as session:
        writer=SheetsWriter(session)
        manifests=pending_manifests()
        history=collections.defaultdict(list)
        for _,job in manifests:
            if job.get('type')!='lead' or job.get('test'):continue
            for r in job['recipients']:
                if r.get('source_ref',{}).get('source') in ('swiggy','zomato'):
                    history[r['phone']].extend(grouped.get((job['campaignName'],r['phone']),[]))
        remember_lead_phone_history(history)
        keys=[state_key(r['source_ref']['row_id']) for _,job in manifests for r in job['recipients'] if (r.get('source_ref') or {}).get('row_id')]
        keys+=['bhago:18:inflight:lead','bhago:18:inflight:payment']
        states=load_states(keys)
        for key,job in manifests:
            for recipient in job['recipients']:
                row_id=(recipient.get('source_ref') or {}).get('row_id')
                if not row_id:
                    continue
                previous=states.get(state_key(row_id)) or {}
                if previous.get('run_id') and previous['run_id']!=job['runId']:
                    continue
                relevant=grouped.get((job['campaignName'],recipient['phone']),[])
                if not relevant:
                    continue
                relevant=merge_calls(recipient.get('prior_calls',[]),relevant)
                fingerprint=hashlib.sha256(json.dumps(relevant,sort_keys=True).encode()).hexdigest()
                if previous.get('result_fingerprint')==fingerprint:
                    continue
                peers=[r for r in job['recipients'] if r['phone']==recipient['phone']]
                if len(peers)>1:
                    # Do not guess between two source rows with the same phone in one campaign.
                    result['held_rows']+=1;continue
                try:
                    ids=write_attempts(writer,recipient,job['type'],relevant)
                    updated={'signature':signature(recipient),
                        'state':'complete' if calls_complete(relevant,job['type']) else 'pending' if previous.get('closed_campaign') else 'awaiting_second_attempt',
                        'closed_campaign':previous.get('closed_campaign',False),'calls':relevant,
                        'run_id':job['runId'],'source':recipient['source_ref']['source'],'attempts':ids,'campaign':job['campaignName'],'result_fingerprint':fingerprint}
                    save_state(state_key(row_id),updated);states[state_key(row_id)]=updated
                    result['synced_rows']+=1
                except ValueError:
                    result['held_rows']+=1
            inflight=states.get('bhago:18:inflight:'+job['type']) or {}
            if inflight.get('run_id')==job['runId'] and all((states.get(state_key(r['source_ref']['row_id'])) or {}).get('state')=='complete' for r in job['recipients']):
                save_state('bhago:18:inflight:'+job['type'],dict(inflight,state='complete'))
    return result
