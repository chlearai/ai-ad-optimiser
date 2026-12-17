from io import BytesIO
from unittest import TestCase
from unittest.mock import Mock, patch

from fastapi import HTTPException
from openpyxl import load_workbook

from backend.services import dsu_lead_excel as excel


class SelectedLeads(TestCase):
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
