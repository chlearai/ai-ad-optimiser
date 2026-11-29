import datetime as dt
import unittest
from unittest.mock import patch
import insightdesk_bridge as bridge
import outcomes


class ApprovedExtraAttemptTests(unittest.TestCase):
    def rows(self):
        def call(n):return {'Session ID':str(n),'Time':'2026-11-27 12:00:00','Status':'failed','Duration':'00:00'}
        return [{'prior_calls':[call(1),call(2)],'approved_attempt_limit':3} for _ in range(100)]+[{'prior_calls':[call(1)]},{'prior_calls':[call(1)]},{}]

    def test_one_off_103_lead_campaign_has_one_attempt_only(self):
        run={'calling_type':'lead','approved_extra_attempt_date':'2026-11-28','approved_extra_attempt_count':100}
        self.assertEqual(bridge.campaign_attempt_budget(run,self.rows(),dt.date(2026,11,28)),1)

    def test_available_subset_never_exceeds_the_approved_100_extra_leads(self):
        run={'calling_type':'lead','approved_extra_attempt_date':'2026-11-28','approved_extra_attempt_count':61}
        rows=self.rows()[:61]+self.rows()[-3:]
        self.assertEqual(bridge.campaign_attempt_budget(run,rows,dt.date(2026,11,28)),1)

    def test_automatic_lead_queue_excludes_phone_previously_answered_on_another_row(self):
        from backlog import eligible
        r={'phone':'+919999999999','name':'Rider','sourceDate':'2026-11-27',
           'source_ref':{'row_id':'new','source':'swiggy','row':2}}
        call={'Session ID':'old','Time':'2026-11-26 12:00:00','Status':'ended','Duration':'01:00'}
        self.assertEqual(eligible([r],dt.date(2026,11,28),{},phone_history={r['phone']:[call]}),[])

    def test_exception_cannot_apply_on_another_day_or_to_payment(self):
        for run in [
            {'calling_type':'lead','approved_extra_attempt_date':'2026-11-27','approved_extra_attempt_count':100},
            {'calling_type':'payment','approved_extra_attempt_date':'2026-11-28','approved_extra_attempt_count':100}]:
            with self.assertRaises(ValueError):bridge.campaign_attempt_budget(run,self.rows(),dt.date(2026,11,28))

    def test_answered_lead_or_wrong_count_is_rejected(self):
        run={'calling_type':'lead','approved_extra_attempt_date':'2026-11-28','approved_extra_attempt_count':100}
        rows=self.rows();rows[0]['prior_calls'][0].update(Status='ended',Duration='00:30')
        with self.assertRaises(ValueError):bridge.campaign_attempt_budget(run,rows,dt.date(2026,11,28))
        with self.assertRaises(ValueError):bridge.campaign_attempt_budget(run,self.rows()[:-1],dt.date(2026,11,28))

    def test_default_daily_budget_remains_two_attempts(self):
        self.assertEqual(bridge.campaign_attempt_budget({'requested_by':'daily_backlog'},[{}]),2)
        with self.assertRaises(ValueError):bridge.campaign_attempt_budget({'requested_by':'daily_backlog'},self.rows())

    def test_third_attempt_columns_require_explicit_recipient_limit(self):
        self.assertNotIn('Attempt 3 - Call ID',outcomes.columns('lead'))
        self.assertIn('Attempt 3 - Call ID',outcomes.columns('lead',3))

if __name__=='__main__':unittest.main()
