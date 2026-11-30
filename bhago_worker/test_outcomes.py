import csv
import datetime as dt
import io
import os
import unittest
from unittest.mock import patch
import outcomes
import backlog
from test_bridge import book
import insightdesk_bridge as bridge
from openpyxl.utils.cell import range_boundaries


class MemorySheet:
    def __init__(self,kind='lead'):
        self.headers=['Phone','Name','Date']+outcomes.columns(kind)
        self.mapping={h:i for i,h in enumerate(self.headers)}
        self.grid=[self.headers, ['8050977977','Test User','2026-11-11']+['']*len(outcomes.columns(kind))]
        self.grid[1][self.mapping['Bhago Row ID']]='a'*32
        self.writes=[]
    def metadata(self,_):
        return {'sheets':[{'properties':{'sheetId':0,'title':'Data','gridProperties':{'rowCount':len(self.grid),'columnCount':len(self.headers)}}}]}
    def values(self,_,ranges,*,serial_dates=False):
        result=[]
        for range_ in ranges:
            c1,r1,c2,r2=range_boundaries(range_.split('!')[-1]);rows=[]
            for n in range(r1,r2+1):
                row=(self.grid[n-1] if n<=len(self.grid) else [])[c1-1:c2]
                while row and row[-1]=='':row=row[:-1]
                rows.append(row)
            while rows and not rows[-1]:rows.pop()
            result.append(rows)
        return result
    def write(self,_,updates):
        for update in updates:
            c,r,_,_=range_boundaries(update['range'].split('!')[-1])
            self.grid[r-1][c-1]=update['values'][0][0]
            self.writes.append(update)


