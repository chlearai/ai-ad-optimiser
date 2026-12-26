"""Yesterday-first, then oldest unprocessed records; no untracked redial campaigns."""
import datetime as dt
import json
import uuid
from outcomes import bind_rows, load_state, load_states, save_state, signature, state_key
from google_access import READ_ONLY_WORKBOOKS, google_session, SheetsWriter


def is_merch_catchup(recipient, day):
    from insightdesk_bridge import MERCH_CATCHUP_DAY, MERCH_TAB
    ref = recipient.get('source_ref', {})
    return day == MERCH_CATCHUP_DAY and ref.get('source') == 'swiggy' and ref.get('title') == MERCH_TAB


def remaining_lead_attempts(recipient):
    prior = recipient.get('prior_calls', [])
    if prior and is_merch_catchup(recipient, recipient.get('_merch_catchup_day')):
        return 1
    return 2 - len(recipient.get('_retry_cycle', prior))


def lead_repeat_decision(calls, today):
    """Keep the current cycle until two attempts, then allow a new cycle two IST dates later."""
    from outcomes import lead_has_connected, lead_is_unconnected
    from insightdesk_bridge import IST
    if lead_has_connected(calls):
        return [], 'Previously answered'
    if calls and not lead_is_unconnected(calls):
        return [], 'Previous outcome does not confirm no connection'
    cycle = []
    for call in calls:
        try:
            stamp = dt.datetime.fromisoformat(call['Time'].replace('Z', '+00:00'))
            day = stamp.astimezone(IST).date() if stamp.tzinfo else stamp.date()
        except (KeyError, ValueError, TypeError):
            return [], 'Prior attempt date unavailable'
        if len(cycle) >= 2 and (day - cycle[-1]).days >= 2:
            cycle = []
        cycle.append(day)
    if len(cycle) >= 2:
        if (today - cycle[-1]).days < 2:
            return cycle, 'Two attempts recorded; eligible two days after the last attempt'
        cycle = []
    return cycle, None


def eligible(recipients, today, states, moment=None, lead_callbacks=False, phone_history=None, blocked_phones=None, merch_catchup=False, rejections=None):
    yesterday=today-dt.timedelta(days=1)
    result=[]
    for recipient in recipients:
        def reject(reason):
            if rejections is not None:
                ref = recipient['source_ref']
                rejections.append(f"{ref.get('title', ref.get('source'))}, row {ref['row']}: {reason}")
        if recipient['phone'] in (blocked_phones or set()):
            reject('Queued or awaiting verification in an open campaign')
            continue
        full_merch = merch_catchup and is_merch_catchup(recipient, today.isoformat())
        if not full_merch and (not recipient.get('sourceDate') or dt.date.fromisoformat(recipient['sourceDate']) > (today if phone_history is not None else yesterday)):
            continue
        prior=states.get(recipient['source_ref']['row_id'])
        callback=None
        if prior:
            if prior.get('signature')!=signature(recipient) and phone_history is None:
                # A new END/date/vehicle cycle requires a fresh source record; never borrow old outcomes.
                continue
            if lead_callbacks and prior.get('state')=='complete':
                from lead_followup import callback_plan,IST
                callback=callback_plan(prior.get('calls',[]))
                if callback and (callback['state']!='scheduled' or dt.datetime.fromisoformat(callback['due_at']) > (moment or dt.datetime.combine(today,dt.time(10),IST))):
                    continue
            if phone_history is None and prior.get('state') in ('submitted','complete','uncertain','awaiting_second_attempt','held_review') and not callback:
                continue
        row=dict(recipient)
        if full_merch:
            row['_merch_catchup_day'] = today.isoformat()
        if phone_history is not None:
            from outcomes import merge_calls, lead_has_connected, lead_is_unconnected, TERMINAL
            known=merge_calls(phone_history.get(recipient['phone'],[]),(prior or {}).get('calls',[]))
            if lead_has_connected(known):
                reject('Previously answered')
                continue
            if full_merch:
                if any(c.get('Status','').casefold() not in TERMINAL for c in known):continue
            else:
                cycle, reason = lead_repeat_decision(known, today)
                if reason:
                    reject(reason)
                    continue
                row['_retry_cycle'] = [day.isoformat() for day in cycle]
            if known:row['prior_calls']=known
        if callback:row['_callback_due']=callback['due_at']
        row['_carryover']=bool(prior and prior.get('closed_campaign') and prior.get('state')=='pending')
        if phone_history is None and prior and prior.get('calls'):
            from outcomes import merge_calls, lead_has_connected
            row['prior_calls']=merge_calls(row.get('prior_calls',[]),prior.get('calls',[]))
            if lead_has_connected(row['prior_calls']):continue
            if not full_merch and len(row['prior_calls'])>=2:continue
        result.append(row)
    return sorted(result,key=lambda r:(not bool(r.get('_callback_due')),r.get('_callback_due',''),r.get('sourceDate')!=yesterday.isoformat(),not r.get('_carryover',False),r.get('sourceDate',''),r['source_ref']['source'],r['source_ref']['row']))


