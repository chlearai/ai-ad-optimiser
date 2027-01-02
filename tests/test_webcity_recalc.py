from datetime import date
from io import BytesIO
from unittest import TestCase
from openpyxl import Workbook, load_workbook

from backend.services.webcity_recalc import recalculate


DAY = date(2027, 1, 1)


class TestRecalculation(TestCase):
    def setUp(self):
        self.book = Workbook()
        self.book.active.title = 'Inputs'
        inputs = self.book.active
        inputs['C29'], inputs['E29'] = 'Meta spend (₹)', 'Google spend (₹)'
        inputs['B9'] = inputs['B61'] = DAY
        inputs['C61'], inputs['E61'] = 3566.81, 1049.18
        inputs['F61'] = '=IF(COUNT(C61,E61,G61,H61)=0,"",IF(COUNT(C61),C61,H61)+IF(COUNT(E61),E61,G61))'
        inputs['D61'] = '=IF(AND(B61>=Targets!$C$18,B61<=Pipeline!$B$5,COUNT(F61)),B61,"")'
        for name, address in [('Targets','C18'),('Pipeline','B5')]:
            self.book.create_sheet(name)[address] = DAY
        m = self.book.create_sheet('PPC MIS')
        m['B11'], m['C11'], m['F11'] = DAY, 0, 5
        m['D11'] = '=IF(COUNT(Inputs!E61),Inputs!E61,IF(COUNT(Inputs!G61),Inputs!G61,""))'
        m['E11'] = '=IF(AND(COUNT(D11)=1,C11>0),D11/C11,"")'
        m['G11'] = '=IF(COUNT(Inputs!C61),Inputs!C61,IF(COUNT(Inputs!H61),Inputs!H61,""))'
        m['H11'] = '=IF(AND(COUNT(G11)=1,F11>0),G11/F11,"")'
        m['I11'] = '=IF(COUNT(C11,F11)=2,C11+F11,"")'
        m['J11'] = '=IF(COUNT(D11,G11)=2,D11+G11,"")'
        m['K11'] = '=IFERROR(IF(I11>0,J11/I11,""),"")'
        m['L11'] = '=IF(COUNT(J11),"Complete",IF(COUNT(D11),"Meta missing",IF(COUNT(G11),"Google missing","Both missing")))'
        r = self.book.create_sheet('PPC Report')
        r['K4'] = 74
        for i, title, lead, cost in [(3,'META','F','G'),(7,'Google','C','D'),(11,'Blended','I','J')]:
            r[f'B{i-2}'], r[f'B{i}'], r[f'B{i+1}'] = title, DAY, 'Total'
            r[f'C{i}'] = f"='PPC MIS'!{lead}11"
            ref = f"'PPC MIS'!{cost}11"
            r[f'D{i}'] = f'=IF(ISNUMBER({ref}),{ref},"")'
            r[f'E{i}'] = f'=IF(OR(C{i}=0,D{i}=""),"",ROUND(D{i}/C{i},2))'
            for c in 'CD':
                r[f'{c}{i+1}'] = f'=SUM({c}{i}:{c}{i})'
            r[f'E{i+1}'] = f'=IFERROR(D{i+1}/SUMIF(D{i}:D{i},">0",C{i}:C{i}),"")'

    def run_calc(self):
        buf = BytesIO()
        self.book.save(buf)
        raw, missing = recalculate(buf.getvalue(), DAY)
        self.assertEqual(recalculate(raw, DAY), (raw, missing))
        formulas = load_workbook(BytesIO(raw))
        for sheet in self.book:
            for row in sheet:
                for cell in row:
                    if cell.data_type == 'f':
                        self.assertEqual(formulas[sheet.title][cell.coordinate].value, cell.value)
        return load_workbook(BytesIO(raw), data_only=True), missing

    def test_annual_rollover(self):
        b, missing = self.run_calc()
        self.assertFalse(missing)
        r = b['PPC Report']
        self.assertEqual(r['K4'].value, 74)
        self.assertEqual(r['D4'].value, 3566.81)
        self.assertEqual(r['D8'].value, 1049.18)
        self.assertIsNone(r['E8'].value)
        self.assertEqual(r['D12'].value, 4615.99)
        self.assertEqual(r['E11'].value, 923.2)
        self.assertEqual(b['PPC MIS']['L11'].value, 'Complete')

    def test_missing_is_not_zero(self):
        self.book['Inputs']['E61'] = None
        b, missing = self.run_calc()
        self.assertEqual(missing, ['Google'])
        self.assertIsNone(b['PPC Report']['D11'].value)
        self.assertEqual(b['PPC MIS']['L11'].value, 'Google missing')
        self.book['Inputs']['E61'] = 0
        b, missing = self.run_calc()
        self.assertFalse(missing)
        self.assertEqual(b['PPC Report']['D11'].value, 3566.81)

    def test_wrong_total_range(self):
        self.book['PPC Report']['D12'] = '=SUM(D11:D14)'
        with self.assertRaisesRegex(ValueError, 'Unexpected PPC formula'):
            self.run_calc()
