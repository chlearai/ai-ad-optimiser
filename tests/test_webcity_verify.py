from unittest import TestCase
from openpyxl import Workbook
from decimal import Decimal
from backend.services.webcity_verify import check, DAY
import io, zipfile


class TestVerify(TestCase):
    def test_saved(self):
        b = Workbook()
        i = b.active
        i.title = 'Inputs'
        p = b.create_sheet('PPC MIS')
        i['B49'] = p['B11'] = DAY
        i['C49'] = 123.45
        p['F6'], p['G7'], p['G11'] = 'Meta CRM', 'Spend', '=Inputs!C49'
        f = io.BytesIO()
        b.save(f)
        cost = Decimal('123.45')
        self.assertIn('missing', check(f.getvalue(), cost))
        for val, expected in [(b'123.45','Matched.'),(b'111','PPC saved value')]:
            out = io.BytesIO()
            with zipfile.ZipFile(f) as source, zipfile.ZipFile(out,'w') as dest:
                for name in source.namelist():
                    data = source.read(name)
                    if name.endswith('sheet2.xml'):
                        import xml.etree.ElementTree as ET
                        root = ET.fromstring(data)
                        cell = root.find(".//{*}c[@r='G11']")
                        v = cell.find('{*}v')
                        if v is None:
                            v = ET.SubElement(cell,cell.tag[:-1]+'v')
                        v.text = val.decode()
                        data = ET.tostring(root)
                    dest.writestr(name,data)
            self.assertTrue(check(out.getvalue(), cost).startswith(expected),check(out.getvalue(),cost))
            self.assertFalse(check(out.getvalue(), Decimal('145')).startswith('Matched'))

