import io
from datetime import date
from decimal import Decimal
from unittest import TestCase
from unittest.mock import Mock
from openpyxl import Workbook, load_workbook
from backend.services.webcity_spend import sync

DAY = date(2026,12,19)
COST = Decimal('8491.54')

class TestSpend(TestCase):
    def test_daily_rollover(self):
        from backend.services.webcity_rows import day_row
        from backend.services.webcity_spend import prepare
        today = date(2026,12,20)
        self.inputs['B49'] = today
        self.inputs['E29'] = 'Google spend (₹)'
        self.inputs['E48'].number_format = '#,##0.00'
        for cell,value in {'C6':'Google Ads','D7':'Spend','C11':1,'D11':'=Inputs!E48',
                'E11':'=IF(C11,D11/C11,"")','F11':17,'H11':'=G11/F11','I11':'=C11+F11',
                'J11':'=D11+G11','K11':'=J11/I11','L11':'=COUNT(D11,G11)','M11':18,
                'N11':'=M11-F11','B12':date(2026,12,18),'G12':'=Inputs!C47',
                'A13':'untouched','C8':'=SUM(C11:C1000)'}.items():
            self.ppc[cell] = value
        self.upload_fixture()
        raw = day_row(self.file.content,today)
        self.assertEqual(day_row(raw,today),raw)
        raw = prepare(prepare(raw,DAY,COST),DAY,Decimal('3181.60'),True)
        book = load_workbook(io.BytesIO(raw))
        p = book['PPC MIS']
        self.assertEqual(p['B11'].value.date(),today)
        self.assertEqual(p['B12'].value.date(),DAY)
        self.assertEqual(p['G13'].value,'=Inputs!C47')
        self.assertEqual(p['I12'].value,'=C12+F12')
        self.assertEqual(p['M12'].value,18)
        self.assertEqual(p['A13'].value,'untouched')
        self.assertEqual(p['C8'].value,'=SUM(C11:C1000)')
        for col in 'CFM':
            self.assertIsNone(p[col+'11'].value)
        self.assertIn('Inputs!E49',p['D11'].value)
        self.assertIn('Inputs!C49',p['G11'].value)
        self.assertEqual(book['Inputs']['C48'].value,8491.54)
        self.assertEqual(book['Inputs']['E48'].value,3181.60)
        self.ppc['D13'] = 33
        self.upload_fixture()
        with self.assertRaises(ValueError):
            day_row(self.file.content,today)

    def setUp(self):
        self.book = Workbook()
        self.inputs = self.book.active
        self.inputs.title = 'Inputs'
        self.ppc = self.book.create_sheet('PPC MIS')
        self.inputs['B48'] = self.ppc['B11'] = DAY
        self.inputs['C48'].number_format = '#,##0.00'
        self.ppc['F6'], self.ppc['G7'] = 'Meta CRM', 'Spend'
        self.ppc['G11'] = '=IF(COUNT(Inputs!C48),Inputs!C48,IF(COUNT(Inputs!H48),Inputs!H48,""))'
        self.session = Mock()

    def upload_fixture(self):
        f = io.BytesIO()
        self.book.save(f)
        self.file = Mock(content=f.getvalue(), headers={'ETag':'"version"'})
        self.session.get.return_value = self.file

    def test_update_and_repeat(self):
        self.upload_fixture()
        def save(url, data, headers, timeout):
            self.assertEqual(headers['If-Match'],'"version"')
            self.file.content = data
            return Mock()
        self.session.patch.side_effect = save
        self.assertEqual(sync(self.session,DAY,COST),'updated')
        b = load_workbook(io.BytesIO(self.file.content))
        self.assertEqual(b['Inputs']['C48'].value,8491.54)
        self.assertEqual(b['PPC MIS']['G11'].value,self.ppc['G11'].value)
        self.assertEqual(sync(self.session,DAY,COST),'already matched')
        self.session.patch.assert_called_once()

    def test_block(self):
        for sheet, cell, value in [(self.inputs,'C48',4),(self.inputs,'B49',DAY),
                                   (self.ppc,'G11','=Inputs!C47'),(self.ppc,'B11',None)]:
            prior = sheet[cell].value
            sheet[cell] = value
            self.upload_fixture()
            with self.assertRaises(ValueError):
                sync(self.session,DAY,COST)
            sheet[cell] = prior
        self.session.patch.assert_not_called()

    def test_google(self):
        from backend.services.webcity_spend import cost, prepare
        client = Mock()
        row = Mock()
        row.customer.id = 2553271629
        row.customer.currency_code = 'INR'
        row.customer.time_zone = 'Asia/Kolkata'
        row.metrics.cost_micros = 3181600000
        client.get_service.return_value.search.return_value = [row]
        amount = cost(client, DAY)
        self.assertEqual(amount, Decimal('3181.60'))
        self.inputs['E29'] = 'Google spend (₹)'
        self.inputs['E48'].number_format = '#,##0.00'
        self.inputs['C48'] = 8491.54
        self.ppc['C6'], self.ppc['D7'] = 'Google Ads', 'Spend'
        self.ppc['D11'] = '=IF(COUNT(Inputs!E48),Inputs!E48,IF(COUNT(Inputs!G48),Inputs!G48,""))'
        self.upload_fixture()
        output = prepare(self.file.content, DAY, amount, True)
        self.assertEqual(prepare(output, DAY, amount, True), output)
        book = load_workbook(io.BytesIO(output))
        self.assertEqual(book['Inputs']['E48'].value,3181.6)
        self.assertEqual(book['Inputs']['C48'].value,8491.54)
        self.assertEqual(book['PPC MIS']['D11'].value, self.ppc['D11'].value)
        row.customer.id = 1
        with self.assertRaises(ValueError):
            cost(client, DAY)
        self.ppc['D11'] = '=Inputs!E47'
        self.upload_fixture()
        with self.assertRaises(ValueError):
            prepare(self.file.content, DAY, amount, True)
