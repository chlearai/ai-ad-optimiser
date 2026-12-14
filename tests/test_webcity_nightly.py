import io
import unittest
from datetime import date
from decimal import Decimal
from openpyxl import Workbook, load_workbook
from openpyxl.utils.datetime import to_excel
from backend.services.mantri_nightly import overview, patch_overview, meta
from backend.services.mantri_spend import reconcile, patch


class Nightly(unittest.TestCase):
    def test_reconcile(self):
        book = Workbook()
        log = book.active
        log.title = 'Daily Log'
        log['A4'], log['B4'], log['Q4'] = 'Date','Source','Spend (₹)'
        day = date(2026,12,12)
        log['A5'], log['B5'], log['Q5'] = day,'Facebook',7307.03
        log['A6'], log['B6'], log['Q6'] = day,'Meta',11
        sheet = book.create_sheet('Meta Overview')
        sheet['A1'], sheet['C2'], sheet['D2'] = 'MANTRI WEBCITY','Through date',day
        sheet['C5'], sheet['E2'] = 106,'old'
        buf = io.BytesIO()
        book.save(buf)
        source = [['Day','','','Amount spent'],[to_excel(day),12,None,7307.94]]
        raw = buf.getvalue()
        today = date(2026,12,13)
        _, path, changes = reconcile(source,raw,today,1)
        self.assertEqual(changes,{'Q5':7307.94})
        saved = patch_overview(patch(raw,path,changes),{'D2':to_excel(today),'C5':113,'E2':'A & B'})
        self.assertEqual(reconcile(source,saved,today,1)[2],{})
        self.assertEqual(load_workbook(io.BytesIO(saved))['Daily Log']['Q6'].value,11)

    def test_breakdown(self):
        rows = {1:['2026-12-13','2_bhk','1.45_cr_to_1.70_cr','within_3_months','call_me_first']}
        ads = [dict(campaign_name='InstantForm',ad_name='pool',spend='12',actions=[])]
        changes = overview(rows,date(2026,12,13),ads,Decimal('12'),{'K41':1,'K42':0})
        self.assertEqual((changes['C25'],changes['C5'],changes['M9']),(1,1,1))
        self.assertRaises(ValueError,overview,rows,date(2026,12,13),ads,Decimal('13'),{})
        self.assertEqual(meta.submission_id('l:123'),meta.submission_id('123'))

