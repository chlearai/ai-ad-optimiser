from datetime import datetime, date, timedelta
from unittest.mock import Mock, patch
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from backend.services.wa_recurring import Series,Delivery,IST,reconcile,delivery_id
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import wa_dsu_daily as sender


def test_calendar():
    engine=create_engine('sqlite://')
    Series.__table__.create(engine)
    Delivery.__table__.create(engine)
    with engine.begin() as c:
        c.exec_driver_sql("create table accounts(id integer primary key,name text)")
        c.exec_driver_sql("insert into accounts values(1,'DSU')")
    with Session(engine) as db:
        series=Series(id='sample',owner_id=1,account_id=1,destination='Example',key_hash='hash',
                      starts=date(2026,12,22),enabled=True)
        db.add(series)
        notify=Mock()
        monday=datetime(2026,12,21,9,20,tzinfo=IST)
        reconcile(db,series,monday,notify)
        assert db.query(Delivery).count()==6
        assert all(datetime.fromtimestamp(j.due,IST).weekday()!=6 for j in db.query(Delivery))
        next_mon=monday+timedelta(days=7)
        job=db.get(Delivery,delivery_id('sample',next_mon.date()))
        assert datetime.fromtimestamp(job.due,IST).hour==9
        assert len(job.attachments)==4
        reconcile(db,series,next_mon-timedelta(days=1),notify)
        notify.assert_not_called()
        reconcile(db,series,next_mon-timedelta(minutes=16),notify)
        notify.assert_not_called()
        job.state='review'
        job.sent=2
        with patch.object(db,'query') as query:
            query.return_value.filter_by.return_value.one.return_value.email='test@example.invalid'
            reconcile(db,series,next_mon,notify)
            reconcile(db,series,next_mon,notify)
            notify.assert_called_once()
            job.state='sent'
            job.sent=4
            series.alerted=None
            reconcile(db,series,next_mon,notify)
            notify.assert_called_once()
    with patch.object(sender,'bundle') as read:
        for current in (next_mon-timedelta(days=1,minutes=20),next_mon,monday):
            sender.execute({'start':'2026-12-22'},current)
        read.assert_not_called()