class OutcomeTests(unittest.TestCase):
    def duplicate_fixture(self):
        writer=MemorySheet();writer.grid.extend([list(writer.grid[1]),list(writer.grid[1])])
        writer.grid[3][writer.mapping['Bhago Row ID']]='b'*32
        rows=[dict(self.recipient(),source_ref=dict(self.recipient()['source_ref'],row=n,row_id=('b' if n==4 else 'a')*32)) for n in (2,3,4)]
        return writer,rows

    def test_daily_binding_skips_duplicate_ids_and_keeps_valid_rows(self):
        writer,rows=self.duplicate_fixture()
        with patch.object(outcomes,'schema',return_value=('Data',writer.mapping)):
            result=outcomes.bind_rows(rows,'lead',writer,skip_duplicate_ids=True)
        self.assertEqual(result,[rows[2]])
        self.assertEqual(writer.writes,[])
        self.assertEqual(writer.grid[1][writer.mapping['Bhago Row ID']],writer.grid[2][writer.mapping['Bhago Row ID']])

    def test_unselected_duplicate_ids_do_not_block_a_valid_campaign(self):
        writer,rows=self.duplicate_fixture()
        with patch.object(outcomes,'schema',return_value=('Data',writer.mapping)):
            self.assertEqual(outcomes.bind_rows([rows[2]],'lead',writer),[rows[2]])

    def test_selected_duplicate_still_blocks_preview_if_sheet_changes(self):
        writer,rows=self.duplicate_fixture()
        with patch.object(outcomes,'schema',return_value=('Data',writer.mapping)):
            with self.assertRaisesRegex(ValueError,'Selected row has a duplicate'):
                outcomes.bind_rows([rows[0]],'lead',writer)

    def recipient(self):
        return {'phone':'+918050977977','name':'Test User','sourceDate':'2026-11-11',
                'source_ref':{'spreadsheet_id':'test','sheet_id':0,'title':'Data','row':2,'source':'test_lead','row_id':'a'*32}}

    def calls(self):
        return [{'Session ID':'call-two','Campaign Name':'Test_Campaign','Time':'2026-11-12 12:05:00','Status':'ended','Duration':'0:30'},
                {'Session ID':'call-one','Campaign Name':'Test_Campaign','Time':'2026-11-12 12:00:00','Status':'no_answer','Duration':'0:00'}]

    def test_two_attempts_sort_chronologically_and_repeated_sync_is_idempotent(self):
        writer=MemorySheet()
        with patch.object(outcomes,'schema',return_value=('Data',writer.mapping)):
            ids=outcomes.write_attempts(writer,self.recipient(),'lead',self.calls())
            self.assertEqual(ids,['call-one','call-two'])
            self.assertEqual(writer.grid[1][writer.mapping['Attempt 1 - Call ID']],'call-one')
            self.assertEqual(writer.grid[1][writer.mapping['Attempt 2 - Call ID']],'call-two')
            count=len(writer.writes)
            outcomes.write_attempts(writer,self.recipient(),'lead',self.calls())
            self.assertEqual(len(writer.writes),count)

    def test_row_movement_uses_uuid_and_duplicate_uuid_blocks_writing(self):
        writer=MemorySheet();record=writer.grid.pop();writer.grid.append(['Someone','Else','']+['']*(len(writer.headers)-3));writer.grid.append(record)
        with patch.object(outcomes,'schema',return_value=('Data',writer.mapping)):
            outcomes.write_attempts(writer,self.recipient(),'lead',self.calls())
            self.assertTrue(all('3' in x['range'].split('!')[-1] for x in writer.writes))
            writer.grid.append(list(record));writer.writes.clear()
            with self.assertRaisesRegex(ValueError,'removed or duplicated'):
                outcomes.write_attempts(writer,self.recipient(),'lead',self.calls())
            self.assertEqual(writer.writes,[])

    def test_third_attempt_is_held_instead_of_overwriting_two_attempts(self):
        writer=MemorySheet();calls=self.calls()+[dict(self.calls()[0],**{'Session ID':'call-three'})]
        with patch.object(outcomes,'schema',return_value=('Data',writer.mapping)):
            with self.assertRaisesRegex(ValueError,'More than two'):
                outcomes.write_attempts(writer,self.recipient(),'lead',calls)
        self.assertEqual(writer.writes,[])

    def test_payment_end_column_j_is_the_processing_date(self):
        headers=['Sr.No.','Booking ID','Rider','Phone','Vehicle Reg No','Hub / Location','Plan Type','Mobility Type','Start','END','Outstanding Amount']
        b=book('Payment Reminders',[headers,[1,'BK-TEST','Test User',8050977977,'KA53EV0977','Delhi','','','2026-10-01',dt.datetime(2026,11,11,10),1250]])
        rows,_=bridge.recipients_from_workbook(b,{'source':'payment_reminder','calling_type':'payment'})
        self.assertEqual(rows[0]['sourceDate'],'2026-11-11')
        self.assertEqual(rows[0]['value2'],'KA53EV0977')
        self.assertEqual(rows[0]['value3'],'1250')

    def test_yesterday_first_then_oldest_and_no_already_submitted_redial(self):
        def row(n,day):
            return {'phone':'+918050977977','name':'Test','sourceDate':day,'source_ref':{'row_id':n,'row':2,'source':'swiggy'}}
        old=row('old','2026-10-01'); yesterday=row('new','2026-11-11'); future=row('future','2026-11-12'); done=row('done','2026-09-01')
        states={'done':{'signature':outcomes.signature(done),'state':'submitted'}}
        ordered=backlog.eligible([old,future,done,yesterday],dt.date(2026,11,12),states)
        self.assertEqual([r['source_ref']['row_id'] for r in ordered],['new','old'])

    def test_only_observed_malformed_header_is_repaired(self):
        data='Session ID,Campaign Name,Direction,From Number,To Number,city, Area, Town,Status\ncall-1,campaign,outbound,+918069458173,+918050977977,Delhi,ended\n'
        rows=outcomes.parse_export(data)
        self.assertEqual(rows[0]['city, Area, Town'],'Delhi')
        self.assertEqual(rows[0]['Status'],'ended')
        with self.assertRaisesRegex(ValueError,'columns changed'):
            outcomes.parse_export('Session ID,Campaign Name,Direction\ncall-1,campaign\n')

    def test_inbound_and_other_numbers_are_excluded(self):
        header='Session ID,Campaign Name,Direction,From Number,To Number\n'
        self.assertEqual(outcomes.parse_export(header+'x,c,inbound,+918069458173,+918050977977\n'),[])
        self.assertEqual(outcomes.parse_export(header+'x,c,outbound,+918069458174,+918050977977\n'),[])

    def test_outstanding_is_not_a_payment_promise(self):
        r={'Session ID':'call-1','Duration':'1:35','Status':'ended','outstanding_amount':'1250','payment_commitment_status':'Already paid'}
        values=outcomes.result_values(r,'payment')
        self.assertEqual(values['Duration (seconds)'],95)
        self.assertEqual(values['Outcome'],'Already paid')
        self.assertEqual(values['Promised Amount'],'')

    def test_row_match_requires_phone_name_and_end_date(self):
        r={'phone':'+918050977977','name':'Test User','sourceDate':'2026-11-11'}
        self.assertTrue(outcomes.identity_matches(['8050977977','Test User','11 Nov 2026, 7:05 AM'],r,(0,1,None,2)))
        from openpyxl.utils.datetime import to_excel
        self.assertTrue(outcomes.identity_matches(['8050977977','Test User',to_excel(dt.datetime(2026,11,11,7,5))],r,(0,1,None,2)))
        self.assertFalse(outcomes.identity_matches(['8050977977','Someone Else','11 Nov 2026'],r,(0,1,None,2)))
        self.assertFalse(outcomes.identity_matches(['8050977977','Test User','10 Nov 2026'],r,(0,1,None,2)))

    def test_each_attempt_has_separate_call_id_and_recording_columns(self):
        cols=outcomes.columns('payment')
        self.assertEqual(len(cols),len(set(cols)))
        for n in (1,2):
            self.assertIn(f'Attempt {n} - Call ID',cols)
            self.assertIn(f'Attempt {n} - Recording Link',cols)
            self.assertIn(f'Attempt {n} - Promised Payment Date',cols)

    def test_backlog_never_queues_before_activation_date(self):
        config={'enabled':True,'start_date':'2026-11-13'}
        with patch.dict(os.environ,{'BHAGO_RUNTIME':'cloud','BHAGO_SCHEDULE_ENABLED':'true','BHAGO_CALLING_ENABLED':'true'}), patch.object(bridge,'get_value',return_value=__import__('json').dumps(config)), patch.object(backlog,'plan') as plan:
            backlog.tick(dt.datetime(2026,11,12,10,0,tzinfo=bridge.IST))
            plan.assert_not_called()

    def test_unfinished_campaign_stops_at_six_instead_of_starting_backlog(self):
        config={'enabled':True,'start_date':'2026-11-13'}
        active={'state':'submitted','run_id':'a'*32,'campaign':'Lead_Calling_2026-11-13','day':'2026-11-13'}
        def get(key):return __import__('json').dumps(config) if key=='bhago:18:schedule' else '{}'
        with patch.dict(os.environ,{'BHAGO_RUNTIME':'cloud','BHAGO_SCHEDULE_ENABLED':'true','BHAGO_CALLING_ENABLED':'true'}), patch.object(bridge,'get_value',side_effect=get), patch.object(backlog,'load_states',return_value={'bhago:18:inflight:lead':active}), patch.object(backlog,'control') as control, patch.object(backlog,'plan') as plan:
            backlog.tick(dt.datetime(2026,11,13,18,0,tzinfo=bridge.IST))
            control.assert_called_once_with('lead',active,'stop')
            plan.assert_not_called()

    def test_rollover_requires_stop_before_new_yesterday_campaign(self):
        config={'enabled':True}
        active={'state':'submitted','run_id':'a'*32,'campaign':'Lead_Calling_2026-11-13','day':'2026-11-13'}
        def get(key):return __import__('json').dumps(config) if key=='bhago:18:schedule' else '{}'
        with patch.dict(os.environ,{'BHAGO_RUNTIME':'cloud','BHAGO_SCHEDULE_ENABLED':'true','BHAGO_CALLING_ENABLED':'true'}), patch.object(bridge,'get_value',side_effect=get), patch.object(backlog,'load_states',return_value={'bhago:18:inflight:lead':active}), patch.object(backlog,'control') as control, patch.object(backlog,'plan') as plan:
            backlog.tick(dt.datetime(2026,11,14,9,0,tzinfo=bridge.IST))
            control.assert_called_once_with('lead',active,'stop')
            plan.assert_not_called()

    def test_uncertain_daily_submission_holds_automatic_queue_for_review(self):
        def get(key):return __import__('json').dumps({'enabled':True} if key=='bhago:18:schedule' else {'requested_by':'daily_backlog','state':'uncertain'})
        with patch.dict(os.environ,{'BHAGO_RUNTIME':'cloud','BHAGO_SCHEDULE_ENABLED':'true','BHAGO_CALLING_ENABLED':'true'}), patch.object(bridge,'get_value',side_effect=get), patch.object(backlog,'load_states',return_value={}), patch.object(backlog,'plan') as plan:
            backlog.tick(dt.datetime(2026,11,13,10,0,tzinfo=bridge.IST))
            plan.assert_not_called()


if __name__=='__main__':unittest.main()