def known_lead_phone_history():
    """Row UUID changes must never make a previously called phone look fresh."""
    from outcomes import pending_manifests, merge_calls, load_lead_phone_history
    jobs=[j for _,j in pending_manifests() if j.get('type')=='lead' and
          j.get('source') not in ('test','test_lead','test_payment','qwqer')]
    stored=load_states({state_key(r['source_ref']['row_id']) for j in jobs for r in j['recipients']
                        if r.get('source_ref',{}).get('row_id')})
    history=load_lead_phone_history()
    for job in jobs:
        for row in job['recipients']:
            if row.get('source_ref',{}).get('source') not in ('swiggy','zomato'):continue
            prior=stored.get(state_key(row['source_ref'].get('row_id',''))) or {}
            calls=row.get('prior_calls',[])
            if prior.get('signature')==signature(row):calls=merge_calls(calls,prior.get('calls',[]))
            history[row['phone']]=merge_calls(history.get(row['phone'],[]),calls)
    return history


def lead_unresolved_phones(except_run=None):
        from outcomes import pending_manifests
        jobs=[j for _,j in pending_manifests() if j.get('type')=='lead' and not j.get('test')
              and j.get('source') not in ('test','test_lead','test_payment','qwqer')]
        states=load_states({state_key(r['source_ref']['row_id']) for j in jobs for r in j['recipients'] if r.get('source_ref',{}).get('row_id')})
        return {r['phone'] for j in jobs if j['runId']!=except_run for r in j['recipients']
                    if not (s:=states.get(state_key(r.get('source_ref',{}).get('row_id',''))) or {}) or
                    (s.get('state') in ('submitted','uncertain') and s.get('run_id')!=except_run)}


def validate_lead_job(job, history=None, unresolved=None):
    """Final fail-closed check before a production lead campaign can be submitted."""
    if job.get('type')!='lead' or job.get('test') or job.get('source') in ('test','test_lead','test_payment'):return
    if job.get('_full_sheet_lead_day'):
        from insightdesk_bridge import IST
        if job['_full_sheet_lead_day'] != dt.datetime.now(IST).date().isoformat():
            raise ValueError('Full-sheet lead authorization expired')
        return
    from outcomes import merge_calls, lead_has_connected, lead_is_unconnected, TERMINAL
    from insightdesk_bridge import IST
    if history is None:history=known_lead_phone_history()
    if unresolved is None:unresolved=lead_unresolved_phones(job['runId'])
    normalized={}
    for p,cs in history.items():
        key=''.join(filter(str.isdigit,p))[-10:]
        normalized[key]=merge_calls(normalized.get(key,[]),cs)
    blocked={''.join(filter(str.isdigit,p))[-10:] for p in unresolved}
    today = dt.datetime.now(IST).date().isoformat()
    for r in job['recipients']:
        p=''.join(filter(str.isdigit,r['phone']))[-10:]
        cs=merge_calls(normalized.get(p,[]),r.get('prior_calls',[]))
        if p in blocked:raise ValueError('Lead has an unresolved prior submission; no campaign was submitted.')
        approved_merch = job.get('_merch_catchup_day') == today and is_merch_catchup(r, today)
        if lead_has_connected(cs):raise ValueError('Previously connected lead excluded by phone history; no campaign was submitted.')
        if cs and not lead_is_unconnected(cs) and not approved_merch:raise ValueError('Unconnected outcome is not confirmed; lead held for review, no campaign submitted.')
        if any(c.get('Status','').casefold() not in TERMINAL for c in cs):raise ValueError('Lead call history is not terminal; no campaign was submitted.')
        if len(cs)!=len(merge_calls(r.get('prior_calls',[]),[])):
            raise ValueError('Lead history changed after selection; no campaign was submitted.')
        exception=(job.get('approved_extra_attempt_date')==dt.datetime.now(IST).date().isoformat() and r.get('approved_attempt_limit')==3)
        if not approved_merch:
            if exception:
                if len(cs)>=3:raise ValueError('Lead attempt limit reached; no campaign was submitted.')
            else:
                cycle, reason = lead_repeat_decision(cs, dt.date.fromisoformat(today))
                if reason or len(cycle) + job.get('totalAttempts', 1) > 2:
                    raise ValueError(reason or 'Lead attempt limit reached; no campaign was submitted.')


