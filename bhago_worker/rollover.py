"""Close old campaigns permanently; carry only remaining attempts into NEW campaigns."""
import datetime as dt
import json
from pathlib import Path
from outcomes import (load_state, save_state, state_key, signature, parse_export,
                      merge_calls, calls_complete, TERMINAL, write_attempts)
from google_access import google_session, SheetsWriter


def pending_after_stop(recipient, kind, exported):
    """A verified stop and a fresh next-day export are prerequisites at the caller."""
    from insightdesk_bridge import mobile
    current=[]
    for call in exported:
        if call['Campaign Name']!=recipient['_closed_campaign']:continue
        try:matches=mobile(call.get('To Number'))==recipient['phone']
        except ValueError:matches=False
        if matches:current.append(call)
    calls=merge_calls(recipient.get('prior_calls',[]),current)
    limit=3 if kind=='lead' and recipient.get('approved_attempt_limit')==3 else 2
    if len(calls)>limit or any(c.get('Status','').casefold() not in TERMINAL for c in calls):
        raise ValueError('Closed campaign has unresolved or excessive attempts; pending row held for review.')
    return calls, 'complete' if calls_complete(calls,kind) else 'pending'


def settle(kind, moment):
    """Never reuse yesterday's CSV or assume a campaign's missing export means completed."""
    from insightdesk_bridge import get_value, PRIVATE, IST
    stopped=load_state('bhago:18:stopped:'+kind) or []
    if not stopped:return True
    sync=json.loads(get_value('bhago:18:result_sync') or '{}')
    remaining=[]
    for closed in stopped:
        own_export=closed.get('completed_export') if closed.get('verified_complete') else None
        stamp=closed.get('exported_at') if own_export else sync.get('exported_at')
        if not stamp or (not own_export and sync.get('state')!='ready'):
            remaining.append(closed);continue
        exported_at=dt.datetime.fromisoformat(stamp.replace('Z','+00:00'))
        stopped_at=dt.datetime.fromisoformat(closed['stopped_at'])
        # Do not requeue on the same day; allow final in-flight outcomes to settle overnight.
        if ((not closed.get('verified_complete') and moment.date().isoformat()<=closed['day']) or
                exported_at.astimezone(IST).date()!=moment.date() or
                (not own_export and exported_at<=stopped_at+dt.timedelta(seconds=0 if closed.get('verified_complete') else 60))):
            remaining.append(closed);continue
        job=load_state('bhago:18:manifest:'+closed['run_id'])
        if not job:
            remaining.append(closed);continue
        exported=completion_export(closed,PRIVATE) if own_export else parse_export((PRIVATE/'latest-outcomes.csv').read_text(encoding='utf-8-sig'))
        if own_export:
            expected={r['phone'] for r in job['recipients']}
            actual={'+91'+''.join(filter(str.isdigit,c.get('To Number','')))[-10:] for c in exported}
            if actual!=expected or any(c.get('Status','').casefold() not in TERMINAL for c in exported):
                remaining.append(closed);continue
        if kind=='lead':
            from outcomes import remember_lead_phone_history
            history={r['phone']:merge_calls(r.get('prior_calls',[]),[
                c for c in exported if c.get('Campaign Name')==job['campaignName'] and
                ''.join(filter(str.isdigit,c.get('To Number','')))[-10:]==r['phone'][-10:]])
                for r in job['recipients']}
            remember_lead_phone_history(history)
        held=False
        with google_session(write=True) as session:
            writer=SheetsWriter(session)
            for row in job['recipients']:
                key=state_key(row['source_ref']['row_id']);prior=load_state(key) or {}
                if prior.get('run_id') and prior['run_id']!=job['runId']:continue
                # Isolate terminal excess-attempt records instead of blocking every fresh lead.
                current=[c for c in exported if c.get('Campaign Name')==job['campaignName'] and
                         ''.join(filter(str.isdigit,str(c.get('To Number',''))))[-10:]==
                         ''.join(filter(str.isdigit,row['phone']))[-10:]]
                all_calls=merge_calls(row.get('prior_calls',[]),current)
                limit=3 if kind=='lead' and row.get('approved_attempt_limit')==3 else 2
                if len(all_calls)>limit and all(c.get('Status','').casefold() in TERMINAL for c in all_calls):
                    save_state(key,{'state':'held_review','closed_campaign':True,'signature':signature(row),
                        'run_id':job['runId'],'source':row['source_ref']['source'],'campaign':job['campaignName'],
                        'attempts':[c['Session ID'] for c in all_calls],'calls':all_calls,
                        'reason':'Excess attempts; excluded from automatic calling pending review.'})
                    continue
                try:
                    calls,state=pending_after_stop(dict(row,_closed_campaign=job['campaignName']),kind,exported)
                    if calls and not (prior.get('result_fingerprint') and merge_calls(prior.get('calls',[]),[])==calls):
                        write_attempts(writer,row,kind,calls)
                    save_state(key,{'state':state,'closed_campaign':True,'signature':signature(row),
                        'run_id':job['runId'],'source':row['source_ref']['source'],'campaign':job['campaignName'],
                        'attempts':[c['Session ID'] for c in calls],'calls':calls,
                        'result_fingerprint':prior.get('result_fingerprint') if merge_calls(prior.get('calls',[]),[])==calls else None})
                except ValueError as error:
                    # One unresolved row must not stall every untouched customer.
                    save_state(key,{'state':'held_review','closed_campaign':True,'signature':signature(row),
                        'run_id':job['runId'],'source':row['source_ref']['source'],'campaign':job['campaignName'],
                        'attempts':[c['Session ID'] for c in all_calls],'calls':all_calls,
                        'reason':str(error)[:300]})
        if held:remaining.append(closed)
        elif closed.get('verified_complete'):
            active=load_state('bhago:18:inflight:'+kind) or {}
            if active.get('run_id')==closed['run_id']:
                save_state('bhago:18:inflight:'+kind,dict(active,state='complete'))
    save_state('bhago:18:stopped:'+kind,remaining)
    return not remaining


def completion_export(closed,private):
    """Use only the registered campaign's complete UI export in the private jobs directory."""
    path=Path(closed['completed_export']).resolve()
    if not path.is_relative_to((private/'jobs').resolve()) or path.suffix!='.csv':
        raise ValueError('Completed campaign export is outside the private jobs directory.')
    rows=parse_export(path.read_text(encoding='utf-8-sig'))
    if not rows or any(r.get('Campaign Name')!=closed['campaign'] for r in rows):
        raise ValueError('Completed campaign export has missing or mismatched campaign records.')
    return rows
