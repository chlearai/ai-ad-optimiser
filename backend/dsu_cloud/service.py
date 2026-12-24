"""Isolated LSQ audit. Only dated, complete report bundles may leave this process."""
import base64
from datetime import datetime,timedelta,timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from cryptography.fernet import Fernet
from sqlalchemy import Column,String,Text
from sqlalchemy.orm import declarative_base
from backend.db.database import SessionLocal

# Provisioned separately with RLS. Keep it out of the application's reflected metadata.
PrivateBase=declarative_base()

ROOT=Path(__file__).resolve().parent
IST=timezone(timedelta(hours=5,minutes=30))
log=logging.getLogger('dsu.cloud')


class Vault(PrivateBase):
    __tablename__='insightdesk_dsu_private'
    name=Column(String,primary_key=True)
    encrypted=Column(Text,nullable=False)


def save(db,name,value):
    cipher=Fernet(os.environ['DSU_REPORT_KEY'].strip().encode())
    db.merge(Vault(name=name,encrypted=cipher.encrypt(json.dumps(value).encode()).decode()))


def read(db,name):
    item=db.get(Vault,name)
    if not item:return None
    cipher=Fernet(os.environ['DSU_REPORT_KEY'].strip().encode())
    return json.loads(cipher.decrypt(item.encrypted.encode()))


def collect(folder,day):
    from backend.services.wa_recurring import names
    dest=folder/'DSU-Escalations'/day.isoformat()
    meta=json.loads((dest/'verified-delivery.json').read_text())
    if (json.loads((dest/'review-queue.json').read_text()) or not meta['total']
        or meta['end']!=(day-timedelta(days=1)).isoformat()
        or datetime.fromisoformat(meta['asOf']).astimezone(IST).date()!=day
        or day.weekday()==0 and not meta['weekend']):
        raise ValueError('Incomplete audit')
    files=[]
    for name,item in zip(names(day),meta['files'],strict=True):
        data=(dest/name).read_bytes()
        if hashlib.sha256(data).hexdigest()!=item['sha256']:
            raise ValueError('Invalid digest')
        files.append(dict(name=name,sha256=item['sha256'],data=base64.b64encode(data).decode()))
    return dict(day=day.isoformat(),asOf=meta['asOf'],files=files)


def generate(day,book):
    with tempfile.TemporaryDirectory(prefix='dsu-private-') as tmp:
        root=Path(tmp)
        env={'PATH':os.environ['PATH'],'DATABASE_URL':os.environ['DATABASE_URL'],
             'DSU_WORK':tmp,'TMPDIR':tmp,'PYTHONUTF8':'1'}
        if os.getenv('DSU_AUDIT_MODEL') and os.getenv('DSU_AUDIO_APPROVED')=='true':
            api_key=os.getenv('GEMINI_API_KEY') or os.getenv('gemini_api_key')
            if not api_key:raise RuntimeError('Missing configured audit credential')
            env.update(DSU_AUDIT_MODEL=os.environ['DSU_AUDIT_MODEL'],GEMINI_API_KEY=api_key)
        if os.name=='nt':
            env.update({k:os.environ[k] for k in ('SystemRoot','USERPROFILE','TEMP','TMP')})
        (root/'dsu-audio-decisions.json').write_text(json.dumps(book))
        result=subprocess.run([sys.executable,'-B',str(ROOT/'dsu_daily_read.py')],
            env=env,capture_output=True,timeout=3000)
        if result.returncode:
            import re
            match=re.search(rb'DSU_STOP (\w+) ([\w-]+)',result.stdout)
            if match:log.warning('DSU_CLOUD_STAGE %s',match.group(0).decode())
            queue=root/'DSU-Escalations'/day.isoformat()/'review-queue.json'
            if queue.exists() and json.loads(queue.read_text()):
                raise RuntimeError('Evidence pending')
            raise RuntimeError('LSQ or file validation')
        payload=collect(root,day)
        book.update(json.loads((root/'dsu-audio-decisions.json').read_text()))
        return payload


def tick():
    if not os.getenv('DSU_REPORT_KEY'):return
    now=datetime.now(IST)
    day=now.date()
    name=day.isoformat()
    verify=os.getenv('DSU_VERIFY_DAY')==name and now.hour>=9
    if not verify and not 3<=now.hour<9:return
    with SessionLocal.begin() as db:
        if db.get(Vault,name):return
        # The library is seeded once from the prior verified reviews.
        book=read(db,'reviews')
        if not book:return
        lock=db.query(Vault).filter_by(name='attempt').with_for_update(skip_locked=True).first()
        if not lock:return
        last=read(db,'attempt')
        if not verify and last.get('day')==name and now.timestamp()-last['at']<1500:
            return
        check_id=name+'/'+os.getenv('RAILWAY_DEPLOYMENT_ID','local')
        if verify and last.get('verify')==check_id:return
        save(db,'attempt',dict(day=name,at=now.timestamp(),verify=check_id if verify else ''))
    try:
        payload=generate(day,book)
        with SessionLocal.begin() as db:
            save(db,'reviews',{**book,**(read(db,'reviews') or {})})
            if not verify:
                save(db,name,payload)
            db.query(Vault).filter(Vault.name<(day-timedelta(days=2)).isoformat()).delete()
        log.info('DSU_CLOUD_VERIFIED %s files=4',name)
    except Exception as exc:
        log.warning('DSU_CLOUD_WITHHELD %s %s',name,str(exc) if type(exc)==RuntimeError else type(exc).__name__)
