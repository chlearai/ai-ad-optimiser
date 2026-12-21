import tempfile
import datetime as dt
import io
import zipfile
import base64
import hashlib
import time
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock,patch
from scripts import dsu_cloud_sender as sender
from backend.services.wa_recurring import names


def test_delivery():
    today=dt.date(2026,12,28)
    cfg=dict(start='2026-12-22',jid='test@g.us')
    b=io.BytesIO()
    with zipfile.ZipFile(b,'w') as z:z.writestr('xl/workbook.xml','sample')
    files=[]
    for n in names(today):
        raw=b.getvalue() if n.endswith('xlsx') else bytes.fromhex('89504e470d0a1a0a')
        files.append(dict(name=n,data=base64.b64encode(raw).decode(),sha256=hashlib.sha256(raw).hexdigest()))
    statuses=[]
    def fake(config,day,state,count=0):
        statuses.append((state,count))
        if state=='bundle':return dict(state='scheduled',day=day.isoformat(),due=time.time()-1,files=files)
        if state=='claim':return dict(state='claimed')
    with tempfile.TemporaryDirectory() as temp, patch.object(sender,'post',side_effect=fake),patch.object(
            sender,'check_group'),patch.object(sender.requests,'post') as send:
        send.return_value.status_code=200
        send.return_value.json.return_value={'success':True}
        def run(day=today,pre=False):
            sender.deliver(cfg,day,Path(temp),'mock',Mock(),pre)
        run(today-dt.timedelta(days=1))
        assert not statuses
        run(pre=True)
        send.assert_not_called()
        run()
        run()
        assert send.call_count==4 and statuses[-1]==('sent',4)
        assert [Path(c.kwargs['json']['media_path']).name for c in send.call_args_list]==names(today)
        files[2]['sha256']='invalid'
        with TestCase().assertRaises(ValueError):sender.unpack(dict(day=today.isoformat(),files=files),today,temp)


def test_access():
    from backend.routes.whatsapp_scheduler import sender as route,Status
    from fastapi import HTTPException,Response
    db=Mock()
    job=db.query.return_value.filter_by.return_value.with_for_update.return_value.first.return_value
    job.key_hash=hashlib.sha256(b'expected').hexdigest()
    with TestCase().assertRaises(HTTPException):
        route('x',Status(state='bundle',count=0),Response(),'invalid',db)
