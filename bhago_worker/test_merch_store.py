import datetime as dt
import unittest

import openpyxl

from backlog import eligible, remaining_lead_attempts
from insightdesk_bridge import recipients_from_workbook


class MerchStoreTests(unittest.TestCase):
    def test_catchup_bypasses_dates_only_for_merch(self):
        book = openpyxl.Workbook()
        book.remove(book.active)
        for title in ('SSU Leads', 'Merch Store Leads', 'Active Riders'):
            sheet = book.create_sheet(title)
            sheet.append(['Date', 'Name', 'Phone', 'City'])
            sheet.append(['2026-12-09', f'{title} old', '9876543210', 'Delhi'])
            sheet.append(['2026-12-10', f'{title} fresh', '9876543211', 'Delhi'])
            sheet.append([None, f'{title} undated', '9876543212', 'Delhi'])
        run = dict(source='swiggy', calling_type='lead', start_date='2026-12-10',
                   end_date='2026-12-10', _skip_invalid=True)
        normal, _ = recipients_from_workbook(book, run)
        full, _ = recipients_from_workbook(book, dict(run, _merch_catchup_day='2026-12-11'))
        self.assertEqual([r['name'] for r in normal], ['SSU Leads fresh', 'Merch Store Leads fresh'])
        self.assertEqual([r['name'] for r in full], ['SSU Leads fresh', 'Merch Store Leads old',
                         'Merch Store Leads fresh', 'Merch Store Leads undated'])

    def test_merch_catchup_is_limited_to_the_approved_day_and_tab(self):
        row = dict(name='Customer', phone='+919876543210', value1='Delhi', sourceDate='2026-12-09',
                   source_ref=dict(row_id='row', title='Merch Store Leads', source='swiggy', row=2))
        connected = {'Session ID': 'call-1', 'Time': '2026-12-10T11:00:00+05:30',
                     'Status': 'completed', 'Duration': '60'}
        failed = {'Session ID': 'call-2', 'Time': '2026-12-10T12:15:00+05:30', 'Status': 'failed', 'Duration': '0'}
        history = {row['phone']: [connected, failed]}
        today = dt.date(2026, 12, 11)
        catchup = eligible([row], today, {}, phone_history=history, merch_catchup=True)
        self.assertEqual(len(catchup), 1)
        self.assertEqual(len(catchup[0]['prior_calls']), 2)
        self.assertEqual(remaining_lead_attempts(catchup[0]), 1)
        self.assertEqual(eligible([row], today + dt.timedelta(days=1), {}, phone_history=history), [])
        self.assertEqual(eligible([row], today, {}, phone_history=history,
                                  blocked_phones={row['phone']}, merch_catchup=True), [])


if __name__ == '__main__':
    unittest.main()
