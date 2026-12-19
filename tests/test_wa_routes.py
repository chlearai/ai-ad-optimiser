"""Use only synthetic records and the actual API authentication dependencies."""
import os
from unittest import TestCase
from unittest.mock import patch

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import Session

from backend.app import app
from backend.db.database import get_db
from backend.db.models import Account, AccountType, User
from backend.routes.auth import create_access_token
from backend.services import wa_dsu as w, wa_assistant as a


class Routes(TestCase):
    path='/api/wa-scheduler/dsu'

    def setUp(self):
        self.enterContext(patch.dict(os.environ,dict(WA_DSU_OWNER_ID='17',WA_DSU_KEY=Fernet.generate_key().decode(),
            WA_DSU_LIVE='',WA_DSU_AI_MODEL='',WA_DSU_GATEWAY='')))
        engine=create_engine('sqlite://',poolclass=StaticPool,connect_args={'check_same_thread':False})
        for cls in (User,Account,w.Run,w.Settings,w.Log,w.Assessment,w.Check,a.Message):
            cls.__table__.create(engine)
        self.db=Session(engine)
        self.addCleanup(self.db.close)
        self.db.add(Account(id=1,name='DSU',external_id='test',account_type=AccountType.GOOGLE))
        for i in (17,18):
            self.db.add(User(id=i,role='superadmin',email=str(i)+'@example.invalid',hashed_password='test'))
        self.db.commit()
        self.enterContext(patch.dict(app.dependency_overrides,{get_db:lambda:self.db}))
        self.client=TestClient(app)
        self.addCleanup(self.client.close)

    def auth(self,i=17):
        return {'Authorization':'Bearer '+create_access_token({'sub':str(i)+'@example.invalid'})}

    def test_owner_only(self):
        self.assertEqual(self.client.get(self.path).status_code,401)
        self.assertEqual(self.client.get(self.path,headers={'X-Delivery-Key':'not-owner'}).status_code,401)
        self.assertEqual(self.client.get(self.path,headers=self.auth(18)).status_code,403)
        self.assertEqual(self.client.get('/wa-scheduler').status_code,200)
        self.assertEqual(self.client.get('/static/wa-dsu.js').status_code,200)
        response=self.client.get(self.path,headers=self.auth())
        self.assertEqual(response.status_code,200,response.text[:160])
        self.assertIn('no-store',response.headers['cache-control'])
        self.assertFalse(response.json()['enabled'])
        self.assertNotIn(os.environ['WA_DSU_KEY'],response.text)
        self.db.get(Account,1).name='DSI'
        self.db.commit()
        self.assertEqual(self.client.get(self.path,headers=self.auth()).status_code,404)

    def test_controls_and_chat(self):
        result=self.client.post(self.path+'/ask',headers=self.auth(),json={'text':'What’s scheduled?'})
        self.assertIn('9:00 AM',result.json()['text'])
        view=self.client.get(self.path,headers=self.auth()).json()
        self.assertEqual(len(view['messages']),1)
        data={'action':'pause','revision':view['settings']['revision']}
        self.assertEqual(self.client.post(self.path+'/control',headers=self.auth(18),json=data).status_code,403)
        self.assertTrue(self.client.post(self.path+'/control',headers=self.auth(),json=data).json()['paused'])
        self.assertEqual(self.client.post(self.path+'/control',headers=self.auth(),json=data).status_code,409)
        self.assertEqual(self.client.post(self.path+'/control',headers=self.auth(),json=dict(data,client='DSI')).status_code,422)

    def test_recording_review(self):
        from datetime import datetime
        run=w.init_run(self.db,'exceptions',datetime.now(w.IST).date())
        run.version='old'
        run.state='held'
        run.review=[{'signature':'abc','junk':True}]
        self.db.commit()
        command=dict(version='old',signature='abc',reference='11:30 IST 00:24',
                     outcome='Confirmed',support='Partial')
        url=self.path+'/assessment'
        self.assertEqual(self.client.post(url,headers=self.auth(18),json=command).status_code,403)
        self.assertEqual(self.client.post(url,headers=self.auth(),json=dict(command,reference='')).status_code,422)
        self.assertEqual(self.client.post(url,headers=self.auth(),json=command).status_code,200)
        self.assertEqual(self.client.post(url,headers=self.auth(),json=command).status_code,409)
        self.assertEqual(run.state,'pending')
        self.assertNotIn(b'Partial',self.db.get(w.Assessment,'abc').content)
