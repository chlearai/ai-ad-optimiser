from datetime import date
from unittest import TestCase
from unittest.mock import patch, MagicMock
from backend.services import mantri_meta_leads as meta
from backend.services.webcity_intake import matches, account_spend, verify_spend


class WebcityIntake(TestCase):
    today = date(2026,12,15)

    @patch('backend.services.webcity_intake.fetch_meta_insights')
    def test_daily_account_scope(self, fetch):
        row = dict(date_start='2026-12-15', spend='123.45')
        fetch.return_value = ([row], dict(id='act_'+meta.ACCOUNT))
        self.assertEqual(str(account_spend(None,self.today)[1]['2026-12-15']), '123.45')
        fetch.return_value = ([row,row], dict(id=meta.ACCOUNT))
        with self.assertRaises(ValueError):
            account_spend(None,self.today)
        fetch.return_value = ([row], dict(id='other'))
        with self.assertRaises(ValueError):
            account_spend(None,self.today)

    @patch.object(meta,'workbook_rows')
    def test_readback(self, read):
        read.return_value = ({}, [[],[1,2,5,10],['TOTAL',2,5,10]], 100)
        result = MagicMock()
        get = result.values.return_value.get.return_value.execute
        get.return_value = dict(values=[[10],[10]])
        self.assertEqual(verify_spend(result,meta.INCEPTION,{'2026-12-04':10}),10)
        get.return_value = dict(values=[[10],[9]])
        with self.assertRaises(ValueError):
            verify_spend(result,meta.INCEPTION,{'2026-12-04':10})

    def lead(self, ad):
        return dict(id='l:'+ad, ad_id=ad, created_time='2026-12-14T20:30:00+0000',
                    field_data=[dict(name='email',values=['sample@example.org'])])

    def test_all_ads_including_same_contact(self):
        with patch.object(meta,'graph_rows',side_effect=[
            [{'id':'1','leads':{'data':[self.lead('1')]*2}},
             {'id':'2','leads':{'paging':{'next':'more'}}},{'id':'3'}],
            [self.lead('2')]]) as api:
            rows = meta.fetch_submissions('fake', self.today)
            self.assertEqual(set(rows),{'1','2'})
            self.assertEqual(rows['1'][8:10],['',''])
            self.assertTrue(rows['1'][0].startswith('2026-12-15'))
            self.assertEqual(api.call_args_list[0].args[0],'act_659767289051926/ads')
            self.assertEqual(api.call_count,2)
            self.assertEqual(api.call_args_list[1].args[0],'2/leads')

    def test_wrong_ad(self):
        with patch.object(meta,'graph_rows',return_value=[{'id':'1','leads':{'data':[self.lead('2')]}}]):
            with self.assertRaises(ValueError):
                meta.fetch_submissions('fake', self.today)

    def test_contact_requires_both_and_preserves_review(self):
        row = ['']*6+['p:+919999999999','test@example.org','','','1']
        people = [dict(phone='9999999999',email='TEST@example.org')]
        self.assertEqual(matches({1:row,2:row[:9]+['Review','2'],3:row[:7]+['other@example.org','','','3']},people),{1})

    def test_missing_coverage_stops_write(self):
        sheet = MagicMock()
        rows = {0:list(meta.HEADERS),1:['2026-12-14']+['']*9+['11']}
        with patch.object(meta,'workbook_rows',return_value=(rows,[],100)):
            with self.assertRaisesRegex(ValueError,'coverage'):
                meta.sync(sheet,{},self.today,[])
        sheet.batchUpdate.assert_not_called()
