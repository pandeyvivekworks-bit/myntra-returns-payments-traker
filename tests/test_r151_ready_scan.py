import os, tempfile, unittest, io, time
from pathlib import Path
from openpyxl import Workbook
_tmp=tempfile.TemporaryDirectory()
os.environ['DATABASE_URL']='sqlite:///'+str(Path(_tmp.name)/'r151.db')
os.environ['DEMO_MODE']='1';os.environ.pop('ADMIN_PASSWORD',None);os.environ.pop('RAILWAY_ENVIRONMENT',None)
from fastapi.testclient import TestClient
from app.main import app
from app import returns15 as r

def xlsx(rows):
 w=Workbook();s=w.active;s.append(['Marketplace','Alias Name','Order Item ID','AWB number','Order Release ID','SKU','Brand','Bag ID / Tagloop ID','Order Date'])
 for row in rows:s.append(row)
 b=io.BytesIO();w.save(b);return b.getvalue()
def row(line,awb,alias='MY_Twinslady'):return ['Myntra PPMP 2',alias,line,awb,'R'+line,'SKU-'+line,'Brand','TAG'+line,'04/12/2026 10:00:00']
def upload(c,name,data):
 j=c.post('/api/import',files={'file':(name,data)},headers={'X-ReturnLedger':'1'});assert j.status_code==202,j.text
 for _ in range(300):
  result=c.get('/api/jobs/'+str(j.json()['id'])).json()
  if result['state'] not in ('queued','running'):return result,j.json()
  time.sleep(.05)
 raise AssertionError('Job timeout')
class ReadyScan(unittest.TestCase):
 def test_ready(self):
  with TestClient(app) as c:
   # Use shipping label format from supplied PDF, synthetic order association only.
   b=xlsx([row('9001','MYSC1380975954'),row('9002','MYSP1518054961'),row('9003','MYEP1148602802','OTHER')]);j,_=upload(c,'Ready_to_Ship_2026-12-04.xlsx',b);self.assertEqual(j['state'],'complete');self.assertEqual(j['rows'],3);self.assertIn('1 invalid / out-of-workspace',j['message']);self.assertEqual(c.get('/api/dashboard').json()['ready'],2)
   def scan(awb,fmt='code_128'):return c.post('/api/cancel/scan',json={'barcode':awb,'format':fmt},headers={'X-ReturnLedger':'1'})
   self.assertEqual(scan('MYSC1380975954','data_matrix').status_code,409)
   self.assertEqual(scan('MYSC1380975954','qr_code').status_code,409)
   self.assertEqual(scan('TAG9001').status_code,404)
   self.assertEqual(scan('MYEP1148602802').status_code,404)
   self.assertEqual(scan('MYSC1380975954').json()['status'],'cancelled');self.assertEqual(scan('MYSC1380975954').json()['status'],'already_scanned')
   self.assertEqual(c.get('/api/dashboard').json()['ready'],1)
   self.assertTrue(c.get('/api/page/cancelled').json()['rows'][0]['scanned_at'].endswith('+05:30'))
   j,d=upload(c,'Ready_to_Ship_2026-12-04.xlsx',b);self.assertTrue(d['duplicate'])
   b2=xlsx([row('9001','MYSC1380975954'),row('9002','MYSP1518054961'),row('9004','MYSC1380975509')]);j,_=upload(c,'Ready_to_Ship_2026-12-05.xlsx',b2);self.assertIn('1 protected',j['message']);self.assertEqual(c.get('/api/dashboard').json()['ready'],2)
   self.assertEqual(scan('MYSC1380975509','code_39').json()['status'],'cancelled')
   self.assertEqual(c.get('/api/dashboard').json()['ready'],1)
   self.assertEqual(c.get('/static/scan-success.mp3').status_code,200)
if __name__=='__main__':unittest.main()
