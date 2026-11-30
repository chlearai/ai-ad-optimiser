import unittest
from unittest.mock import patch

import client_reports as cr
import outcomes
import report_snapshot


class PaymentDeclinedReasonTests(unittest.TestCase):
    def fixture(self):
        rider = {'phone': '+919876543210', 'name': 'Test Rider',
                 'value2': 'TEST1234', 'value3': '100', 'source_ref': {'source': 'payment_reminder'}}
        jobs = {'pay': {'campaignName': 'pay', 'type': 'payment', 'recipients': [rider]}}
        call = {'Session ID': 'test-decline', 'Campaign Name': 'pay',
                'To Number': rider['phone'], 'Time': '2026-11-30 11:00:00',
                'Status': 'ended', 'Duration': '0:30',
                'payment_declined_reason': 'Salary has not been credited.',
                'Transcript': 'USER: I cannot pay because my salary has not been credited.'}
        return rider, jobs, call

    def test_reason_reaches_history_and_payment_detail_without_other_column_shifts(self):
        rider, jobs, call = self.fixture()
        data = cr.model([call], jobs, {('pay', cr.phone(rider['phone'])): rider}, 'payment')
        self.assertEqual(data['history'][0][22:], [call['payment_declined_reason']])
        self.assertEqual(data['details'][0][20:], [call['payment_declined_reason']])
        self.assertEqual(data['history'][0][16], call['Session ID'])
        self.assertIn('USER:', data['details'][0][19])

    def test_reason_survives_later_export_omitting_the_extraction(self):
        rider, jobs, call = self.fixture()
        prior = [0, 'pay', '', rider['name'], cr.phone(rider['phone']), '', call['Time'],
                 30, 'ended', 1, '', '', '', '', '', '', call['Session ID'],
                 1, 1, 1, 1, call['Transcript'], call['payment_declined_reason']]
        later = dict(call)
        later.pop('payment_declined_reason')
        calls, _ = cr.merge_history([['headers'], prior], [later], jobs, 'payment', '2026-11-30')
        self.assertEqual(calls[0].get('payment_declined_reason'), call['payment_declined_reason'])

    def test_export_and_snapshot_allowlists_retain_reason(self):
        _, _, call = self.fixture()
        merged = outcomes.merge_calls([], [call])
        self.assertEqual(merged[0].get('payment_declined_reason'), call['payment_declined_reason'])
        self.assertIn('payment_declined_reason', report_snapshot.FIELDS)

    def test_sync_writes_reason_to_x_and_preserves_client_owned_columns(self):
        rider, jobs, call = self.fixture()
        header = [''] * 24
        for i, label in {2: 'Mobile', 15: 'Callback Date', 16: 'Callback Time',
                         18: 'Client Follow-up Status', 19: 'Client Notes',
                         20: 'Payment Verified', 22: 'Transcript',
                         23: 'Payment declined reason'}.items():
            header[i] = label
        existing = [''] * 24
        existing[2:4] = [cr.phone(rider['phone']), rider['value2']]
        existing[18:21] = ['Human review', 'Keep these notes', 'Not verified']
        history_header = [''] * 22
        history_header[16] = 'Call ID'
        grids = {'Sheet1': [header, existing], 'Call History': [history_header],
                 'MIS': [['']], 'Daily Performance': [['']]}

        class Writer:
            def __init__(self):
                self.updates = []
                self.written = {}

            def metadata(self, sid):
                return {'sheets': [{'properties': {'title': title, 'sheetId': i,
                    'gridProperties': {'rowCount': 1000, 'columnCount': 26}}}
                    for i, title in enumerate(grids)]}

            def values(self, sid, ranges):
                result = []
                for target in ranges:
                    if target.endswith('B5:B8'):
                        result.append([[1], [1], [1], [1]])
                    elif target in self.written:
                        result.append(self.written[target])
                    else:
                        title = target.split('!')[0].strip("'")
                        result.append(grids[title])
                return result

            def write(self, sid, updates):
                self.updates.extend(updates)
                self.written.update({u['range']: u['values'] for u in updates})

            def request(self, *args, **kwargs):
                return {}

        writer = Writer()
        with patch('payment_followup.enrich', side_effect=lambda calls, lookup: calls):
            cr.sync_book(writer, 'test-only', 'payment', [call], jobs, '2026-11-30')
        update = next(u for u in writer.updates if u['range'].endswith('V2:X2'))
        self.assertEqual(update['values'][0][2], call['payment_declined_reason'])
        self.assertEqual(existing[18:21], ['Human review', 'Keep these notes', 'Not verified'])
        self.assertFalse(any(u['range'].endswith('S2:U2') for u in writer.updates))
        self.assertTrue(any(u['range'].endswith('A2:W2') for u in writer.updates))


if __name__ == '__main__':
    unittest.main()
