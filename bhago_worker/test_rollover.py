import datetime as dt
import json
import csv
import io
import tempfile
from pathlib import Path
from contextlib import nullcontext
import unittest
from unittest.mock import patch
import backlog
import outcomes
import rollover
import insightdesk_bridge as bridge
import test_outcomes


class RolloverTests(unittest.TestCase):
    def setUp(self):
        patcher=patch('outcomes.remember_lead_phone_history')
        patcher.start();self.addCleanup(patcher.stop)
    def test_interim_resume_policy_never_stops_or_requeues_unfinished_campaigns(self):
        import os
        actives={f'bhago:18:inflight:{kind}':{'state':'submitted','day':'2026-11-14','run_id':kind,'campaign':kind} for kind in ('lead','payment')}
        def get(key):return json.dumps({'enabled':True,'resume_previous_campaign':True} if key=='bhago:18:schedule' else {'state':'created'})
        for moment in [dt.datetime(2026,11,14,18,0,tzinfo=bridge.IST),dt.datetime(2026,11,15,9,59,tzinfo=bridge.IST),dt.datetime(2026,11,15,10,0,tzinfo=bridge.IST)]:
            with self.subTest(moment=moment),patch.dict(os.environ,{'BHAGO_RUNTIME':'cloud','BHAGO_SCHEDULE_ENABLED':'true','BHAGO_CALLING_ENABLED':'true'}),patch.object(bridge,'get_value',side_effect=get),patch.object(backlog,'load_states',return_value=actives),patch.object(backlog,'control') as control,patch.object(backlog,'plan') as plan:
                backlog.tick(moment)
                plan.assert_not_called()
                self.assertTrue(control.called)
                self.assertEqual(control.call_args.args[2],'inspect')

    def test_next_day_order_is_yesterday_then_unfinished_then_older_untouched(self):
        old=self.recipient();old['sourceDate']='2026-10-01'
        carry=dict(old,sourceDate='2026-11-10',source_ref=dict(old['source_ref'],row_id='b'*32))
        fresh=dict(old,sourceDate='2026-11-14',source_ref=dict(old['source_ref'],row_id='c'*32))
        states={'b'*32:{'state':'pending','closed_campaign':True,'signature':outcomes.signature(carry),'calls':[]}}
        result=backlog.eligible([old,carry,fresh],dt.date(2026,11,15),states)
        self.assertEqual([r['source_ref']['row_id'] for r in result],['c'*32,'b'*32,'a'*32])

    def test_live_pending_inspection_does_not_close_or_duplicate_campaign(self):
        campaign={'run_id':'old','campaign':'Lead_Calling_test','day':'2026-11-15','state':'submitted'}
        task={'id':'a'*32,'kind':'lead','campaign':campaign,'action':'inspect','started':0}
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory)/(task['id']+'.control-result.json')).write_text(json.dumps({'state':'pending'}))
            with patch.object(backlog,'_control',task),patch.object(bridge,'JOBS',Path(directory)),patch.object(backlog,'save_state') as save:
                backlog.control(None,None,None)
                self.assertEqual(save.call_count,1)
                self.assertEqual(save.call_args.args[1]['state'],'submitted')
                self.assertIn('last_checked_at',save.call_args.args[1])

    def test_completed_inspection_is_eligible_for_same_day_reconciliation(self):
        campaign={'run_id':'old','campaign':'Lead_Calling_test','day':'2026-11-15','state':'submitted'}
        task={'id':'a'*32,'kind':'lead','campaign':campaign,'action':'inspect','started':0}
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory)/(task['id']+'.control-result.json')).write_text(json.dumps({'state':'complete'}))
            with patch.object(backlog,'_control',task),patch.object(bridge,'JOBS',Path(directory)),patch.object(backlog,'load_state',return_value=[]),patch.object(backlog,'save_state'),patch.object(bridge,'update_run'):
                result=backlog.control(None,None,None)
                self.assertEqual(result['state'],'awaiting_reconciliation')
                self.assertTrue(result['verified_complete'])

    def test_completed_batch_settles_same_day_after_fresh_export(self):
        row=self.recipient();row.pop('_closed_campaign')
        job={'runId':'old','type':'lead','campaignName':'Old_Campaign','recipients':[row]}
        closed={'day':'2026-11-14','stopped_at':'2026-11-14T05:30:00+00:00','run_id':'old','verified_complete':True}
        call=self.call(status='ended',duration='0:30')
        stream=io.StringIO();writer=csv.DictWriter(stream,fieldnames=list(call));writer.writeheader();writer.writerow(call)
        def load(key):return [closed] if key.endswith('stopped:lead') else job if ':manifest:' in key else {}
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory)/'latest-outcomes.csv').write_text(stream.getvalue())
            with patch.object(bridge,'PRIVATE',Path(directory)),patch.object(bridge,'get_value',return_value=json.dumps({'state':'ready','exported_at':'2026-11-14T05:31:00+00:00'})),patch.object(rollover,'load_state',side_effect=load),patch.object(rollover,'save_state') as save,patch.object(rollover,'google_session',return_value=nullcontext(None)),patch.object(rollover,'SheetsWriter'),patch.object(rollover,'write_attempts'):
                self.assertTrue(rollover.settle('lead',dt.datetime(2026,11,14,11,2,tzinfo=bridge.IST)))
                self.assertEqual(save.call_args.args,('bhago:18:stopped:lead',[]))

    def test_submitted_batch_is_inspected_without_creating_another(self):
        import os
        active={'state':'submitted','day':'2026-11-15','run_id':'old','campaign':'Lead_Calling_test'}
        def get(key):return json.dumps({'enabled':True} if key=='bhago:18:schedule' else {'state':'created'})
        with patch.dict(os.environ,{'BHAGO_RUNTIME':'cloud','BHAGO_SCHEDULE_ENABLED':'true','BHAGO_CALLING_ENABLED':'true'}),patch.object(bridge,'get_value',side_effect=get),patch.object(backlog,'load_states',return_value={'bhago:18:inflight:lead':active}),patch.object(backlog,'control') as control,patch.object(backlog,'plan',return_value=([],[])),patch.object(rollover,'settle',return_value=True):
            backlog.tick(dt.datetime(2026,11,15,11,0,tzinfo=bridge.IST))
            control.assert_called_once_with('lead',active,'inspect')

    def test_terminal_excess_attempt_row_does_not_block_new_campaigns(self):
        row=self.recipient();row.pop('_closed_campaign')
        job={'runId':'old','type':'lead','campaignName':'Old_Campaign','recipients':[row]}
        closed={'day':'2026-11-13','stopped_at':'2026-11-13T12:30:00+00:00','run_id':'old'}
        calls=[self.call(str(i)) for i in range(3)]
        stream=io.StringIO();export=csv.DictWriter(stream,fieldnames=list(calls[0]));export.writeheader();export.writerows(calls)
        saved={}
        def load(key):return [closed] if key.endswith('stopped:lead') else job if ':manifest:' in key else None
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory)/'latest-outcomes.csv').write_text(stream.getvalue())
            with patch.object(bridge,'PRIVATE',Path(directory)),patch.object(bridge,'get_value',return_value=json.dumps({'state':'ready','exported_at':'2026-11-14T05:00:00+00:00'})),patch.object(rollover,'load_state',side_effect=load),patch.object(rollover,'save_state',side_effect=lambda k,v:saved.update({k:v})),patch.object(rollover,'google_session',return_value=nullcontext(None)),patch.object(rollover,'SheetsWriter'),patch.object(rollover,'write_attempts') as write:
                self.assertTrue(rollover.settle('lead',dt.datetime(2026,11,14,11,0,tzinfo=bridge.IST)))
                write.assert_not_called()
        ledger=saved[outcomes.state_key(row['source_ref']['row_id'])]
        self.assertEqual(ledger['state'],'held_review')
        self.assertEqual(len(ledger['calls']),3)
        self.assertEqual(backlog.eligible([row],dt.date(2026,11,14),{row['source_ref']['row_id']:ledger}),[])

    def test_thirty_recipient_batch_preserves_order_and_leaves_remaining_records(self):
        rows=[{'phone':str(i)} for i in range(40)]
        self.assertEqual(backlog.select_batch(rows,30),rows[:30])
        self.assertEqual(backlog.select_batch(rows[30:],30),rows[30:])

    def test_larger_batches_still_separate_remaining_attempt_budgets(self):
        rows=[{'phone':str(i)} for i in range(20)]
        carried={'phone':'second-attempt','prior_calls':[{'Session ID':'prior'}]}
        self.assertEqual(backlog.select_batch(rows+[carried],30),rows)

    def call(self,session='one',campaign='Old_Campaign',status='no_answer',duration='0:00'):
        return {'Session ID':session,'Campaign Name':campaign,'Direction':'outbound','From Number':'+918069458173',
                'To Number':'+918050977977','Time':'2026-11-13 17:59:00','Status':status,'Duration':duration}

    def recipient(self):
        return dict(test_outcomes.OutcomeTests().recipient(),_closed_campaign='Old_Campaign')

    def test_zero_attempts_remain_pending_not_completed(self):
        calls,state=rollover.pending_after_stop(self.recipient(),'lead',[])
        self.assertEqual((calls,state),([], 'pending'))

    def test_one_unconnected_attempt_keeps_only_one_attempt_remaining(self):
        calls,state=rollover.pending_after_stop(self.recipient(),'lead',[self.call()])
        self.assertEqual(state,'pending')
        row=self.recipient();row.pop('_closed_campaign')
        ledger={'state':'pending','closed_campaign':True,'signature':outcomes.signature(row),'calls':calls}
        selected=backlog.eligible([row],dt.date(2026,11,14),{row['source_ref']['row_id']:ledger})
        self.assertEqual(len(selected[0]['prior_calls']),1)
        self.assertEqual(2-len(selected[0]['prior_calls']),1)

    def test_two_attempts_or_one_connected_call_complete_the_record(self):
        _,state=rollover.pending_after_stop(self.recipient(),'lead',[self.call(),self.call('two')])
        self.assertEqual(state,'complete')
        _,state=rollover.pending_after_stop(self.recipient(),'lead',[self.call(status='ended',duration='0:30')])
        self.assertEqual(state,'complete')

    def test_unresolved_or_third_attempt_is_held_for_review(self):
        with self.assertRaisesRegex(ValueError,'unresolved'):
            rollover.pending_after_stop(self.recipient(),'lead',[self.call(status='in_progress')])
        with self.assertRaisesRegex(ValueError,'excessive'):
            rollover.pending_after_stop(self.recipient(),'lead',[self.call(str(i)) for i in range(3)])

    def test_new_campaign_second_attempt_preserves_original_first_attempt(self):
        writer=test_outcomes.MemorySheet();row=test_outcomes.OutcomeTests().recipient()
        one=self.call(campaign='Old_Campaign')
        two=dict(self.call('two','New_Campaign','ended','0:30'),Time='2026-11-14 10:05:00')
        with patch.object(outcomes,'schema',return_value=('Data',writer.mapping)):
            outcomes.write_attempts(writer,row,'lead',[one])
            outcomes.write_attempts(writer,row,'lead',outcomes.merge_calls([one],[two]))
        self.assertEqual(writer.grid[1][writer.mapping['Attempt 1 - Call ID']],'one')
        self.assertEqual(writer.grid[1][writer.mapping['Attempt 1 - Campaign Name']],'Old_Campaign')
        self.assertEqual(writer.grid[1][writer.mapping['Attempt 2 - Call ID']],'two')
        self.assertEqual(writer.grid[1][writer.mapping['Attempt 2 - Campaign Name']],'New_Campaign')

    def test_carry_forward_retains_only_approved_outcome_fields(self):
        call=dict(self.call(),pan_number='sensitive-unrelated-data')
        calls=outcomes.merge_calls([], [call,call])
        self.assertEqual(len(calls),1)
        self.assertNotIn('pan_number',calls[0])

    def test_yesterday_precedes_older_pending_and_complete_is_excluded(self):
        old=self.recipient();fresh=dict(old,sourceDate='2026-11-13',source_ref=dict(old['source_ref'],row_id='b'*32))
        done=dict(old,source_ref=dict(old['source_ref'],row_id='c'*32))
        states={old['source_ref']['row_id']:{'state':'pending','closed_campaign':True,'signature':outcomes.signature(old),'calls':[self.call()]},
                done['source_ref']['row_id']:{'state':'complete','signature':outcomes.signature(done)}}
        rows=backlog.eligible([old,done,fresh],dt.date(2026,11,14),states)
        self.assertEqual([r['source_ref']['row_id'] for r in rows],['b'*32,'a'*32])

    def test_next_day_needs_fresh_export_before_requeue(self):
        stopped=[{'day':'2026-11-13','stopped_at':'2026-11-13T12:30:00+00:00','run_id':'a'*32}]
        old_export={'state':'ready','exported_at':'2026-11-13T12:31:30+00:00'}
        with patch.object(rollover,'load_state',return_value=stopped), patch.object(bridge,'get_value',return_value=json.dumps(old_export)), patch.object(rollover,'save_state'), patch.object(rollover,'google_session') as google:
            self.assertFalse(rollover.settle('lead',dt.datetime(2026,11,14,9,0,tzinfo=bridge.IST)))
            google.assert_not_called()

    def test_planned_pending_attempts_survive_the_fresh_source_reread(self):
        row=self.recipient();row['prior_calls']=[self.call()]
        live={k:v for k,v in row.items() if k!='prior_calls'}
        result=backlog.select_planned({'_planned_recipients':[row]},[live])
        self.assertEqual(result[0]['prior_calls'],row['prior_calls'])

    def test_nonconnected_second_attempt_is_complete_and_not_queued_again(self):
        one=self.call();two=dict(self.call('two','New_Campaign'),Time='2026-11-14 10:05:00')
        self.assertTrue(outcomes.calls_complete(outcomes.merge_calls([one],[two]),'lead'))
        row=self.recipient();ledger={'state':'complete','signature':outcomes.signature(row),'calls':[one,two]}
        self.assertEqual(backlog.eligible([row],dt.date(2026,11,14),{row['source_ref']['row_id']:ledger}),[])

    def test_encrypted_plan_is_loaded_without_exposing_recipients_in_queue(self):
        row=self.recipient()
        with patch.object(backlog,'load_state',return_value=[row]) as load:
            result=backlog.select_planned({'_plan_key':'bhago:18:plan:approved'},[dict(row)])
        load.assert_called_once_with('bhago:18:plan:approved')
        self.assertEqual(result[0]['phone'],row['phone'])

    def test_new_campaign_reconciliation_keeps_both_campaign_references(self):
        row=self.recipient();one=self.call();row['prior_calls']=[one]
        two=dict(self.call('two','New_Campaign','ended','0:30'),Time='2026-11-14 10:05:00')
        job={'runId':'new','type':'lead','campaignName':'New_Campaign','recipients':[row]}
        writer=test_outcomes.MemorySheet();key=outcomes.state_key(row['source_ref']['row_id'])
        stream=io.StringIO();export=csv.DictWriter(stream,fieldnames=list(two));export.writeheader();export.writerow(two)
        states={key:{'run_id':'new','state':'submitted'}};saved={}
        with patch.object(outcomes,'google_session',return_value=nullcontext(None)),patch.object(outcomes,'SheetsWriter',return_value=writer),patch.object(outcomes,'schema',return_value=('Data',writer.mapping)),patch.object(outcomes,'pending_manifests',return_value=[('manifest',job)]),patch.object(outcomes,'load_states',return_value=states),patch.object(outcomes,'save_state',side_effect=lambda k,v:saved.update({k:v})):
            report=outcomes.reconcile_export(stream.getvalue())
        self.assertEqual(report['held_rows'],0)
        self.assertEqual(saved[key]['attempts'],['one','two'])
        self.assertEqual(saved[key]['state'],'complete')
        self.assertEqual(writer.grid[1][writer.mapping['Attempt 1 - Campaign Name']],'Old_Campaign')
        self.assertEqual(writer.grid[1][writer.mapping['Attempt 2 - Campaign Name']],'New_Campaign')

    def test_stopped_pending_row_stays_pending_when_old_export_is_reconciled(self):
        row=self.recipient();one=self.call()
        job={'runId':'old','type':'lead','campaignName':'Old_Campaign','recipients':[row]}
        writer=test_outcomes.MemorySheet();key=outcomes.state_key(row['source_ref']['row_id'])
        stream=io.StringIO();export=csv.DictWriter(stream,fieldnames=list(one));export.writeheader();export.writerow(one)
        states={key:{'run_id':'old','state':'pending','closed_campaign':True}};saved={}
        with patch.object(outcomes,'google_session',return_value=nullcontext(None)),patch.object(outcomes,'SheetsWriter',return_value=writer),patch.object(outcomes,'schema',return_value=('Data',writer.mapping)),patch.object(outcomes,'pending_manifests',return_value=[('manifest',job)]),patch.object(outcomes,'load_states',return_value=states),patch.object(outcomes,'save_state',side_effect=lambda k,v:saved.update({k:v})):
            outcomes.reconcile_export(stream.getvalue())
        self.assertEqual(saved[key]['state'],'pending')
        self.assertEqual(len(saved[key]['calls']),1)

    def test_six_pm_stop_takes_priority_over_an_uncertain_submission(self):
        import os
        active={'state':'uncertain','day':'2026-11-13','run_id':'a'*32,'campaign':'Lead_Calling_test'}
        def get(key):return json.dumps({'enabled':True} if key=='bhago:18:schedule' else {'requested_by':'daily_backlog','state':'uncertain'})
        with patch.dict(os.environ,{'BHAGO_RUNTIME':'cloud','BHAGO_SCHEDULE_ENABLED':'true','BHAGO_CALLING_ENABLED':'true'}),patch.object(bridge,'get_value',side_effect=get),patch.object(backlog,'load_states',return_value={'bhago:18:inflight:lead':active}),patch.object(backlog,'control') as stop,patch.object(backlog,'plan') as plan:
            backlog.tick(dt.datetime(2026,11,13,18,0,tzinfo=bridge.IST))
            stop.assert_called_once_with('lead',active,'stop')
            plan.assert_not_called()

    def test_confirmed_stop_resolves_uncertain_submission_without_resuming_it(self):
        task={'id':'a'*32,'kind':'lead','campaign':{'run_id':'b'*32,'campaign':'Lead_Calling_test','day':'2026-11-13','state':'uncertain'},'started':0}
        with tempfile.TemporaryDirectory() as directory:
            result=Path(directory)/(task['id']+'.control-result.json');result.write_text(json.dumps({'state':'stopped'}))
            with patch.object(backlog,'_control',task),patch.object(bridge,'JOBS',Path(directory)),patch.object(backlog,'load_state',return_value=[]),patch.object(backlog,'save_state') as save,patch.object(bridge,'update_run') as update:
                closed=backlog.control(None,None,None)
                self.assertEqual(closed['state'],'stopped')
                self.assertEqual(save.call_args_list[-1].args[0],'bhago:18:stopped:lead')
                self.assertEqual(update.call_args.args[0],'b'*32)
                self.assertEqual(update.call_args.kwargs['campaign_status'],'Stopped')


if __name__=='__main__':unittest.main()
