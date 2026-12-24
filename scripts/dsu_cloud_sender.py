"""Private whatsapp-reports worker. No recipient or filesystem input from the API."""
import base64
import hashlib
import io
import json
import logging
import os
import tempfile
import time
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

IST = timezone(timedelta(hours=5, minutes=30))
API = 'https://ai-ad-optimiser-production-dd12.up.railway.app/api/wa-scheduler'
log = logging.getLogger('dsu')


def endpoint(config, day):
    ident = hashlib.sha256((config['series']+'/'+day.isoformat()).encode()).hexdigest()
    return API+'/'+ident+'/sender'


def post(config, day, state, count=0):
    r = requests.post(endpoint(config,day),headers={'X-Delivery-Key':config['key']},
                      json={'state':state,'count':count},timeout=15,allow_redirects=False)
    if r.status_code != 200:
        raise RuntimeError('scheduler '+str(r.status_code))
    return r.json()


def check_group(bridge):
    if requests.get(bridge+'/dsu-group',timeout=16,allow_redirects=False).status_code != 204:
        raise ValueError('Group unverified')


def unpack(payload,day,folder):
    stamp = day.strftime('%d-%b-%Y')
    names = [f'DSU_{title}_{stamp}{ext}' for title,ext in (
        ('Daily_Escalation','.png'), ('Unattempted_Above_24Hrs','.xlsx'),
        ('Disposition_Review','.xlsx'), ('Junk_Analysis','.xlsx'))]
    if payload['day']!=day.isoformat() or [a['name'] for a in payload['files']]!=names:
        raise ValueError('Wrong report set')
    paths=[]
    for name,item in zip(names,payload['files']):
        data=base64.b64decode(item['data'],validate=True)
        if hashlib.sha256(data).hexdigest()!=item['sha256']:
            raise ValueError('Changed report')
        if name.endswith('.xlsx'):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                if z.testzip() or 'xl/workbook.xml' not in z.namelist():
                    raise ValueError('Invalid workbook')
        elif not data.startswith(b'\x89PNG\r\n\x1a\n'):
            raise ValueError('Invalid snapshot')
        p=Path(folder)/name
        p.write_bytes(data)
        paths.append(p)
    return paths


def deliver(config,day,data,bridge,verify,preflight=False):
    if day.weekday()==6 or day.isoformat()<config['start']:
        return
    journal=data/('dsu-'+day.isoformat()+'.events')
    if journal.exists():
        last=journal.read_text().splitlines()[-1]
        if last!='ack':
            state,count=last.split()
            post(config,day,state,int(count))
            with journal.open('a') as f: f.write('ack\n')
        return
    verify()
    check_group(bridge)
    result=post(config,day,'bundle')
    if result['state']!='scheduled':
        return
    with tempfile.TemporaryDirectory(prefix='dsu-',dir='/dev/shm' if Path('/dev/shm').is_dir() else None) as folder:
        paths=unpack(result,day,folder)
        if preflight:
            log.info('DSU_BUNDLE_VERIFIED')
            return
        due=result['due']
        if not due<=time.time()<due+300 or post(config,day,'claim')['state']!='claimed':
            return
        def record(line,mode='a'):
            with journal.open(mode) as f:
                f.write(line+'\n')
                f.flush()
                os.fsync(f.fileno())
        count=0
        record('review 0','x')
        try:
            for path in paths:
                if time.time()>=due+300:
                    raise TimeoutError()
                r=requests.post(bridge+'/send',json={'recipient':config['jid'],'media_path':str(path)},
                                timeout=55,allow_redirects=False)
                if r.status_code!=200 or r.json().get('success') is not True:
                    raise RuntimeError('Bridge rejected attachment')
                count+=1
                record(('sent' if count==4 else 'review')+' '+str(count))
        finally:
            post(config,day,'sent' if count==4 else 'review',count)
            record('ack')
        log.info('DSU_FOUR_ATTACHMENTS_ACCEPTED')


def serve(stop,data,bridge,verify_sender,verify_bridge):
    config=json.loads(os.environ['DSU_SENDER_CONFIG'])
    if config['base']!=API or config['group']!='DSU | CHLEAR - Official Group' or not config['jid'].endswith('@g.us'):
        raise ValueError('Unexpected DSU destination')
    def verify():
        if os.getenv('SEND_ENABLED')!='true':
            raise RuntimeError('Sending disabled')
        verify_sender()
        verify_bridge()
    checked=None
    ready=None
    while not stop.is_set():
        now=datetime.now(IST)
        day=now.date()
        try:
            if checked!=day:
                verify()
                check_group(bridge)
                probe=max(day,datetime.fromisoformat(config['start']).date())
                if probe.weekday()==6: probe+=timedelta(days=1)
                post(config,probe,'waiting')
                checked=day
                log.info('DSU_GROUP_AND_SCHEDULER_VERIFIED')
            if now.hour==8 and now.minute>=55 and ready!=day:
                deliver(config,day,data,bridge,verify,True)
                ready=day
            if now.hour==9 and now.minute<5:
                deliver(config,day,data,bridge,verify)
        except Exception as exc:
            log.warning('DSU_CHECK_INCOMPLETE %s',type(exc).__name__)
        stop.wait(2 if (now.hour==8 and now.minute==59) or (now.hour==9 and now.minute<5) else 30)
