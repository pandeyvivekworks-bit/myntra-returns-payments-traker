"""Run separately in a fresh process; no live database access."""
import os,tempfile,unittest,io,csv
from pathlib import Path
from datetime import date
from openpyxl import Workbook
_tmp=tempfile.TemporaryDirectory()
os.environ['DATABASE_URL']='sqlite:///'+str(Path(_tmp.name)/'r154.db')
os.environ['DEMO_MODE']='1';os.environ.pop('ADMIN_PASSWORD',None);os.environ.pop('RAILWAY_ENVIRONMENT',None)
from app import returns15 as r
from app.main import app
from fastapi.testclient import TestClient

def portal(line,awb,kind,creation='2026-11-22'):
 return dict(order_line_id=line,return_tracking_number=awb if kind=='Return' else '',deliver_to_seller_date='2026-12-02',seller_id='27670',status='Ret Delivered' if kind=='Return' else 'Delivered',type=kind,forward_tracking_number_1='FW'+line if kind=='Return' else awb,return_created_date=creation if kind=='Return' else '1970-01-01',rto_cancel_date=creation if kind!='Return' else '',return_id='RID'+line,order_created_date='2026-11-01')
def csvbytes(rows):
 f=io.StringIO();w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows);return f.getvalue().encode()
class CountdownTests(unittest.TestCase):
 def test_clocks_and_prefixes(self):
  old=r.today;r.today=lambda:date(2026,12,4)
  try:
   with TestClient(app) as c:
    r.import_one('returns.csv',csvbytes([portal('A1','MYS123','Return'),portal('A2','MYS456','RTO_or_Cancel'),portal('A3','MYR789','Return'),portal('A4','MYR999','Return','1970-01-01')]))
    def get(view='claimwatch',params=''):return {x['line']:x for x in c.get('/api/page/'+view+'?size=100&'+params).json()['rows']}
    w=get();self.assertEqual(set(w),{'A1','A2','A3','A4'});self.assertEqual(w['A1']['claim_age_days'],12);self.assertEqual(w['A1']['claim_days_until_open'],48);self.assertEqual(w['A1']['claim_days_left'],108);self.assertEqual(w['A1']['delivery_age_days'],2);self.assertEqual(w['A1']['delivery_days_left'],5);self.assertEqual(w['A1']['delivery_review_deadline'],'2026-12-09')
    self.assertEqual(set(get(params='series=MYS')),{'A1','A2'});self.assertEqual(set(get(params='series=MYR')),{'A3','A4'});self.assertEqual(w['A2']['claim_category'],'RTO_or_Cancel');self.assertEqual(w['A1']['claim_category'],'Return');self.assertEqual(w['A3']['claim_open'],w['A1']['claim_open']);self.assertIsNone(w['A4']['claim_open']);self.assertEqual(w['A4']['delivery_days_left'],5)
    ex=c.get('/api/export/claimwatch?series=MYR');self.assertEqual(ex.status_code,200);self.assertIn('delivery_days_left',ex.text);self.assertIn('MYR789',ex.text);self.assertNotIn('MYS123',ex.text)
    self.assertEqual(c.get('/api/page/claimwatch?series=bad').status_code,400)
    r.today=lambda:date(2026,12,9);self.assertEqual(get()['A1']['delivery_days_left'],0)
    r.today=lambda:date(2026,12,10);self.assertEqual(get()['A1']['delivery_days_left'],-1)
    r.today=lambda:date(2027,1,21);self.assertEqual(get()['A1']['claim_days_until_open'],0)
    r.today=lambda:date(2027,3,22);self.assertEqual(get()['A1']['claim_days_left'],0)
    r.today=lambda:date(2027,3,23);self.assertEqual(get()['A1']['claim_days_left'],-1)
    b=io.BytesIO();wb=Workbook();ws=wb.active;ws.append(['Tracking ID']);ws.append(['MYS123']);wb.save(b);r.import_one('RETURNS_2026-12-02.xlsx',b.getvalue());self.assertNotIn('A1',get());self.assertIn('A1',get('deliveryreview'));self.assertIsNone(get('deliveryreview')['A1']['claim_deadline'])
    self.assertEqual(c.get('/api/dashboard').json()['deliveryreview'],4)
  finally:r.today=old
if __name__=='__main__':unittest.main()
