"""Mantri advertising calculations, distinct from CRM and DSU rules."""
import unittest
from datetime import date
from backend.services.mantri_performance import build_section, reporting_ranges
from unittest.mock import patch
from test_mantri_webcity_mis import CountsTests


class PerformanceTests(unittest.TestCase):
    def test_meta_leads_and_spend_reconcile(self):
        rows = [
            {'date_start': '2026-12-04', 'spend': '1163.25', 'actions': [
                {'action_type': 'lead', 'value': '2'},
                {'action_type': 'onsite_conversion.lead_grouped', 'value': '2'}]},
            {'date_start': '2026-12-05', 'spend': '100.25', 'actions': []},
        ]
        report = build_section(rows, date(2026,12,4), date(2026,12,5))
        row = report['rows'][0]
        self.assertEqual(row['project'], 'Webcity')
        self.assertEqual(row['leads'], 2)
        self.assertEqual(row['meta_spend'], 1263.5)
        self.assertIsNone(row['google_spend'])
        self.assertEqual(row['total_spend'], 1263.5)
        self.assertEqual(row['cpl'], 631.75)
        self.assertEqual(report['total'], {**row, 'project': 'TOTAL'})

    def test_empty_success_differs_from_failure(self):
        empty = build_section([], date(2026,12,4), date(2026,12,4))['total']
        self.assertEqual(empty['leads'], 0)
        self.assertEqual(empty['meta_spend'], 0)
        self.assertIsNone(empty['cpl'])
        failed = build_section(None, date(2026,12,4), date(2026,12,4))['total']
        self.assertIsNone(failed['leads'])
        self.assertIsNone(failed['total_spend'])

    def test_date_filter_and_no_gst_or_alias_double_count(self):
        rows = [
            {'date_start':'2026-12-03','spend':'999','actions':[{'action_type':'lead','value':'50'}]},
            {'date_start':'2026-12-04','spend':'100','actions':[{'action_type':'lead','value':'4'}]},
        ]
        result = build_section(rows, date(2026,12,4), date(2026,12,4))['total']
        self.assertEqual(result['total_spend'],100)
        self.assertEqual(result['cpl'],25)

    def test_ranges_start_inception_and_reject_future_or_reversed(self):
        today=date(2026,12,5)
        daily,cumulative=reporting_ranges(today=today)
        self.assertEqual(daily,(date(2026,12,4),date(2026,12,4)))
        self.assertEqual(cumulative,daily)
        for args in ({'daily_start':date(2026,12,3),'daily_end':today},
                     {'daily_start':today,'daily_end':date(2026,12,4)},
                     {'daily_end':date(2026,12,6)},
                     {'cumulative_start':today}):
            with self.assertRaises(ValueError): reporting_ranges(today=today,**args)


class PerformanceRouteTests(unittest.TestCase):
    setUp = CountsTests.setUp

    def test_explicit_refresh_syncs_full_meta_range_once(self):
        from backend.services.mantri_performance import INCEPTION

        root = '/api/mantri-webcity/1/performance'
        insights = [{'date_start': '2026-12-04', 'spend': '100',
                     'actions': [{'action_type': 'lead', 'value': '2'}]}]
        with patch('backend.services.mantri_performance.fetch_meta_insights',
                   return_value=(insights, {'id': 'act_webcity'})) as fetch, patch(
                   'backend.services.mantri_sheets.sync_meta_sheet') as sync:
            self.assertEqual(self.client.get(root).status_code, 200)
            sync.assert_not_called()
            response = self.client.post(root + '/refresh')
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.json()['sheet_sync']['ok'])
            self.assertEqual(fetch.call_args.args[1], INCEPTION)
            sync.assert_called_once()
            self.assertEqual(sync.call_args.args[:2], (insights, fetch.call_args.args[2]))

    def test_mis_references_the_same_day_wise_totals(self):
        from backend.services.mantri_sheets import build_updates

        updates = build_updates([{'date_start': '2026-12-04', 'spend': '100.25'}], date(2026, 12, 8), 8)
        daily = updates[0]['updateCells']['rows']
        mis = updates[-1]['updateCells']['rows']
        self.assertEqual(daily[0]['values'][3]['userEnteredValue']['numberValue'], 100.25)
        self.assertEqual(daily[-1]['values'][3]['userEnteredValue']['formulaValue'], '=SUM(E4:E8)')
        self.assertEqual(mis[0]['values'][4]['userEnteredValue']['formulaValue'], "='Day Wise'!E9")

    def test_scope_failure_and_date_validation(self):
        root='/api/mantri-webcity/1/performance'
        with patch('backend.services.mantri_performance.fetch_meta_insights', return_value=(
            [{'date_start':'2026-12-04','spend':'200','actions':[{'action_type':'lead','value':'4'}]}],
            {'id':'act_webcity','name':'Mantri Webcity'})) as fetch:
            response=self.client.get(root+'?daily_start=2026-12-04&daily_end=2026-12-04&cumulative_start=2026-12-04&cumulative_end=2026-12-04')
            self.assertEqual(response.status_code,200)
            payload=response.json()
            self.assertEqual(payload['daily']['total']['cpl'],50)
            self.assertEqual(payload['status'],'live')
            self.assertEqual(fetch.call_args.args[0].name,'Mantri Webcity')
            self.assertEqual(self.client.get('/api/mantri-webcity/2/performance').status_code,404)
            self.assertEqual(self.client.get(root+'?daily_start=2026-12-03&daily_end=2026-12-04').status_code,400)
            self.user.role='user'
            self.assertEqual(self.client.get(root).status_code,403)
        self.user.role='admin'
        with patch('backend.services.mantri_performance.fetch_meta_insights', side_effect=RuntimeError('secret-provider-token')):
            response=self.client.get(root)
            self.assertEqual(response.status_code,200)
            self.assertNotIn('secret-provider-token',response.text)
            self.assertEqual(response.json()['status'],'unavailable')
            self.assertIsNone(response.json()['daily']['total']['leads'])


if __name__ == '__main__': unittest.main()
