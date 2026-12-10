"""Exercise Bhago routes against an isolated database; no production connections."""
import ast
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import json
from datetime import datetime, timezone
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, Column, Integer, String, Text
from sqlalchemy.orm import declarative_base, sessionmaker
from sqlalchemy.pool import StaticPool

Base = declarative_base()


class Account(Base):
    __tablename__ = 'accounts'
    id = Column(Integer, primary_key=True)
    name = Column(String)


class AppSetting(Base):
    __tablename__ = 'app_settings'
    id = Column(Integer, primary_key=True)
    key = Column(String, unique=True)
    value = Column(Text)


class UserAccountAssignment(Base):
    __tablename__ = 'user_account_assignments'
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer)
    account_id = Column(Integer)


class SheetTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine('sqlite://', poolclass=StaticPool, connect_args={'check_same_thread': False})
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine)
        with self.Session() as db:
            db.add_all([Account(id=1, name='Bhago Mobility'), Account(id=2, name='The Little Gym')])
            db.commit()
        self.user = SimpleNamespace(id=10, role='admin', access_insightdesk=True)

        def get_db():
            with self.Session() as db:
                yield db

        def current_user():
            return self.user

        # Load the exact route code without importing unrelated app integrations/auth startup.
        tree = ast.parse(Path('backend/routes/bhago.py').read_text())
        tree.body = [n for n in tree.body if not isinstance(n, ast.ImportFrom) or not (n.module or '').startswith('backend.')]
        ns = dict(get_db=get_db, get_current_user_required=current_user, Account=Account,
                  AppSetting=AppSetting, UserAccountAssignment=UserAccountAssignment)
        exec(compile(tree, 'bhago_routes', 'exec'), ns)
        app = FastAPI()
        app.include_router(ns['router'])
        self.client = TestClient(app)

    def test_links_persist_and_save_independently(self):
        sources = ['swiggy', 'zomato', 'qwqer', 'payment_reminder', 'dialed', 'test', 'test_lead', 'test_payment', 'lead_calling_report', 'payment_calling_report', 'client_lead_calling_report', 'client_payment_reminder_report', 'client_lead_calling_report_new', 'client_payment_reminder_report_new', 'ncr_lead_data', 'ncr_lead_client_report', 'support_transfer_report', 'i_ride_calling_report']
        self.assertEqual(self.client.get('/api/bhago/1/sheets').json()['sheets'], dict.fromkeys(sources, ''))
        for source in sources:
            url = 'https://docs.google.com/spreadsheets/d/' + source + '/edit#gid=0'
            response = self.client.put('/api/bhago/1/sheets/' + source, json={'url': url})
            self.assertEqual(response.status_code, 200, response.text)
        saved = self.client.get('/api/bhago/1/sheets').json()['sheets']
        self.client.put('/api/bhago/1/sheets/swiggy', json={'url': 'https://docs.google.com/spreadsheets/d/replacement/edit'})
        reloaded = self.client.get('/api/bhago/1/sheets').json()['sheets']
        for source in sources[1:]:
            self.assertEqual(saved[source], reloaded[source])
        with self.Session() as db:
            self.assertEqual(db.query(AppSetting).count(), len(sources))

    def test_report_links_are_independent_and_cannot_queue_calls(self):
        for source in ('lead_calling_report', 'payment_calling_report', 'client_lead_calling_report', 'client_payment_reminder_report', 'client_lead_calling_report_new', 'client_payment_reminder_report_new', 'support_transfer_report'):
            url = 'https://docs.google.com/spreadsheets/d/' + source + '/edit#gid=123'
            self.assertEqual(self.client.put('/api/bhago/1/sheets/' + source, json={'url': url}).status_code, 200)
            self.assertEqual(self.client.get('/api/bhago/1/sheets').json()['sheets'][source], url)
            self.assertEqual(self.client.post('/api/bhago/1/run', json={'source': source, 'calling_type': 'lead'}).status_code, 422)
        self.assertEqual(self.client.put('/api/bhago/1/sheets/lead_calling_report', json={'url': ''}).status_code, 200)
        saved = self.client.get('/api/bhago/1/sheets').json()['sheets']
        self.assertEqual(saved['lead_calling_report'], '')
        self.assertIn('payment_calling_report', saved['payment_calling_report'])
        with self.Session() as db:
            self.assertIsNone(db.query(AppSetting).filter_by(key='bhago:1:run:current').first())

    def test_i_ride_report_default_can_be_replaced_or_cleared(self):
        source = 'i_ride_calling_report'
        base = '/api/bhago/1'
        default_url = 'https://docs.google.com/spreadsheets/d/sample-workbook/edit?gid=0#gid=0'
        replacement = 'https://docs.google.com/spreadsheets/d/new-workbook/edit?gid=123#gid=123'
        with patch.dict('os.environ', {'BHAGO_I_RIDE_REPORT_SHEET_URL': default_url}):
            self.assertEqual(self.client.get(f'{base}/sheets').json()['sheets'][source], default_url)
            for url in (replacement, ''):
                self.assertEqual(self.client.put(f'{base}/sheets/{source}', json={'url': url}).status_code, 200)
                self.assertEqual(self.client.get(f'{base}/sheets').json()['sheets'][source], url)
            self.assertEqual(self.client.post(f'{base}/run', json={'source': source, 'calling_type': 'lead'}).status_code, 422)

    def test_ncr_links_persist_without_becoming_run_sources(self):
        source = 'ncr_lead_data'
        report = 'ncr_lead_client_report'
        base = '/api/bhago/1'
        workbook_url = 'https://bhagomobility-my.sharepoint.com/:x:/p/example/workbook?e=example'
        report_url = 'https://docs.google.com/spreadsheets/d/ncr-report/edit'
        for key, url in ((source, workbook_url), (report, report_url)):
            self.assertEqual(self.client.get(f'{base}/sheets').json()['sheets'][key], '')
            response = self.client.put(f'{base}/sheets/{key}', json={'url': url})
            self.assertEqual(response.status_code, 200, response.text)
            response = self.client.post(f'{base}/run', json={'source': key, 'calling_type': 'lead'})
            self.assertEqual(response.status_code, 422)
        for url in (workbook_url, 'https://bhagomobility-my.sharepoint.com.example/:x:/p/file'):
            key = report if url == workbook_url else source
            self.assertEqual(self.client.put(f'{base}/sheets/{key}', json={'url': url}).status_code, 400)
        saved = self.client.get(f'{base}/sheets').json()['sheets']
        self.assertEqual(saved[source], workbook_url)
        self.assertEqual(saved[report], report_url)

    def test_new_client_links_do_not_replace_existing_links(self):
        sources = ('client_lead_calling_report', 'client_payment_reminder_report')
        for source in sources:
            for key in (source, source + '_new'):
                url = 'https://docs.google.com/spreadsheets/d/' + key + '/edit'
                self.assertEqual(self.client.put('/api/bhago/1/sheets/' + key, json={'url': url}).status_code, 200)
        before = self.client.get('/api/bhago/1/sheets').json()['sheets']
        changed = sources[0] + '_new'
        for url in ('https://docs.google.com/spreadsheets/d/replacement/edit', ''):
            self.assertEqual(self.client.put('/api/bhago/1/sheets/' + changed, json={'url': url}).status_code, 200)
            after = self.client.get('/api/bhago/1/sheets').json()['sheets']
            self.assertEqual(after[changed], url)
            for key in (sources[0], sources[1], sources[1] + '_new'):
                self.assertEqual(after[key], before[key])

    def test_invalid_urls_and_sources_do_not_save(self):
        for url in ['javascript:alert(1)', 'https://docs.google.com.evil.test/spreadsheets/d/abc',
                    'https://user@docs.google.com/spreadsheets/d/abc', 'https://example.com/file',
                    'https://docs.google.com/document/d/abc']:
            self.assertEqual(self.client.put('/api/bhago/1/sheets/swiggy', json={'url': url}).status_code, 400)
        self.assertEqual(self.client.put('/api/bhago/1/sheets/other', json={'url': ''}).status_code, 422)
        with self.Session() as db:
            self.assertEqual(db.query(AppSetting).count(), 0)

    def test_other_accounts_and_unassigned_users_are_blocked(self):
        self.assertEqual(self.client.get('/api/bhago/2/sheets').status_code, 404)
        self.assertEqual(self.client.put('/api/bhago/2/sheets/swiggy', json={'url': ''}).status_code, 404)
        self.user.role = 'user'
        self.assertEqual(self.client.get('/api/bhago/1/sheets').status_code, 403)
        self.assertEqual(self.client.put('/api/bhago/1/sheets/swiggy', json={'url': ''}).status_code, 403)
        with self.Session() as db:
            db.add(UserAccountAssignment(user_id=10, account_id=1))
            db.commit()
        self.assertEqual(self.client.put('/api/bhago/1/sheets/swiggy', json={'url': ''}).status_code, 200)

    def test_standby_worker_rejects_run_without_queuing(self):
        self.ready_worker()
        with self.Session() as db:
            row = db.query(AppSetting).filter_by(key='bhago:1:worker').first()
            value = json.loads(row.value)
            value['calling_enabled'] = False
            row.value = json.dumps(value)
            db.commit()
        response = self.client.post('/api/bhago/1/run', json={'source':'test_payment','calling_type':'payment','auto_launch':True})
        self.assertEqual(response.status_code, 409)
        self.assertIn('go-live approval', response.json()['detail'])
        with self.Session() as db:
            self.assertIsNone(db.query(AppSetting).filter_by(key='bhago:1:run:current').first())

    def ready_worker(self):
        with self.Session() as db:
            db.add(AppSetting(key='bhago:1:worker', value=json.dumps({'browser_ready': True, 'updated_at': datetime.now(timezone.utc).isoformat()})))
            db.commit()
        self.client.put('/api/bhago/1/sheets/test', json={'url':'https://docs.google.com/spreadsheets/d/current-test/edit'})

    def test_offline_and_wrong_account_cannot_queue_calls(self):
        body = {'source':'test','calling_type':'payment'}
        self.assertEqual(self.client.post('/api/bhago/1/run', json=body).status_code, 409)
        self.assertEqual(self.client.post('/api/bhago/2/run', json=body).status_code, 404)
        self.assertEqual(self.client.post('/api/bhago/1/run', json={'source':'dialed','calling_type':'lead'}).status_code, 422)

    def test_preview_must_be_ready_and_launch_is_idempotent(self):
        self.ready_worker()
        body = {'source':'test','calling_type':'payment'}
        queued = self.client.post('/api/bhago/1/run', json=body)
        self.assertEqual(queued.status_code, 200, queued.text)
        run = queued.json()['run']
        self.assertEqual(run['state'], 'queued_preview')
        self.assertEqual(self.client.post('/api/bhago/1/run', json=body).status_code, 409)
        endpoint = '/api/bhago/1/run/' + run['id'] + '/launch'
        self.assertEqual(self.client.post(endpoint).status_code, 409)
        with self.Session() as db:
            row = db.query(AppSetting).filter_by(key='bhago:1:run:current').first()
            run.update(state='ready',total=1,counts={})
            row.value = json.dumps(run)
            db.commit()
        self.assertEqual(self.client.post(endpoint).json()['run']['state'], 'queued_launch')
        self.assertEqual(self.client.post(endpoint).status_code, 409)
        self.assertEqual(self.client.get('/api/bhago/2/run').status_code, 404)

    def test_cancel_and_source_rules(self):
        self.ready_worker()
        self.assertEqual(self.client.post('/api/bhago/1/run',json={'source':'swiggy','calling_type':'payment'}).status_code,400)
        self.assertEqual(self.client.post('/api/bhago/1/run',json={'source':'swiggy','calling_type':'lead'}).status_code,400)
        run=self.client.post('/api/bhago/1/run',json={'source':'test','calling_type':'lead'}).json()['run']
        response=self.client.post('/api/bhago/1/run/'+run['id']+'/cancel')
        self.assertEqual(response.json()['run']['state'],'cancelled')
        self.assertEqual(self.client.post('/api/bhago/1/run/'+run['id']+'/launch').status_code,409)

    def test_separate_test_links_and_fixed_calling_types(self):
        self.ready_worker()
        for source in ('test_lead','test_payment'):
            url='https://docs.google.com/spreadsheets/d/'+source+'/edit'
            self.assertEqual(self.client.put('/api/bhago/1/sheets/'+source,json={'url':url}).status_code,200)
        saved=self.client.get('/api/bhago/1/sheets').json()['sheets']
        self.assertNotEqual(saved['test_lead'],saved['test_payment'])
        self.assertIn('current-test',saved['test'])
        for source,correct,wrong in [('test_lead','lead','payment'),('test_payment','payment','lead')]:
            self.assertEqual(self.client.post('/api/bhago/1/run',json={'source':source,'calling_type':wrong}).status_code,400)
            response=self.client.post('/api/bhago/1/run',json={'source':source,'calling_type':correct})
            self.assertEqual(response.status_code,200,response.text)
            run=response.json()['run']
            self.assertEqual(run['source'],source)
            self.assertEqual(self.client.post('/api/bhago/1/run/'+run['id']+'/cancel').status_code,200)

    def test_single_click_intent_is_recorded_once(self):
        self.ready_worker()
        response=self.client.post('/api/bhago/1/run',json={'source':'test','calling_type':'payment','auto_launch':True})
        self.assertEqual(response.status_code,200,response.text)
        self.assertIs(response.json()['run']['auto_launch'],True)
        self.assertEqual(self.client.post('/api/bhago/1/run',json={'source':'test','calling_type':'payment','auto_launch':True}).status_code,409)


if __name__ == '__main__':
    unittest.main()
