import os, tempfile, subprocess, sys

def test_api_roundtrip():
    code = '''
from fastapi.testclient import TestClient
from app.main import app
c=TestClient(app)
assert c.get('/health').status_code==200
assert c.get('/api/summary').status_code==401
auth=('admin','synthetic-password-2026')
assert c.get('/api/summary',auth=auth).json()['total']==0
csv=b'Order ID,Cancelled Date,Order Date,Platform\\nTEST-001,2026-11-30,2026-11-29,myntra\\n'
headers={'x-returnledger':'1'}
f=lambda: {'file':('cancelled.csv',csv,'text/csv')}
assert c.post('/api/import',auth=auth,files=f()).status_code==403
r=c.post('/api/import',auth=auth,headers=headers,files=f());assert r.status_code==200,r.text
assert r.json()[0]['status']=='saved'
assert c.post('/api/import',auth=auth,headers=headers,files=f()).json()[0]['status']=='duplicate'
assert c.get('/api/summary',auth=auth).json()['total']==1
assert c.get('/api/table/cancelled',auth=auth).json()['total']==1
r=c.get('/api/export/cancelled',auth=auth);assert r.status_code==200 and r.content[:2]==b'PK'
assert c.get('/api/summary?scope=another',auth=auth).json()['total']==0
ret=b'Order ID,Forward Tracking Number,Return Tracking Number,Return Created Date,Type,Return ID\\nR-AWB,000123,000456,2026-01-01,Return,RET-AWB\\n'
r=c.post('/api/import',auth=auth,headers=headers,files={'file':('returns.csv',ret,'text/csv')});assert r.json()[0]['status']=='saved',r.text
r=c.get('/api/table/claims?q=000456',auth=auth).json();assert r['total']==1,r
assert r['rows'][0]['forward_awb']=='000123' and r['rows'][0]['return_awb']=='000456',r
from openpyxl import load_workbook
from io import BytesIO
w=load_workbook(BytesIO(c.get('/api/export/claims?q=000456',auth=auth).content));rs=list(w.active.values);h=rs[0]
assert rs[1][h.index('forward_awb')]=='000123' and rs[1][h.index('return_awb')]=='000456'
el=b'Order Release ID,Sub Order Number,Sent AWB,Return Is Received,Return AWB,Return Type,Payment 1 Transaction ID,Payment 1 Final Settlement\\nR-AWB,L1,000123,No,000456,customer_return,U-DEBIT,-250\\n'
r=c.post('/api/import',auth=auth,headers=headers,files={'file':('elites.csv',el,'text/csv')});assert r.json()[0]['status']=='saved',r.text
r=c.get('/api/table/deductions?q=U-DEBIT',auth=auth).json();assert r['total']==1,r
assert r['rows'][0]['deduction_amount']==-250 and r['rows'][0]['return_awb']=='000456',r
w=load_workbook(BytesIO(c.get('/api/export/deductions',auth=auth).content));rs=list(w.active.values);assert rs[1][rs[0].index('deduction_amount')]==-250
assert c.get('/api/summary',auth=auth).json()['deduction_total']==1


'''
    with tempfile.TemporaryDirectory() as tmp:
        env=dict(os.environ,DATABASE_URL='sqlite:///'+tmp+'/test.db',ADMIN_USER='admin',ADMIN_PASSWORD='synthetic-password-2026',DEMO_MODE='0')
        subprocess.run([sys.executable,'-c',code],env=env,check=True)
