from datetime import datetime, date, timedelta
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch, Mock
import os
from cryptography.fernet import Fernet
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from fastapi import HTTPException
from backend.services import wa_dsu as w
from backend.routes.wa_dsu import require_owner


class Workflow(TestCase):
    def setUp(self):
        env = patch.dict(os.environ, dict(WA_DSU_OWNER_ID='17', WA_DSU_KEY=Fernet.generate_key().decode(),
            WA_DSU_SENDER_ID='one',WA_DSU_PERFORMANCE_ID='p',WA_DSU_EXCEPTIONS_ID='e',
            WA_DSU_PERFORMANCE_AUDIENCE='aa',WA_DSU_EXCEPTIONS_AUDIENCE='bb',WA_DSU_LIVE=''))
        env.start()
        self.addCleanup(env.stop)
        engine = create_engine('sqlite://')
        for model in [w.Run,w.Settings,w.Log,w.Check,w.Assessment]:
            model.__table__.create(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.now = datetime.fromisoformat("2026-12-21T08:00:00+05:30")
        self.cfg = w.settings(self.db)
        self.cfg.start='2026-12-04'
        self.cfg.through='2026-12-31'
        self.cfg.holidays=['2026-12-19']
        self.db.commit()
        self.provider=Mock()
        self.provider.identity.return_value=True
        self.provider.send.return_value='accepted'
        self.pack=w.Bundle([('daily.png',b'private'),('cum.png',b'2'),('app.png',b'3')], {}, [], 'v1')
        self.enterContext(patch.object(w,'build',side_effect=lambda *args:self.pack))

    def prep(self, kind='performance'):
        with patch.object(w,'build',return_value=self.pack):
            w.prepare(self.db,kind,self.now)
        return self.db.get(w.Run,'2026-12-21-'+kind)

    def test_calendar(self):
        self.assertEqual([str(d) for d in w.coverage(self.cfg,self.now.date())],
                         ['2026-12-18','2026-12-19','2026-12-20'])
        self.assertFalse(w.workday(self.cfg,date(2026,12,20)))
        self.assertFalse(w.workday(self.cfg,date(2027,1,1)))

    def test_owner(self):
        for user in [SimpleNamespace(id=4,role='superadmin',is_active=True),
                     SimpleNamespace(id=17,role='user',is_active=True),
                     SimpleNamespace(id=17,role='admin',is_active=False)]:
            with self.assertRaises(HTTPException):
                require_owner(user)
        self.assertEqual(require_owner(SimpleNamespace(id=17,role='admin',is_active=True)).id,17)

    def test_decision(self):
        self.pack.review=[dict(reason='Missing audio')]
        run=self.prep('exceptions')
        self.assertEqual(run.state,'held')
        self.assertNotIn(b'private',run.payload)
        old=run.version
        w.decision(self.db,run,'approve',old,self.now)
        self.assertEqual(run.state,'ready')
        self.prep('exceptions')
        self.assertEqual(run.state,'ready')
        self.pack.evidence='v2'
        self.prep('exceptions')
        self.assertEqual(run.state,'held')
        with self.assertRaises(w.Blocked):
            w.decision(self.db,run,'approve',old,self.now)
        with patch.object(w,'build',side_effect=w.Blocked('Incomplete')):
            w.prepare(self.db,'exceptions',self.now)
        self.assertEqual(run.state,'blocked')
        self.assertFalse(run.payload)
        with self.assertRaises(w.Blocked):
            w.decision(self.db,run,'approve',run.version,self.now)

    def test_dispatch(self):
        run=self.prep()
        now=self.now+timedelta(hours=1)
        self.assertFalse(w.enabled())
        w.dispatch(self.db,run,now,self.provider)
        self.provider.send.assert_not_called()
        with patch.object(w,'enabled',return_value=True):
            self.cfg.paused=True
            self.db.commit()
            w.dispatch(self.db,run,now,self.provider)
            self.provider.send.assert_not_called()
            self.cfg.paused=False
            self.db.commit()
            self.provider.identity.return_value=False
            w.dispatch(self.db,run,now,self.provider)
            self.provider.send.assert_not_called()
            self.provider.identity.return_value=True
            self.now=now-timedelta(minutes=3)
            run=self.prep()
            for _ in range(2):
                w.dispatch(self.db,run,now,self.provider)
            self.assertEqual(self.provider.send.call_count,3)
            self.assertEqual(run.state,'accepted')
            self.assertFalse(run.payload)

    def test_ambiguous(self):
        self.now=self.now.replace(hour=8,minute=57)
        run=self.prep()
        self.provider.send.side_effect=['accepted',TimeoutError()]
        with patch.object(w,'enabled',return_value=True):
            for _ in range(2):
                w.dispatch(self.db,run,self.now+timedelta(minutes=3),self.provider)
        self.assertEqual(run.state,'uncertain')
        self.assertEqual(run.sent,1)
        self.assertEqual(self.provider.send.call_count,2)

    def test_stale(self):
        run=self.prep()
        with patch.object(w,'enabled',return_value=True):
            w.dispatch(self.db,run,self.now+timedelta(hours=1),self.provider)
        self.provider.send.assert_not_called()

    def test_pins_and_partial_or_retry(self):
        self.now=self.now.replace(hour=8,minute=56)
        run=self.prep()
        due=self.now+timedelta(minutes=4)
        with patch.object(w,'enabled',return_value=True):
            with patch.dict(os.environ,{'WA_DSU_PERFORMANCE_AUDIENCE':'changed'}):
                w.dispatch(self.db,run,due,self.provider)
                self.provider.send.assert_not_called()
            self.prep()
            self.provider.send.side_effect=['rejected-transient','accepted','rejected-transient']
            w.dispatch(self.db,run,due,self.provider)
            self.assertEqual(run.state,'ready')
            w.dispatch(self.db,run,due+timedelta(minutes=1),self.provider)
            self.assertEqual(run.state,'uncertain')
            w.dispatch(self.db,run,due+timedelta(minutes=2),self.provider)
            self.assertEqual(self.provider.send.call_count,3)

    def test_no_backlog_and_expiry(self):
        run=self.prep()
        w.tick(self.db,self.now.replace(hour=9,minute=6),'performance')
        self.assertEqual(run.state,'missed')
        w.prune(self.db,self.now+timedelta(days=1))
        self.assertFalse(run.payload)

    def test_changed_calendar_cancels_recheck(self):
        run=self.prep()
        run.payload=b'damaged'
        self.db.commit()
        with self.assertRaises(w.Blocked):
            w.protected_files(run)

    def test_explicit_hold_survives_regeneration(self):
        run=self.prep()
        w.decision(self.db,run,'hold',run.version,self.now)
        self.pack.evidence='changed'
        self.prep()
        self.assertEqual(run.state,'held')

    def test_late_refresh_needs_send_now(self):
        self.now=self.now.replace(hour=9,minute=1)
        run=self.prep()
        with patch.object(w,'enabled',return_value=True):
            w.dispatch(self.db,run,self.now,self.provider)
            self.provider.send.assert_not_called()
            self.assertEqual(run.state,'missed')

    def test_release_revalidates(self):
        self.now=self.now.replace(minute=56)
        self.pack.review=[{'reason':'Unverified'}]
        run=self.prep('exceptions')
        w.decision(self.db,run,'approve',run.version,self.now)
        with patch.object(w,'enabled',return_value=True),patch.object(w,'build',side_effect=w.Blocked('Missing contact')):
            w.dispatch(self.db,run,self.now+timedelta(minutes=4),self.provider)
        self.provider.send.assert_not_called()
        self.assertEqual(run.state,'blocked')

    def test_receipt_after_timeout(self):
        self.now=self.now.replace(minute=56)
        run=self.prep()
        self.provider.send.side_effect=['accepted',TimeoutError()]
        keys=[run.id+'-0',run.id+'-1']
        self.provider.call.return_value={keys[0]:'delivered',keys[1]:'accepted'}
        with patch.object(w,'enabled',return_value=True),patch.object(w,'Gateway',return_value=self.provider):
            w.dispatch(self.db,run,self.now+timedelta(minutes=4),self.provider)
            w.tick(self.db,self.now.replace(hour=9,minute=10),'performance')
        self.assertEqual(self.provider.call.call_args.args[1]['keys'],keys)
        self.assertEqual(run.sent,2)
        self.assertEqual(run.state,'uncertain')

    def test_health_requires_identity(self):
        with patch.object(w,'enabled',return_value=True):
            self.provider.identity.return_value=False
            self.assertFalse(w.healthy('performance',self.provider))

    def test_two_sessions(self):
        self.now=self.now.replace(minute=56)
        run=self.prep()
        with Session(self.db.bind) as other, patch.object(w,'enabled',return_value=True):
            stale=other.get(w.Run,run.id)
            due=self.now+timedelta(minutes=4)
            w.dispatch(self.db,run,due,self.provider)
            w.dispatch(other,stale,due,self.provider)
            self.assertEqual(self.provider.send.call_count,3)

    def test_private_alert_deduplication(self):
        self.pack.review=[{'reason':'Missing call recording'}]
        self.prep('exceptions')
        with patch.object(w,'enabled',return_value=True),patch.dict(os.environ,{'WA_DSU_ALERT_OWNER':'owner'}):
            self.provider.call.side_effect=[{'verified':True,'owner':'owner','sender':'one'},{'status':'accepted'}]
            w.alert_owner(self.db,self.now.replace(minute=30),self.provider)
            w.alert_owner(self.db,self.now.replace(minute=31),self.provider)
        self.assertEqual(self.provider.call.call_count,2)
        self.assertNotIn('recording',str(self.provider.call.call_args))

    def test_recovery_only_after_reconciliation(self):
        self.now=self.now.replace(minute=56)
        run=self.prep()
        due=self.now+timedelta(minutes=4)
        later=due+timedelta(minutes=10)
        self.provider.send.side_effect=['accepted',TimeoutError(),'accepted','accepted']
        with patch.object(w,'enabled',return_value=True),patch.object(w,'Gateway',return_value=self.provider):
            w.dispatch(self.db,run,due,self.provider)
            with self.assertRaises(w.Blocked):
                w.decision(self.db,run,'recover',run.version,due)
            self.provider.call.return_value={run.id+'-0':'delivered',run.id+'-1':'rejected'}
            w.tick(self.db,later,'performance')
            w.probe(self.db,later)
            w.decision(self.db,run,'recover',run.version,later)
            w.dispatch(self.db,run,later,self.provider)
        self.assertEqual([c.args[2] for c in self.provider.send.call_args_list],
                         ['daily.png','cum.png','cum.png','app.png'])
        self.assertEqual(run.state,'accepted')