def plan(kind, today, moment=None):
    from insightdesk_bridge import read_source,get_value,MERCH_CATCHUP_DAY
    sources=['swiggy','zomato'] if kind=='lead' else ['payment_reminder']
    config=json.loads(get_value('bhago:18:schedule') or '{}')
    full_lead = kind == 'lead' and today.isoformat() >= '2026-12-26'
    recipients=[];skipped=[]
    merch_catchup = kind == 'lead' and today.isoformat() == MERCH_CATCHUP_DAY
    with google_session(write=True) as session:
        writer=SheetsWriter(session)
        for source in sources:
            url=get_value('bhago:18:sheet:'+source)
            if not url:
                skipped.append({'source':source,'reason':'No saved sheet'});continue
            sid=url.split('/spreadsheets/d/')[1].split('/')[0]
            if sid not in READ_ONLY_WORKBOOKS and not writer.can_edit(sid):
                skipped.append({'source':source,'reason':'No Editor access'});continue
            run={'source':source,'calling_type':kind,'start_date':'0001-01-01',
                 'end_date':(today if kind=='lead' else today-dt.timedelta(days=1)).isoformat(),'_allow_empty':True,'_skip_invalid':True}
            if full_lead:
                yesterday = (today - dt.timedelta(days=1)).isoformat()
                run.update(start_date=yesterday, end_date=yesterday)
            if kind=='payment' and config.get('payment_policy',{}).get('mode')=='full_sheet_daily':
                run['_ignore_payment_dates']=True
            if merch_catchup and source=='swiggy':run['_merch_catchup_day']=MERCH_CATCHUP_DAY
            rows,_,_=read_source(run)
            # Stable IDs are established before any row enters a calling campaign.
            original_count=len(rows)
            rows=bind_rows(rows,kind,writer,skip_duplicate_ids=True)
            if len(rows)<original_count:
                skipped.append({'source':source,'reason':'Duplicate Bhago Row IDs or changed source rows excluded','excluded_rows':original_count-len(rows)})
            recipients.extend(rows)
    if kind=='payment' and config.get('payment_policy',{}).get('mode')=='full_sheet_daily':
        return payment_daily_rows(recipients),skipped
    if full_lead:
        return payment_daily_rows(recipients), skipped
    stored=load_states([state_key(r['source_ref']['row_id']) for r in recipients])
    states={r['source_ref']['row_id']:stored.get(state_key(r['source_ref']['row_id'])) for r in recipients}
    blocked = lead_unresolved_phones() if kind=='lead' else set()
    if merch_catchup:
        from outcomes import pending_manifests
        prior_merch = [r for _,job in pending_manifests() if job.get('_merch_catchup_day') == MERCH_CATCHUP_DAY
                       for r in job['recipients'] if is_merch_catchup(r, MERCH_CATCHUP_DAY)]
        blocked |= {r['phone'] for r in prior_merch
                    if (states.get(r['source_ref']['row_id']) or {}).get('state') not in ('not_dialed', 'pending')}
    queue=eligible(recipients,today,states,moment,lead_callbacks=kind=='lead',
                   phone_history=known_lead_phone_history() if kind=='lead' else None,
                   blocked_phones=blocked,merch_catchup=merch_catchup)
    yesterday=(today-dt.timedelta(days=1)).isoformat()
    fresh=[r for r in queue if r.get('sourceDate') in (yesterday,today.isoformat())]
    merch=[r for r in queue if merch_catchup and is_merch_catchup(r, MERCH_CATCHUP_DAY)]
    callbacks=[r for r in queue if r.get('_callback_due')]
    if callbacks:queue=callbacks
    elif merch:
        queue=fresh+[r for r in merch if r.get('sourceDate')!=yesterday]
    elif fresh:queue=fresh
    batch_size=json.loads(get_value('bhago:18:schedule') or '{}').get('batch_size',30)
    if not isinstance(batch_size,int) or isinstance(batch_size,bool) or batch_size<1:
        raise ValueError('Bhago batch size must be a positive whole number.')
    return select_batch(queue,batch_size),skipped


