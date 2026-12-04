import os,tempfile,unittest,io,hashlib,time
from pathlib import Path
from openpyxl import Workbook
_tmp=tempfile.TemporaryDirectory()
os.environ['DATABASE_URL']='sqlite:///'+str(Path(_tmp.name)/'r152.db')
os.environ['DEMO_MODE']='1';os.environ.pop('ADMIN_PASSWORD',None);os.environ.pop('RAILWAY_ENVIRONMENT',None)
from app.main import app
from app import returns15 as r
from fastapi.testclient import TestClient
from sqlalchemy import insert,select

def upload(c,name,data):
 j=c.post('/api/import',files={'file':(name,data)},headers={'X-ReturnLedger':'1'});assert j.status_code==202,j.text
 for _ in range(500):
  out=c.get('/api/jobs/'+str(j.json()['id'])).json()
  if out['state'] not in ('queued','running'):return out,j.json()
  time.sleep(.025)
 raise AssertionError('Job timeout')

def sheet(rows):
 w=Workbook();s=w.active;s.append(['Marketplace','Alias Name','Order Item ID','AWB number','Order Release ID','SKU','Brand','Bag ID / Tagloop ID','Order Date'])
 for alias,line,awb in rows:s.append(['Myntra PPMP',alias,line,awb,'R'+line,'SKU','Brand','TAG'+line,'04/12/2026 10:00:00'])
 b=io.BytesIO();w.save(b);return b.getvalue()

class MultiSeller(unittest.TestCase):
 def test_workflow(self):
  with TestClient(app) as c:
   def scan(code,fmt='code_128'):return c.post('/api/cancel/scan',json={'barcode':code,'format':fmt},headers={'X-ReturnLedger':'1'})
   def dashboard():return c.get('/api/dashboard').json()
   b=sheet([('MY_Twinslady','10001','TESTAWB01'),('MY_MFB-Moda','10001','TESTAWB02'),('MY_PREMNAD','10002','TESTAWB03'),('OTHER','10003','TESTAWB04')]);name='Ready_to_Ship_test.xlsx'
   # Emulate R15.1's successful old job/file digest, then replay identical input.
   digest=hashlib.sha256(b).hexdigest()
   with r.engine.begin() as db:
    db.execute(insert(r.files).values(digest=digest,name=name,kind='ready_ship',rows=4,created=r.stamp()))
    db.execute(insert(r.jobs).values(digest=digest,name=name,state='complete',rows=4))
   j,d=upload(c,name,b);self.assertFalse(d['duplicate']);self.assertEqual(j['state'],'complete');self.assertEqual(dashboard()['ready'],3);self.assertEqual(dashboard()['returns'],0)
   self.assertEqual(scan('TESTAWB02','qr_code').status_code,409)
   self.assertEqual(scan('TESTAWB02','data_matrix').status_code,409)
   self.assertEqual(scan('TESTAWB04').status_code,404)
   self.assertEqual(scan('TESTAWB03').json()['seller_alias'],'MY_PREMNAD')
   self.assertEqual(scan('TESTAWB02').json()['line'],'10001')
   self.assertEqual(scan('TESTAWB02').json()['status'],'already_scanned');self.assertEqual(dashboard()['ready'],1)
   self.assertEqual(c.get('/api/page/ready?q=10001').json()['rows'][0]['seller_alias'],'MY_Twinslady')
   self.assertEqual(c.get('/api/page/cancelled?q=10001').json()['rows'][0]['seller_alias'],'MY_MFB-Moda')
   self.assertTrue(upload(c,name,b)[1]['duplicate'])
   j,_=upload(c,'Ready_to_Ship_next.xlsx',sheet([('MY_MFB-Moda','10001','TESTAWB02'),('MY_PREMNAD','10002','TESTAWB03'),('MY_Twinslady','10004','SHAREDAWB'),('MY_PREMNAD','10005','SHAREDAWB')]));self.assertIn('2 protected',j['message']);self.assertEqual(scan('SHAREDAWB').status_code,409)
   self.assertEqual(dashboard()['ready'],3)
if __name__=='__main__':unittest.main()
