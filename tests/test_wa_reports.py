import unittest
from datetime import date, datetime, timedelta
from io import BytesIO
from openpyxl import load_workbook
from PIL import Image
from backend.services import wa_reports as r


class Reports(unittest.TestCase):
    now = datetime.fromisoformat('2026-12-21T08:00:00+05:30')
    row = dict(course='B.Tech', leads=1, google_leads=1, meta_leads=0, spend=1200,
               google_spend=1200, meta_spend=0, cpl=1200)
    app = dict(course='B.Tech', submitted=1, google_submitted=1, meta_submitted=0, spend=1200,
               google_spend=1200, meta_spend=0, cpa=1200)

    def apps(self):
        zero = {k: 0 if k != 'course' else 'Total' for k in self.app}
        return dict(campus4_rows=[self.app], campus3_rows=[], other_rows=[],
                    campus4_total=self.app, campus3_total=zero, grand_total=self.app)

    def lead(self, **kw):
        return dict(dict(id='test', program='B.Tech', source='Google', stage='Junk',
                         date='2026-12-18', created=(self.now-timedelta(hours=72)).isoformat(),
                         events=[], profile=True, complete=True, notesRead=True,
                         contact={'name': '=TEST', 'email': 'test@example.invalid'}), **kw)

    def test_narrative_needs_separate_review(self):
        lead = self.lead()
        evidence = dict(outcome='Exclude',support='Supported',reference='11:00 IST 00:02')
        for verdict, height in [('Unknown',1530),('Not confirmed',1646),('Irrelevant',1646)]:
            evidence['relevance'] = verdict
            report = r.exceptions([lead],self.now,{r.case_signature(lead):evidence})
            self.assertEqual(Image.open(BytesIO(report.files[0][1])).height,height)
        self.assertEqual(r.rupees(104932.86188874 + 7900.66),'₹1,12,834')

    def test_performance(self):
        dates = [date(2026, 12, 19), date(2026, 12, 20)]
        result = r.performance({dates[0]: [], dates[1]: [self.row]}, [self.row], self.apps())
        self.assertEqual(len(result.files), 4)
        self.assertEqual(result.metrics['leads'], 1)
        for name, data in result.files:
            self.assertTrue(name.endswith('.png'))
            Image.open(BytesIO(data)).verify()
        self.assertFalse(result.review)
        for bad in [dict(self.row, meta_spend=None), dict(self.row, spend=500), dict(self.row, leads=4)]:
            with self.assertRaises(r.Blocked):
                r.performance({dates[0]: [bad]}, [self.row], self.apps())

    def test_exceptions(self):
        res = r.exceptions([self.lead()], self.now)
        self.assertEqual(len(res.files), 4)
        self.assertEqual(res.metrics['bands'], [0, 1, 0])
        self.assertEqual(res.metrics['overlap'], 1)
        self.assertTrue(res.review)
        for name, blob in res.files[1:]:
            book = load_workbook(BytesIO(blob))
            self.assertEqual(book.active.max_row, 2)
            self.assertFalse(any(c.data_type=='f' for c in book.active[2]))
            book.close()
        self.assertEqual(r.exceptions([], self.now).metrics['paid'], 0)

    def test_incomplete(self):
        for change in [dict(contact={}),dict(complete=False),dict(profile=False),dict(events=[dict(kind='Outbound',at=None)])]:
            with self.assertRaises(r.Blocked):
                r.exceptions([self.lead(**change)], self.now)
        with self.assertRaises(r.Blocked):
            r.exceptions([self.lead(), self.lead()], self.now)

    def test_fresh_unique_mirror(self):
        a,b=self.lead(),self.lead(id='test2')
        with self.assertRaises(r.Blocked):
            r.verify_mirror([a,a],{'test':a,'test2':b},self.now.timestamp(),self.now)
        with self.assertRaises(r.Blocked):
            r.verify_mirror([],{},self.now.timestamp()-7200,self.now)
        with self.assertRaises(r.Blocked):
            r.verify_mirror([],{},None,self.now)
        r.verify_mirror([],{},self.now.timestamp()-30,self.now)

    def test_conflicting_feedback(self):
        time = self.now - timedelta(hours=1)
        events = [dict(kind='Outbound', at=time.isoformat(), status='Answered', seconds=8),
                  dict(kind='Feedback', at=(time+timedelta(minutes=10)).isoformat(), status='Busy')]
        res = r.exceptions([self.lead(events=events, stage='Active')], self.now)
        self.assertTrue(res.review)
        self.assertEqual(res.metrics['late'], 0)
        self.assertEqual(res.metrics['review'], 1)

    def test_only_identical_evidence_reuses_review(self):
        lead=self.lead()
        pending=r.exceptions([lead],self.now)
        signature=pending.review[0]['signature']
        approved={signature:dict(outcome='Exclude',support='Supported',reference='Call 11:00 IST, 00:36')}
        cleared=r.exceptions([lead],self.now,approved)
        self.assertFalse(cleared.review)
        self.assertEqual(cleared.metrics['review'],0)
        self.assertEqual(cleared.metrics['junk'],1)
        self.assertEqual(cleared.metrics['overlap'],0)
        self.assertTrue(r.exceptions([dict(lead,callStatus='Changed')],self.now,approved).review)
