import unittest
from unittest.mock import Mock

from google_access import SheetsWriter
from outcomes import bind_rows, write_attempts


class SSUReadOnlyTests(unittest.TestCase):
    spreadsheet_id = '1Sl1rK29l38xZMMTheel2NGWP9QqTITm1SlGk3bpYPD4'

    def recipient(self, row):
        return {'phone': '+919999999999', 'name': 'Rider', 'sourceDate': '2026-11-30',
                'source_ref': {'spreadsheet_id': self.spreadsheet_id, 'sheet_id': 0,
                               'title': 'SSU Leads', 'row': row, 'source': 'swiggy'}}

    def test_binding_assigns_stable_tracking_without_sheet_edits(self):
        writer = Mock()
        first = bind_rows([self.recipient(2)], 'lead', writer)[0]
        moved = bind_rows([self.recipient(3)], 'lead', writer)[0]
        self.assertEqual(first['source_ref']['row_id'], moved['source_ref']['row_id'])
        self.assertEqual(writer.mock_calls, [])

    def test_historical_manifest_results_do_not_write_to_source(self):
        recipient = self.recipient(2)
        recipient['source_ref']['row_id'] = 'legacy-sheet-id'
        writer = Mock()
        calls = [{'Session ID': 'test-call', 'Time': '2026-12-01T10:00:00Z'}]
        self.assertEqual(write_attempts(writer, recipient, 'lead', calls), ['test-call'])
        self.assertEqual(writer.mock_calls, [])

    def test_worker_client_blocks_mutations_by_workbook_id(self):
        writer = SheetsWriter.__new__(SheetsWriter)
        writer.allowed = {self.spreadsheet_id}
        writer.session = Mock()
        with self.assertRaisesRegex(ValueError, 'read-only'):
            writer.request('POST', self.spreadsheet_id, ':batchUpdate')
        self.assertEqual(writer.session.mock_calls, [])