def payment_daily_rows(recipients):
    """The client maintains the pending list; previous days and END dates do not filter it."""
    selected=[];phones=set()
    for recipient in recipients:
        if recipient['phone'] in phones:continue
        row=dict(recipient)
        for key in ('prior_calls','_callback_due','_carryover'):row.pop(key,None)
        selected.append(row);phones.add(row['phone'])
    return selected


def payment_daily_tick(moment,config):
    """Queue one complete current list per IST day; never resume a worker backlog plan."""
    from insightdesk_bridge import get_value,connect,KEY,now
    if not config.get('payment_reminder') or not 12<=moment.hour<18:return False
    marker=f'bhago:18:schedule:{moment.date().isoformat()}:payment_reminder'
    if get_value(marker):return False
    current=json.loads(get_value(KEY) or '{}')
    if current.get('state') in ('queued_preview','reading','ready','queued_launch','launching','uncertain'):return False
    rows,skipped=plan('payment',moment.date(),moment)
    if not rows:return False
    run_id=uuid.uuid4().hex
    run={'id':run_id,'source':'payment_reminder','calling_type':'payment',
         'start_date':None,'end_date':None,'auto_launch':True,'_skip_invalid':True,
         '_ignore_payment_dates':True,'_plan_key':'bhago:18:plan:'+run_id,
         '_skipped_sources':skipped,'state':'queued_preview','requested_by':'daily_payment_full_sheet',
         'created_at':now(),'message':'Daily noon payment run: complete current pending list, one campaign; no previous-day carryover.'}
    save_state(run['_plan_key'],rows)
    with connect() as db,db.cursor() as cur:
        cur.execute('SELECT id FROM accounts WHERE id=18 FOR UPDATE')
        cur.execute('SELECT value FROM app_settings WHERE key=%s',(marker,))
        if cur.fetchone():return False
        cur.execute('SELECT value FROM app_settings WHERE key=%s FOR UPDATE',(KEY,));old=cur.fetchone()
        if old and json.loads(old[0]).get('state') in ('queued_preview','reading','ready','queued_launch','launching','uncertain'):return False
        cur.execute('INSERT INTO app_settings(key,value,created_at,updated_at) VALUES(%s,%s,NOW(),NOW())',(marker,json.dumps({'run_id':run_id,'policy':'full_sheet_daily','records':len(rows)})))
        cur.execute('INSERT INTO app_settings(key,value,created_at,updated_at) VALUES(%s,%s,NOW(),NOW()) ON CONFLICT(key) DO UPDATE SET value=EXCLUDED.value,updated_at=NOW()',(KEY,json.dumps(run)))
    return True


def select_batch(queue,batch_size=30):
    # One occurrence of a phone per campaign makes exported calls unambiguous across sources.
    selected=[];phones=set()
    budget=None
    for row in queue:
        remaining=remaining_lead_attempts(row)
        if budget is not None and budget!=remaining:break
        budget=remaining
        if row['phone'] in phones:continue
        selected.append(row);phones.add(row['phone'])
        if len(selected)==batch_size:break
    return selected


