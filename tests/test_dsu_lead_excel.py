from io import BytesIO
from unittest import TestCase
from unittest.mock import Mock, patch

from fastapi import HTTPException
from openpyxl import load_workbook

from backend.services import dsu_lead_excel as excel


class SelectedLeads(TestCase):
    def test_all_client_layouts(self):
        expected = dict(all=18, source=8, timing=11, stage=13, reason=16, connection=15, application=14)
        audit = dict(submitted=11, timely=10, connected=10, notes=11, junk=13, overdue=11, late=10,
                     mismatch=13, unsupported=13, missed=12, waiting=11, delayed=11, interest=12,
                     parent=12, short=12, unmatched=11, ncx=12, missing=12, unknown=11, recovery=12)
        expected.update({'audit-' + key: width for key, width in audit.items()})
        self.assertEqual(set(expected), set(excel.LAYOUTS))
        for layout, width in expected.items():
            with self.subTest(layout=layout):
                record = dict(name='=1+1', mobile='+910000000000', id='private-id', talk=125, program='BCA')
                sheet = load_workbook(BytesIO(excel.workbook([record, record], layout))).active
                self.assertEqual(sheet.max_column, width)
                self.assertEqual(sheet.freeze_panes, 'B2')
                self.assertEqual(sheet.auto_filter.ref, sheet.dimensions)
                self.assertEqual(sheet['A3'].value, 2)
                self.assertEqual(sheet['B2'].data_type, 's')
                self.assertEqual(sheet['C2'].value, record['mobile'])
                self.assertEqual(sheet['D2'].value, 'Not Recorded')
                self.assertEqual(sheet['E2'].value, 'BCA')
                self.assertNotIn('private-id', list(sheet.values)[1])
                if layout == 'reason':
                    self.assertEqual(sheet['L2'].value.total_seconds(), 125)

    def test_unknown_layout(self):
        with self.assertRaises(HTTPException):
            excel.export(None, None, [], 'unknown')

    def test_safe_text_and_count(self):
        data = excel.workbook([dict(name='=1+1', mobile='+910000000000', missed=2,
                                    reason='By Mistake Enquired', remarks='Test\x00')])
        sheet = load_workbook(BytesIO(data)).active
        self.assertEqual(sheet.max_row, 2)
        self.assertEqual(sheet['A2'].data_type, 's')
        self.assertEqual(sheet['B2'].value, '+910000000000')
        self.assertEqual(sheet['R2'].value, 2)
        self.assertEqual(sheet['V2'].value, 'By Mistake Enquired')
        self.assertEqual(sheet['W2'].value, 'Test')

    @patch.object(excel, 'contact')
    def test_disallowed_ids_never_requested(self, contact):
        db = Mock()
        db.query.return_value.filter.return_value.all.return_value = []
        with self.assertRaises(HTTPException) as exc:
            excel.export(db, Mock(), [{'id':'other'}])
        self.assertEqual(exc.exception.status_code, 403)
        contact.assert_not_called()

    @patch.object(excel.requests, 'get')
    def test_contact_identity(self, get):
        get.return_value.json.return_value = [{'ProspectID':'b','FirstName':'Student'}]
        credentials = ('k','s','https://api-in21.leadsquared.com/v2')
        self.assertIsNone(excel.contact(credentials, 'a'))
        self.assertEqual(excel.contact(credentials, 'b')['name'], 'Student')

    def test_assignment(self):
        item = excel.li.evidence({'EventCode':3001,'CurrentOwner':'Owner A (team)'})
        self.assertEqual((item['kind'], item['status']), ('Assignment','Owner A'))
