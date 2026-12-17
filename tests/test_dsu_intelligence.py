from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from fastapi import HTTPException, Response
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.db.models import LeadSquaredLead
from backend.routes.dsu_report import _intelligence_access
from backend.services import dsu_intelligence as li


class DsuIntelligence(TestCase):
    @patch.object(li, 'history')
    def test_contacts_only_for_verified_matching_junk(self, history):
        contact = li.contact_fields(dict(FirstName='Test', LastName='Lead', Phone='00123',
                                         EmailAddress='test@example.org'))
        self.assertEqual(contact, dict(name='Test Lead', mobile='00123', email='test@example.org'))
        record = dict(stage='Junk', complete=True, contact=contact,
                      events=[dict(kind='Feedback', reason='By Mistake Enquired')])
        history.return_value = record
        self.assertEqual(li._review_contact(None, 'a', 'By Mistake Enquired'), dict(id='a', **contact))
        self.assertNotIn('email', li._review_contact(None, 'a', 'Other'))
        for change in [dict(complete=False), dict(stage='Interested')]:
            history.return_value = {**record, **change}
            self.assertNotIn('mobile', li._review_contact(None, 'a', 'By Mistake Enquired'))

    def test_dsu_phone_payload_uses_original_utc_time(self):
        for code, kind in [('22', 'Outbound'), (21, 'Inbound')]:
            event = li.evidence({'EventCode': code, 'CreatedOn': '2026-12-14 19:00:00',
                                 'Data': [{'Key': 'CreatedOn', 'Value': '12/14/2026 7:00:00 PM'}],
                                 'ActivityFields': {'mx_Custom_7': 'Answered', 'Duration': '18',
                                                    'ActivityEvent_Note': 'Caller{=}Private{next}ResourceURL{=}private'}})
            self.assertEqual(event['at'], '2026-12-15T00:30:00+05:30')
            self.assertEqual((event['kind'], event['seconds'], event['status']), (kind, 18, 'Answered'))
            self.assertFalse(event['note'])
            self.assertNotIn('Private', str(event))
        missed = li.evidence({'EventName': 'Inbound Phone Call Activity',
                              'ActivityFields': {'mx_Custom_7': 'Missed', 'mx_Custom_3': '0'}})
        self.assertEqual((missed['kind'], missed['seconds'], missed['status']), ('Inbound', 0, 'Missed'))

    def test_ncx_and_stage(self):
        transcript = li.evidence({'EventCode': 263, 'ActivityFields': {
            'mx_Custom_1': '{"mx_CustomObject_81":"student: 1234567890","other":"hidden"}'}})
        self.assertEqual(transcript['note'], 'student: [redacted]')
        quality = li.evidence({'EventCode': 262, 'mx_Custom_1': {'mx_CustomObject_84': 'Explain fees'}})
        self.assertEqual(quality['note'], 'Explain fees')
        stage = li.evidence({'EventCode': 3002, 'PreviousStage': 'Application Expected', 'CurrentStage': 'Junk'})
        self.assertEqual((stage['status'], stage['outcome']), ('Application Expected', 'Junk'))
        self.assertIn('Ready to fill form', li.evidence({'EventCode': 210, 'mx_Custom_4': 'Ready to fill form'})['note'])

    def test_authorisation(self):
        db = Mock()
        db.query.return_value.filter_by.return_value.first.return_value = None
        with self.assertRaises(HTTPException) as exc:
            _intelligence_access(Response(), db, SimpleNamespace(role="user", access_insightdesk=True, id=4))
        self.assertEqual(exc.exception.status_code, 403)

    def test_cohort_and_isolation(self):
        engine = create_engine('sqlite://')
        LeadSquaredLead.__table__.create(engine)
        with Session(engine) as db:
            for account, pid, source in [(1, 'a', 'GGL-BCA'), (1, 'a', 'GGL-BCA'),
                                         (1, 'b', 'CHL-META'), (1, 'c', 'Organic'), (2, 'd', 'CHL-GGL')]:
                db.add(LeadSquaredLead(account_id=account, prospect_id=pid, source=source,
                    source_campaign='CHLEAR_DSU_BCA_Search', course='BCA', created_on='2026-12-04',
                    raw_json='{"CreatedOn":"2026-12-03 20:00:00"}', application_status='Application Submitted'))
            db.commit()
            with patch.object(li.dsu, '_fetch_dsu_season_spend_by_course', return_value={}), patch.object(
                    li.dsu, '_dsu_meta_by_course', return_value=({}, {}, 'unavailable')):
                report = li.report(db, '2026-12-02', '2026-12-14')
            self.assertEqual(sorted(r['source'] for r in report['leads']), ['Google', 'Meta'])
            self.assertTrue(all(r['submitted'] and r['created'].startswith('2026-12-04T01:30') for r in report['leads']))
            self.assertIsNone(report['spend']['Meta'])
            with patch.object(li, '_get_lsq_credentials', return_value=('', '', '')):
                self.assertEqual([r['id'] for r in li.audit(db, None, ['a', 'c', 'd'])], ['a'])

    def test_legacy_remarks(self):
        event = li.evidence({'EventCode':210,'Fields':[{'Key':'mx_Custom_7','Value':'Wrong number'}],
                             'Data':[{'Key':'NotableEventDescription','Value':'<b>Parent</b> 1234567890'}]})
        self.assertEqual(event['reason'], 'Wrong number')
        self.assertEqual(event['note'], 'Parent [redacted]')
        self.assertIsNone(li.evidence({'EventName':'Email Sent'}))

    @patch.object(li.requests, 'Session')
    def test_page_and_notes(self, factory):
        client = factory.return_value.__enter__.return_value
        client.get.return_value.json.return_value = [{'ProspectID':'a','ProspectStage':'Junk'}]
        def response(data):
            r = Mock()
            r.json.return_value = data
            return r
        client.post.side_effect = [
            response({'RecordCount':3,'ProspectActivities':[{'Id':'1','EventCode':'210',
                      'ActivityFields':{'mx_Custom_6':'By mistake'},'CreatedOn':'2026-12-04 10:00:00'}] * 2}),
            response({'RecordCount':3,'ProspectActivities':[{'Id':'2','EventName':'Outbound Phone Call'}]}),
            response({'List':[{'RelatedProspectId':'a','Note':'Check again'}, {'RelatedProspectId':'b','Note':'Other'}]})]
        result = li.history(('k','s','https://api-in21.leadsquared.com/v2'), 'a')
        self.assertEqual(client.post.call_args_list[1].kwargs['json']['Paging']['Offset'], '2')
        self.assertTrue(result['complete'])
        self.assertEqual(result['stage'], 'Junk')
        self.assertEqual(result['events'][0]['reason'], 'By mistake')
        self.assertEqual([e['kind'] for e in result['events']], ['Feedback','Outbound','Note'])
        self.assertNotIn('Other', str(result))