def tick(moment=None):
    from insightdesk_bridge import IST,calling_enabled,connect,KEY,now,get_value,atomic_json,JOBS,MERCH_CATCHUP_DAY
    import os
    if os.environ.get('BHAGO_RUNTIME')!='cloud' or os.environ.get('BHAGO_SCHEDULE_ENABLED')!='true' or not calling_enabled():return
    moment=moment or dt.datetime.now(IST)
    # Samvaad enforces 10:00–18:00. Interim policy may retain unfinished campaigns.
    config=json.loads(get_value('bhago:18:schedule') or '{}')
    if not config.get('enabled'):return
    if config.get('start_date') and moment.date().isoformat()<config['start_date']:return
    full_payment=config.get('payment_policy',{}).get('mode')=='full_sheet_daily'
    if full_payment and payment_daily_tick(moment,config):return True
    if _control:
        control(None,None,None);return True
    inflights=load_states(['bhago:18:inflight:lead','bhago:18:inflight:payment'])
    # Closing has priority over a stalled/failed creation request. It never creates a call.
    for kind in (('lead',) if full_payment else ('lead','payment')):
        active=inflights.get('bhago:18:inflight:'+kind)
        if not config.get('resume_previous_campaign') and active and active.get('state') in ('submitted','paused','uncertain') and (
                moment.hour>=18 or moment.hour<10 or active.get('day',moment.date().isoformat())<moment.date().isoformat()):
            control(kind,active,'stop');return
    current=json.loads(get_value(KEY) or '{}')
    if current.get('state') in ('queued_preview','reading','ready','queued_launch','launching'):return
    if current.get('requested_by')=='daily_backlog':
        if current.get('state')=='uncertain':return
        if current.get('state')=='failed' and dt.datetime.fromisoformat(current['created_at']).astimezone(IST).date()==moment.date():return
    inspections=[]
    for kind in (('lead',) if full_payment else ('lead','payment')):
        inflight=inflights.get('bhago:18:inflight:'+kind)
        if inflight and inflight.get('state')=='uncertain':continue
        needs_export=bool(inflight and inflight.get('state')=='awaiting_reconciliation' and
                          inflight.get('verified_complete') and not inflight.get('completed_export'))
        if inflight and (inflight.get('state') in ('submitted','paused') or needs_export):
            if not config.get('resume_previous_campaign') and (moment.hour>=18 or inflight.get('day',moment.date().isoformat())<moment.date().isoformat()):
                control(kind,inflight,'stop');return
            checked=inflight.get('last_checked_at')
            if not checked or (moment-dt.datetime.fromisoformat(checked).astimezone(IST)).total_seconds()>=45:
                inspections.append((kind,inflight))
            continue
        from rollover import settle
        if not settle(kind,moment):continue
        if not (12 if kind=='lead' else 10)<=moment.hour<18:continue
        full_lead = kind == 'lead' and moment.date().isoformat() >= '2026-12-26'
        marker = f'bhago:18:schedule:{moment.date().isoformat()}:lead_full_sheet'
        if full_lead and get_value(marker):continue
        rows,skipped=plan(kind,moment.date(),moment)
        if not rows:continue
        run_id=uuid.uuid4().hex
        dates=[r['sourceDate'] for r in rows if r.get('sourceDate')] or [moment.date().isoformat()]
        run={'id':run_id,'source':'lead_batch' if kind=='lead' else 'payment_reminder','calling_type':kind,
             'start_date':min(dates),'end_date':max(dates),
             'lead_sources':sorted({r['source_ref']['source'] for r in rows}) if kind=='lead' else [],'auto_launch':True,'_skip_invalid':True,
             '_plan_key':'bhago:18:plan:'+run_id,'_skipped_sources':skipped,'state':'queued_preview',
             'requested_by':'daily_backlog','created_at':now(),'message':'Yesterday first, then oldest unprocessed backlog.'}
        if moment.date().isoformat()==MERCH_CATCHUP_DAY and any(is_merch_catchup(r, MERCH_CATCHUP_DAY) for r in rows):
            run['_merch_catchup_day']=MERCH_CATCHUP_DAY
        if full_lead:
            run.update(_full_sheet_lead_day=moment.date().isoformat(),
                       message='Daily Lead Calling for yesterday’s Swiggy and Zomato rows.')
        save_state(run['_plan_key'],rows)
        with connect() as db,db.cursor() as cur:
            cur.execute('SELECT value FROM app_settings WHERE key=%s FOR UPDATE',(KEY,));old=cur.fetchone()
            if old and json.loads(old[0]).get('state') in ('queued_preview','reading','ready','queued_launch','launching'):return
            if full_lead:
                cur.execute('INSERT INTO app_settings(key,value,created_at,updated_at) VALUES(%s,%s,NOW(),NOW()) ON CONFLICT(key) DO NOTHING',
                            (marker,json.dumps({'run_id':run_id,'records':len(rows)})))
                if not cur.rowcount:return
            cur.execute('INSERT INTO app_settings(key,value,created_at,updated_at) VALUES(%s,%s,NOW(),NOW()) ON CONFLICT(key) DO UPDATE SET value=EXCLUDED.value,updated_at=NOW()', (KEY,json.dumps(run)))
        return True
    if inspections:
        kind,inflight=min(inspections,key=lambda item:item[1].get('last_checked_at',''))
        control(kind,inflight,'inspect')
        return True


