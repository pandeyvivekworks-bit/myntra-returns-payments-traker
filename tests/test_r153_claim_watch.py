"""Isolated SQLite regression tests for policy date and missing receipt watch."""
import os,tempfile,io,csv,unittest
from datetime import date,timedelta
from pathlib import Path
from openpyxl import Workbook
from sqlalchemy import select,insert
_tmp=tempfile.TemporaryDirectory()
os.environ['DATABASE_URL']='sqlite:///'+str(Path(_tmp.name)/'claims.db')
os.environ['DEMO_MODE']='1';os.environ.pop('ADMIN_PASSWORD',None);os.environ.pop('RAILWAY_ENVIRONMENT',None)
from app import returns15 as r
from app.db import init
from app.main import app
from fastapi.testclient import TestClient

def csvbytes(rows):
 f=io.StringIO();w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows);return f.getvalue().encode()
def portal(line,creation,delivery='2026-12-02',kind='Return'):
 return dict(order_line_id=line,return_tracking_number='RET'+line,deliver_to_seller_date=delivery,seller_id='27670',status='Ret Delivered',type=kind,forward_tracking_number_1='FW'+line,return_created_date=creation if kind=='Return' else '1970-01-01',rto_cancel_date=creation if kind!='Return' else '',return_id='RID'+line,order_created_date='2026-09-10')
def pod(awbs):
 w=Workbook();s=w.active;s.append(['Tracking ID',None,None,'MATCHED']);
 for a in awbs:s.append([a,None,None,a])
 b=io.BytesIO();w.save(b);return b.getvalue()
def elite(line):
 return dict(sub_order_number=line,sent_awb='FW'+line,return_awb='RET'+line,return_is_received='Yes',return_received_date='2026-12-03',return_delivered_date='2026-12-02',item_status='returned',platform='Myntra PPMP 2',alias_name='MY_Twinslady',return_type='customer_return',is_cancelled='No',pickup_scan_status='Yes')
class Claims(unittest.TestCase):
 def test_window_and_reconciliation(self):
  old=r.today;r.today=lambda:date(2026,12,4)
  try:
   with TestClient(app) as c:
    rows=[portal('A01','2026-11-22'),portal('A02','2026-10-05',kind='RTO_or_Cancel'),portal('A03','1970-01-01'),portal('A04','2026-08-01'),portal('A05','2026-11-20','2026-12-05'),portal('A06','2026-11-20','00:27.0'),portal('A07','2026-11-20'),portal('A08','2026-11-20')]
    b=csvbytes(rows);name='Myntra_Return_Delivery.csv'
    # Older application recorded the digest; replay with new parser backfills dates.
    import hashlib
    with r.engine.begin() as db:db.execute(insert(r.files).values(digest=hashlib.sha256(b).hexdigest(),name=name,kind='myntra_return',rows=len(rows),created=r.stamp()))
    self.assertIn('8 valid',r.import_one(name,b)[2]);self.assertIn('Duplicate',r.import_one(name,b)[2]);
    def watch():return {x['line']:x for x in c.get('/api/page/claimwatch?size=100').json()['rows']}
    w=watch();self.assertEqual(set(w),{'A01','A02','A03','A04','A07','A08'});self.assertEqual(w['A01']['claim_open'],'2027-01-21');self.assertEqual(w['A01']['claim_deadline'],'2027-03-22');self.assertEqual(w['A02']['claim_status'],'NPR window open — verify evidence');self.assertIsNone(w['A03']['claim_open']);self.assertEqual(w['A04']['claim_status'],'Review prior policy')
    r.import_one('TWINS MYS RETURNS_2026-12-02.xlsx',pod(['RETA07']));self.assertNotIn('A07',watch());self.assertFalse(c.get('/api/page/returns?q=A07').json()['rows'][0]['received'])
    r.import_one('Order_Analysis_04-12-2026_14-53-00.csv',csvbytes([elite('A08')]));self.assertNotIn('A08',watch());self.assertEqual(c.get('/api/page/received?q=A08').json()['total'],1)
    r.today=lambda:date(2027,1,21);self.assertEqual(watch()['A01']['claim_status'],'NPR window open — verify evidence')
    r.today=lambda:date(2027,3,22);self.assertEqual(watch()['A01']['claim_days_left'],0)
    r.today=lambda:date(2027,3,23);self.assertEqual(watch()['A01']['claim_status'],'Window passed — review')
    r.import_one('changed.csv',csvbytes([portal('A01','2026-11-23')]));self.assertIsNone(watch()['A01']['claim_open']);self.assertIn('conflicting',watch()['A01']['claim_status'])
    self.assertEqual(c.get('/api/export/claimwatch').status_code,200)
    self.assertEqual(c.get('/api/dashboard').json()['claimwatch'],len(watch()))
  finally:r.today=old
if __name__=='__main__':unittest.main()
