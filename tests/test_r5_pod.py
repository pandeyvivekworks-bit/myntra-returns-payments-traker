from datetime import date
from io import BytesIO
from zipfile import ZipFile
from openpyxl import Workbook
from app.importer import rows_for, normalize, tracking_pod, normalize_tracking_pod
from app.reconcile import reconcile
import os, sys, subprocess, tempfile

def workbook(awb):
 w=Workbook(); w.active.append(['Tracking ID']);w.active.append([awb]);f=BytesIO();w.save(f)
 # Actual courier export declares A1:A1 even though data follows.
 output=BytesIO()
 with ZipFile(f) as z,ZipFile(output,'w') as target:
  for i in z.infolist():
   b=z.read(i)
   if i.filename=='xl/worksheets/sheet1.xml':b=b.replace(b'ref="A1:A2"',b'ref="A1:A1"')
   target.writestr(i,b)
 return output.getvalue()

def test_bad_dimension_and_original_format():
 name='PICKUPS_2026-11-30_123.xlsx'
 with_source=[]
 for head,rows in rows_for(name,workbook('F001')):
  info=tracking_pod(name,head);assert info==('pickup','2026-11-30')
  with_source.extend(normalize_tracking_pod(name,r,info) for r in rows)
 assert len(with_source)==1 and with_source[0]['ids']=={'fwd':'F001'}
 ready=normalize('ready',{'order_release_id':'R1','awb_number':'F001','order_date':'2026-11-29'})
 s=reconcile([ready,*with_source,*with_source],date(2026,12,1));assert len(s['pod'])==1;assert s['orders'][0]['status']=='In transit';assert s['orders'][0]['order_date']=='2026-11-29';assert s['orders'][0]['pickup_pod_date']=='2026-11-30'

def test_tracking_only_return_needs_receipt_and_unmatched_visible():
 name='RETURNS_2026-11-30_123.xlsx'; pod=lambda awb:normalize_tracking_pod(name,{'tracking_id':awb},('return','2026-11-30'))
 core=normalize('returns',{'order_id':'R1','return_id':'RET1','return_tracking_number':'B001','return_created_date':'2026-10-01','type':'Return'})
 s=reconcile([core,pod('B001'),pod('B002')],date(2026,12,1));assert len(s['claims'])==1;assert {x['status'] for x in s['pod']}=={'Receipt verification pending','Unmatched AWB'};assert s['orders'][0]['return_pod_date']=='2026-11-30';assert not s['orders'][0]['return_received']
 core2=normalize('returns',{'order_id':'R2','return_id':'RET2','forward_tracking_number':'F001','return_created_date':'2026-10-01','type':'RTO'})
 s=reconcile([core2,pod('F001')],date(2026,12,1));assert s['pod'][0]['match_method']=='RTO forward AWB';assert len(s['claims'])==1
 core3=normalize('returns',{'order_id':'R3','return_id':'RET3','forward_tracking_number':'F001','return_created_date':'2026-10-01','type':'Return'})
 s=reconcile([core2,core3,pod('F001')],date(2026,12,1));assert s['pod'][0]['status']=='Ambiguous AWB - review'

def test_recovery_confirm_and_export_api():
 code=r'''
from fastapi.testclient import TestClient
from app.main import app
from app.db import engine, imports, now
from app.reconcile import snapshot
from sqlalchemy import insert
from hashlib import sha256
from tests_helper import workbook
c=TestClient(app);a=('admin','synthetic-password-2026');h={'x-returnledger':'1'}
def upload(name,b,scope='seller-27670'):return c.post('/api/import',auth=a,headers=h,data={'scope':scope},files={'file':(name,b)}).json()[0]
ret=b'Order ID,Return ID,Forward Tracking Number,Return Tracking Number,Return Created Date,Type\nR1,RET1,F001,B001,2026-01-01,Return\n'
assert upload('returns.csv',ret)['status']=='saved'
name='RETURNS_2026-02-01_1.xlsx';raw=workbook('B001')
with engine.begin() as conn:conn.execute(insert(imports).values(scope='seller-27670',name=name,digest=sha256(raw).hexdigest(),kind='other',rows=0,created=now(),data=raw))
assert snapshot('seller-27670')['pod']==[]
r=upload(name,raw);assert r['recovered'] and r['mapped']==1,r
assert upload(name,raw)['status']=='duplicate'
row=c.get('/api/table/pod',auth=a).json()['rows'][0];assert row['status']=='Receipt verification pending'
assert c.get('/api/table/claims',auth=a).json()['total']==1
payload={'key':row['key'],'awb':row['awb'],'pod_date':row['date'],'receipt_date':'2026-02-01','confirmed':True}
assert c.post('/api/pod/confirm-receipt',auth=a,json=payload).status_code==403
assert c.post('/api/pod/confirm-receipt?scope=other',auth=a,headers=h,json=payload).status_code==409
assert c.post('/api/pod/confirm-receipt',auth=a,headers=h,json=payload).status_code==200
assert c.get('/api/table/claims',auth=a).json()['total']==0
assert c.get('/api/table/pod',auth=a).json()['total']==1
assert c.get('/api/table/returns',auth=a).json()['rows'][0]['return_received']=='2026-02-01'
assert c.get('/api/export/pod',auth=a).content[:2]==b'PK'
'''
 with tempfile.TemporaryDirectory() as tmp:
  from pathlib import Path
  import inspect
  Path(tmp,'tests_helper.py').write_text('from io import BytesIO\nfrom zipfile import ZipFile\nfrom openpyxl import Workbook\n'+inspect.getsource(workbook))
  subprocess.run([sys.executable,'-c',code],env=dict(os.environ,PYTHONPATH=tmp+os.pathsep+os.getcwd(),DATABASE_URL='sqlite:///'+tmp+'/test.db',ADMIN_USER='admin',ADMIN_PASSWORD='synthetic-password-2026',DEMO_MODE='0'),check=True)
