import os,tempfile,unittest,io,csv,time
from datetime import timedelta
from pathlib import Path
os.environ['DEMO_MODE']='1'
# Run in isolated process; never against a configured production DB.
_tmp=tempfile.TemporaryDirectory();os.environ['DATABASE_URL']='sqlite:///'+str(Path(_tmp.name)/'r15.db');os.environ.pop('ADMIN_PASSWORD',None);os.environ.pop('RAILWAY_ENVIRONMENT',None)
from fastapi.testclient import TestClient
from app.main import app
from app import returns15 as r
from app.db import engine
from sqlalchemy import select

def csvbytes(rows):
 f=io.StringIO();w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows);return f.getvalue().encode()
def elite(line,awb,**kw):
 return dict(sub_order_number=line,sent_awb=awb,return_is_received='No',return_received_date='',item_status='ready to ship',platform='Myntra PPMP 2',alias_name='MY_Twinslady',order_release_id='R'+line,sku='SKU-'+line,return_awb='',return_type='',return_delivered_date='',is_cancelled='No',pickup_scan_status='No',**kw)
def portal(line,awb,d):return dict(order_line_id=line,return_tracking_number=awb,deliver_to_seller_date=d,seller_id='27670',status='Ret Delivered',type='Return',forward_tracking_number_1='FW'+line)
def upload(c,name,data):
 j=c.post('/api/import',files={'file':(name,data)},headers={'X-ReturnLedger':'1'});assert j.status_code==202,j.text
 for _ in range(200):
  job=c.get('/api/jobs/'+str(j.json()['id'])).json()
  if job['state'] not in ('queued','running'):return job,j.json()
  time.sleep(.05)
 raise AssertionError('Job timeout')
class Operations(unittest.TestCase):
 def test_workflow(self):
  with TestClient(app) as c:
   d=(r.today()-timedelta(days=7)).isoformat();d2=(r.today()-timedelta(days=6)).isoformat()
   p=csvbytes([portal('1001','RET1001',d),portal('1002','RET1002',d2),portal('1003','RET1003','00:27.0')])
   job,_=upload(c,'Return_Delivery.csv',p);self.assertEqual(job['state'],'complete')
   self.assertEqual(c.get('/api/dashboard').json()['missing'],1);self.assertEqual(c.get('/api/dashboard').json()['pending'],1);self.assertEqual(c.get('/api/dashboard').json()['review'],1)
   j,dup=upload(c,'Return_Delivery.csv',p);self.assertTrue(dup['duplicate'])
   self.assertEqual(c.get('/api/dashboard').json()['returns'],3)
   from openpyxl import Workbook
   wb=Workbook();ws=wb.active;ws.append(['Tracking ID']);ws.append(['RET1001']);ws.append(['UNKNOWN']);buf=io.BytesIO();wb.save(buf)
   j,_=upload(c,'RETURNS_'+d+'_x.xlsx',buf.getvalue());self.assertEqual(j['state'],'complete');self.assertEqual(c.get('/api/dashboard').json()['missing'],1) # POD not receipt
   rr=elite('1001','FW1001');rr.update(return_is_received='Yes',return_received_date=r.today().isoformat(),item_status='returned',return_awb='RET1001',return_type='customer_return',return_delivered_date=d)
   r1=elite('2001','FORWARD2001');r2=elite('2002','SHARED2000');r3=elite('2003','SHARED2000');r4=elite('2004','SHIPPED2004');r4.update(item_status='shipped',pickup_scan_status='Yes')
   j,_=upload(c,'Order_Analysis_03-12-2026_19-32-07.csv',csvbytes([rr,r1,r2,r3,r4]));self.assertEqual(j['state'],'complete')
   self.assertEqual(c.get('/api/dashboard').json()['missing'],0);self.assertEqual(c.get('/api/dashboard').json()['ready'],3)
   def scan(b,fmt):return c.post('/api/cancel/scan',json={'barcode':b,'format':fmt},headers={'X-ReturnLedger':'1'})
   self.assertEqual(scan('FORWARD2001','qr_code').status_code,409);self.assertEqual(scan('SHARED2000','code_128').status_code,409);self.assertEqual(scan('SHIPPED2004','code_128').status_code,409);self.assertEqual(scan('ABSENT','code_128').status_code,404)
   self.assertEqual(scan('FORWARD2001','code_128').json()['status'],'cancelled');self.assertEqual(scan('FORWARD2001','code_128').json()['status'],'already_scanned');self.assertEqual(c.get('/api/dashboard').json()['ready'],2)
   self.assertEqual(c.get('/api/page/cancelled?q=FORWARD2001').json()['rows'][0]['scan_format'],'code_128')
   self.assertEqual(c.post('/api/cancel/scan',json={'barcode':'SHARED2000','format':'code_128'}).status_code,403)
   self.assertEqual(c.get('/api/page/returns?from_date=2026-99-99').status_code,400)
   self.assertEqual(c.get('/api/page/returns?size=1').json()['size'],1)
   self.assertEqual(c.get('/api/summary').status_code,404)
   self.assertEqual(c.get('/api/export/returns').status_code,200)
   self.assertEqual(c.get('/health').json()['status'],'ok')
   self.assertEqual(c.get('/').status_code,200)
   j,_=upload(c,'payment.csv',b'utr,amount\nX,100\n');self.assertEqual(j['state'],'failed')
   with engine.connect() as conn:self.assertTrue(all(x is None for x in conn.execute(select(r.jobs.c.data)).scalars()))
if __name__=='__main__':unittest.main()
