import io, unittest
from datetime import date
from openpyxl import Workbook,load_workbook
from backend.services.mantri_spend import reconcile, patch

class SpendTest(unittest.TestCase):
    def test_round_trip(self):
        book=Workbook()
        s=book.active
        s.title='Daily Log'
        s['A4'],s['B4'],s['Q4']='Date','Source','Spend (₹)'
        for i in range(5,10):
            s[f'A{i}']=date(2026,12,i)
            s[f'B{i}']='Meta' if i==7 else 'Facebook'
            s[f'Q{i}']= '=1+1' if i==8 else 99
        s['Q9']=None
        s['Q9'].number_format='0.00'
        data=io.BytesIO()
        book.save(data)
        values=[['Day','','','Amount spent']]+[[(date(2026,12,i)-date(1899,12,30)).days,0,0,v] for i,v in enumerate([0,None,45,55,1223.73],5)]
        today=date(2026,12,12)
        rows,path,changes=reconcile(values,data.getvalue(),today)
        self.assertEqual(len(rows),14)
        self.assertEqual(changes,{'Q5':0,'Q9':1223.73})
        out=patch(data.getvalue(),path,changes)
        self.assertFalse(reconcile(values,out,today)[2])
        self.assertEqual(load_workbook(io.BytesIO(out)).active['Q8'].value,'=1+1')
        self.assertNotIn('Q5',reconcile(values+[values[1]],data.getvalue(),today)[2])