def select_planned(run, live_rows):
    planned=load_state(run['_plan_key']) if run.get('_plan_key') else run.get('_planned_recipients')
    if run.get('_plan_key') and planned is None:raise ValueError('Encrypted calling plan is unavailable; no campaign was started.')
    if planned is None:return live_rows
    by_ref={(r['source_ref']['spreadsheet_id'],r['source_ref']['sheet_id'],r['source_ref']['row']):r for r in live_rows}
    result=[]
    for old in planned:
        ref=old['source_ref'];key=(ref['spreadsheet_id'],ref['sheet_id'],ref['row'])
        live=by_ref.get(key)
        if not live or signature(live)!=signature(old):raise ValueError('Planned backlog row changed; no campaign was started.')
        if ref['spreadsheet_id'] not in READ_ONLY_WORKBOOKS:
            live['source_ref']['row_id']=ref['row_id']
        if 'prior_calls' in old:live['prior_calls']=old['prior_calls']
        if is_merch_catchup(live, run.get('_merch_catchup_day')):
            live['_merch_catchup_day']=run['_merch_catchup_day']
        if old.get('approved_attempt_limit')==3:live['approved_attempt_limit']=3
        result.append(live)
    return result


_control=None

def control(kind, campaign, action):
    """Nonblocking control of registered campaigns; ambiguity holds automatic dialing."""
    global _control
    import time
    from insightdesk_bridge import JOBS, command, atomic_json, now
    if _control:
        file=JOBS/(_control['id']+'.control-result.json')
        if not file.exists():
            if time.monotonic()-_control['started']>90:
                save_state('bhago:18:backlog_attention',{'state':'needs_attention','reason':'Campaign ordering control timed out; automatic dialing held.'})
            return None
        result=json.loads(file.read_text());file.unlink();task=_control;_control=None
        if task.get('action')=='inspect' and result['state']=='pending':
            save_state('bhago:18:inflight:'+task['kind'],dict(task['campaign'],last_checked_at=now()))
            return None
        if result['state'] not in ('stopped','complete'):
            save_state('bhago:18:backlog_attention',result);return None
        from insightdesk_bridge import now
        verified=now()
        inflight=dict(task['campaign'],state='awaiting_reconciliation' if result['state']=='complete' else 'stopped',
                      stopped_at=verified,verified_complete=result['state']=='complete')
        if result.get('csvPath') and result['state']=='complete':
            inflight.update(completed_export=result['csvPath'],exported_at=result['exported_at'])
        save_state('bhago:18:inflight:'+task['kind'],inflight)
        stopped=load_state('bhago:18:stopped:'+task['kind']) or []
        stopped=[p for p in stopped if p['run_id']!=inflight['run_id']]
        stopped.append(inflight)
        save_state('bhago:18:stopped:'+task['kind'],stopped)
        from insightdesk_bridge import update_run
        update_run(inflight['run_id'],['uncertain'],state='created',campaign_status='Stopped',
                   message='Old campaign stopped. Pending rows will move to new campaigns after next-day outcome reconciliation.')
        return inflight
    ident=uuid.uuid4().hex
    atomic_json(JOBS/(ident+'.control.json'),{'campaign':campaign['campaign'],'action':action})
    if command({'action':'campaign_step','stage':'insightdesk_campaign_control','requestId':ident}):
        _control={'id':ident,'kind':kind,'campaign':campaign,'action':action,'started':time.monotonic()}
    return None
