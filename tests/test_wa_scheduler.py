import json, hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from datetime import datetime
from unittest import TestCase
from fastapi import HTTPException, Response
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from backend.routes import whatsapp_scheduler as queue
from scripts import wa_delivery as worker


def test_fixed_send_and_duplicate_guard():
    with TemporaryDirectory() as temp:
        f=Path(temp)/'example.json'
        items=[]
        for n in range(4):
            p=Path(temp).resolve()/f'file{n}.png'
            p.write_bytes(b'\x89PNG\r\n\x1a\n')
            items.append(dict(path=p.as_posix(),sha256=hashlib.sha256(p.read_bytes()).hexdigest()))
        f.write_text(json.dumps(dict(group='Test',jid='123@g.us',fixed=120,files=items)))
        with patch.object(worker,'clock',return_value=110) as clock, patch.object(worker,'check_bridge'), patch.object(worker,'post',return_value={'success':True}) as post:
            worker.run(f)
            post.assert_not_called()
            clock.return_value=120
            worker.run(f)
            worker.run(f)
            assert [c.args[1]['media_path'] for c in post.call_args_list]==[x['path'] for x in items]
            assert json.loads(f.with_suffix('.log').read_text().splitlines()[-1])['count']==4
            other=f.with_name('partial.json')
            other.write_bytes(f.read_bytes())
            post.reset_mock()
            post.side_effect=[{'success':True},TimeoutError()]
            with TestCase().assertRaises(TimeoutError): worker.run(other)
            worker.run(other)
            assert post.call_count==2
            assert json.loads(other.with_suffix('.log').read_text().splitlines()[-1])['state']=='review'
            third=f.with_name('changed.json')
            third.write_bytes(f.read_bytes())
            p.write_bytes(b'changed')
            with TestCase().assertRaises(ValueError): worker.run(third)
            assert post.call_count==2


def test_account_and_sender_guards():
    engine=create_engine('sqlite://')
    queue.Delivery.__table__.create(engine)
    with Session(engine) as db, patch.object(queue.time,'time',return_value=1800000000) as now:
        db.add(queue.Delivery(id='a',account_id=1,destination='group',attachments=['one.xlsx'],
            key_hash=hashlib.sha256(b'secret').hexdigest(),fixed=False,state='ready',updated=int(now())))
        db.commit()
        user=SimpleNamespace(id=1,role='viewer')
        with TestCase().assertRaises(HTTPException):queue.admin(user)
        user.role='admin'
        date=datetime.fromtimestamp(now()+600,queue.IST).strftime('%Y-%m-%dT%H:%M')
        with TestCase().assertRaises(HTTPException):queue.schedule('a',queue.Change(account_id=2,when=date),user,db)
        queue.schedule('a',queue.Change(account_id=1,when=date),user,db)
        def report(state,count=0,key='secret'):
            return queue.sender('a',queue.Status(state=state,count=count),Response(),key,db)
        with TestCase().assertRaises(HTTPException):report('claim')
        now.return_value+=600
        with TestCase().assertRaises(HTTPException):report('claim',key='wrong')
        assert report('claim')['state']=='claimed'
        with TestCase().assertRaises(HTTPException):report('claim')
        with TestCase().assertRaises(HTTPException):report('sent',0)
        assert report('sent',1)['state']=='sent'
