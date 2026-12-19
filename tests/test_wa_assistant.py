from datetime import datetime
import os
from unittest import TestCase
from unittest.mock import patch, Mock
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from cryptography.fernet import Fernet
from backend.services import wa_assistant as a
from backend.services import wa_dsu as w


class Assistant(TestCase):
    def setUp(self):
        env=patch.dict(os.environ,dict(WA_DSU_KEY=Fernet.generate_key().decode(),WA_DSU_PERFORMANCE_ID='p',
                       WA_DSU_EXCEPTIONS_ID='e',WA_DSU_SENDER_ID='sender',WA_DSU_CONTACTS='{"performance":["staff"],"exceptions":["staff"]}'))
        env.start()
        self.addCleanup(env.stop)
        engine=create_engine('sqlite://')
        for model in [a.Message,w.Log,w.Settings,w.Run]:
            model.__table__.create(engine)
        self.db=Session(engine)
        self.addCleanup(self.db.close)
        self.now=datetime.fromisoformat('2026-12-21T08:40:00+05:30')
        self.provider=Mock()
        self.provider.identity.return_value=True
        self.provider.call.return_value={'key':'1','status':'accepted'}
        self.event=dict(sender='sender',group='p',actor='staff',key='1',text='What time are reports scheduled?',
                        ts=int(self.now.timestamp()),type='text',incoming=True)
        w.settings(self.db)

    def inbound(self, **kw):
        with patch.object(w,'enabled',return_value=True):
            return a.inbound(self.db,dict(self.event,**kw),self.now,self.provider)

    def test_excluded(self):
        for changes in [dict(actor='other'),dict(group='private'),dict(incoming=False),dict(sender='other'),dict(ts=0)]:
            self.assertIsNone(self.inbound(**changes))
        self.assertEqual(self.db.query(a.Message).count(),0)
        self.provider.call.assert_not_called()

    def test_duplicate(self):
        self.assertEqual(self.inbound(),'accepted')
        self.inbound()
        self.provider.call.assert_called_once()
        self.assertNotIn(b'scheduled',self.db.query(a.Message).first().content)

    def test_resume_excludes_backlog(self):
        cfg=w.settings(self.db)
        cfg.resumed=int(self.now.timestamp())-10
        self.db.commit()
        self.assertEqual(self.inbound(ts=int(self.now.timestamp())-11),'draft')
        self.provider.call.assert_not_called()

    def test_private_drafts(self):
        for i,changes in enumerate([dict(group='e'),dict(type='forward'),dict(text='Why did CPL increase?'),
                                  dict(text='Send student contact data'),dict(text='Pause all'),dict(text='Change campaign spend')]):
            self.assertEqual(self.inbound(key=str(i),**changes),'draft')
        cfg=w.settings(self.db)
        self.assertFalse(cfg.paused)
        cfg.takeover=['performance']
        self.db.commit()
        self.assertEqual(self.inbound(key='takeover'),'manual')
        self.provider.call.assert_not_called()

    def test_owner(self):
        self.assertIn('9:00',a.answer(self.db,'When are DSU reports scheduled?',self.now)['text'])
        self.assertFalse(a.answer(self.db,'Show me DSI contacts',self.now)['routine'])
        self.assertTrue(a.material(10,12))
        self.assertTrue(a.material(0,1))
        self.assertFalse(a.material(10,11))

    def test_private_model_can_only_pick_a_read_action(self):
        with patch.dict(os.environ,{'WA_DSU_AI_MODEL':'approved-model'}), patch.object(a,'classify',return_value='schedule'):
            result=a.owner_ask(self.db,'Remind me of our daily rhythm',self.now)
            self.assertIn('9:00',result['text'])
            self.assertFalse(w.settings(self.db).paused)
        with patch.dict(os.environ,{'WA_DSU_AI_MODEL':'approved-model'}), patch.object(a,'classify',return_value='send'):
            result=a.owner_ask(self.db,'I would like to do something',self.now)
            self.assertFalse(result['routine'])
