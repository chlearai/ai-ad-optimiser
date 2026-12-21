"""Use the central schedule to deliver only today's verified DSU audit."""
import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parent))
import wa_delivery as wa


def bundle(root,day):
    folder=(root/'DSU-Escalations'/day.isoformat()).resolve()
    meta=json.loads((folder/'verified-delivery.json').read_text(encoding='utf8'))
    stamp=dt.datetime.fromisoformat(meta['asOf']).astimezone(wa.IST)
    wa.require(stamp.date()==day and meta['end']==(day-dt.timedelta(days=1)).isoformat(),'Stale report')
    wa.require(meta['total']>0 and json.loads((folder/'review-queue.json').read_text())==[],'Incomplete review')
    audit=json.loads((root/('dsu-audit-'+meta['end']+'.json')).read_text(encoding='utf8'))
    wa.require(meta['asOf']==audit['asOf'] and meta['total']==len(audit['leads']),'Audit changed')
    if day.weekday()==0:
        wa.require(meta['weekend'] and meta['weekend'][0]==(day-dt.timedelta(days=2)).isoformat(),'Weekend missing')
    names=['DSU_'+prefix+'_'+day.strftime('%d-%b-%Y')+ext for prefix,ext in (
        ('Daily_Escalation','.png'),('Unattempted_Above_24Hrs','.xlsx'),
        ('Disposition_Review','.xlsx'),('Junk_Analysis','.xlsx'))]
    wa.require([f['path'] for f in meta['files']]==[(folder/name).as_posix() for name in names],'Unexpected attachments')
    return folder,meta['files']


def ensure_bridge():
    try:
        import socket
        with socket.create_connection(('127.0.0.1',8080),timeout=2):
            return
    except OSError:
        subprocess.Popen([str(wa.BRIDGE/'whatsapp-bridge.exe')],cwd=wa.BRIDGE,
            creationflags=subprocess.CREATE_NO_WINDOW,stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        time.sleep(6)


def execute(config,now,preflight=False):
    day=now.date()
    if day.weekday()==6 or day.isoformat()<config['start']:
        return
    due=int(dt.datetime.combine(day,dt.time(9),tzinfo=wa.IST).timestamp())
    if not preflight and not due<=now.timestamp()<due+300:
        return
    root=Path(config['root'])
    folder,files=bundle(root,day)
    ident=hashlib.sha256((config['series']+'/'+day.isoformat()).encode()).hexdigest()
    job={'endpoint':config['base']+'/'+ident+'/sender','key':config['key'],'files':files,
         'group':config['group'],'jid':config['jid']}
    manifest=folder/'central.json'
    if not preflight and not manifest.exists():
        tmp=manifest.with_suffix('.tmp')
        tmp.write_text(json.dumps(job),encoding='utf8')
        tmp.replace(manifest)
    if not preflight:
        wa.require(json.loads(manifest.read_text(encoding='utf8'))==job,'Bundle changed')
    if not preflight and manifest.with_suffix('.log').exists():
        return wa.run(manifest)
    status=wa.sync(job,'waiting',0)
    if status['state']=='cancelled':return
    wa.require(status==dict(state='scheduled',due=due),'No matching schedule')
    ensure_bridge()
    wa.validate(job)
    if not preflight:
        wa.run(manifest)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('config',type=Path)
    parser.add_argument('--preflight',action='store_true')
    args=parser.parse_args()
    config=json.loads(args.config.read_text(encoding='utf8'))
    try:
        execute(config,dt.datetime.now(wa.IST),args.preflight)
    except Exception as exc:
        with args.config.with_suffix('.errors').open('a') as log:
            print(dt.datetime.now(wa.IST).isoformat(),type(exc).__name__,file=log)
        raise
