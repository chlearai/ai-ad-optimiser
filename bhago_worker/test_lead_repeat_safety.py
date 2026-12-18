import datetime as dt
import unittest
from unittest.mock import patch
import backlog
import outcomes


class LeadRepeatSafetyTests(unittest.TestCase):
    def call(self,status='failed',duration='00:00',ident='a'):
        return {'Session ID':ident,'Time':'2026-11-28 12:00:00','Status':status,'Duration':duration,'End Reason':'No answer'}
    def job(self,prior=None):
        return {'runId':'current','type':'lead','source':'lead_batch','recipients':[
            {'phone':'+919999999999','name':'New name','sourceDate':'2026-11-28','prior_calls':prior or [],
             'source_ref':{'source':'zomato','row_id':'new','row':2}}]}
    def check(self,job,history,blocked=()):
        self.assertTrue(hasattr(backlog,'validate_lead_job'),'Missing final phone-history launch guard')
        return backlog.validate_lead_job(job,history,set(blocked))
    def test_answered_phone_blocked_after_row_name_date_or_source_changes(self):
        with self.assertRaises(ValueError):self.check(self.job(),{'+919999999999':[self.call('ended','01:00')]})
    def test_zero_second_connected_status_is_not_an_unconnected_lead(self):
        self.assertTrue(hasattr(outcomes,'lead_has_connected'))
        self.assertTrue(outcomes.lead_has_connected([self.call('completed','00:00')]))
    def test_connected_leads_are_blocked_even_in_merch_catchup(self):
        from insightdesk_bridge import IST
        today=dt.datetime.now(IST).date()
        recipient=self.job()['recipients'][0]
        prior=dict(self.call('ended','01:00'),Outcome='Not interested')
        history={recipient['phone']:[prior]}
        job=dict(self.job([prior]),_merch_catchup_day=today.isoformat())
        with patch.object(backlog,'is_merch_catchup',return_value=True):
            self.assertEqual(backlog.eligible([recipient],today,{},phone_history=history,merch_catchup=True),[])
            with self.assertRaisesRegex(ValueError,'Previously connected lead'):
                self.check(job,history)
    def test_uncertain_prior_submission_blocks_even_if_one_failed_call_is_known(self):
        prior=[self.call()]
        with self.assertRaises(ValueError):self.check(self.job(prior),{'+919999999999':prior},['+919999999999'])
    def test_fresh_and_verified_once_unconnected_are_allowed(self):
        self.check(self.job(),{})
        prior=[self.call()];self.check(self.job(prior),{'+919999999999':prior})
    def test_missing_prior_attempt_in_job_cannot_reset_retry_budget(self):
        with self.assertRaises(ValueError):self.check(self.job(),{'+919999999999':[self.call()]})
    def test_two_attempts_cannot_repeat_without_a_current_dated_exception(self):
        prior=[self.call(ident='a'),self.call(ident='b')]
        with self.assertRaises(ValueError):self.check(self.job(prior),{'+919999999999':prior})
    def test_normalized_number_is_blocked_across_sources(self):
        with self.assertRaises(ValueError):self.check(self.job(),{'9999999999':[self.call('ended','00:20')]})
    def test_persistent_phone_key_ignores_row_identity(self):
        self.assertTrue(hasattr(outcomes,'lead_phone_key'))
        self.assertEqual(outcomes.lead_phone_key('+919999999999'),outcomes.lead_phone_key('9999999999'))
    def test_unknown_or_technical_failure_is_not_proof_of_nonconnection(self):
        for reason in ('','ASR Error','AI / Technical Error','Voicemail'):
            c=dict(self.call(),**{'End Reason':reason})
            with self.assertRaises(ValueError):self.check(self.job([c]),{'+919999999999':[c]})
    def test_unresolved_number_is_skipped_without_blocking_other_fresh_leads(self):
        a=self.job()['recipients'][0];a['sourceDate']='2026-11-28'
        b=dict(a,phone='+918888888888',source_ref=dict(a['source_ref'],row_id='other'))
        chosen=backlog.eligible([a,b],dt.date(2026,11,29),{},phone_history={},blocked_phones={a['phone']})
        self.assertEqual([r['phone'] for r in chosen],[b['phone']])

if __name__=='__main__':unittest.main()
