import os, tempfile, subprocess, sys

def test_daily_batch_and_static_assets():
 code=r'''
from fastapi.testclient import TestClient
from app.main import app
from app.reconcile import START, END
c=TestClient(app)
a=('admin','synthetic-password-2026');h={'x-returnledger':'1'}
assert (START,END)==(60,120)
assert c.get('/static/r4.js').status_code==200
assert '/static/r4.css' in c.get('/',auth=a).text
assert c.get('/api/insights/imports').status_code==401
b=b'Order ID,Return ID,Forward Tracking Number,Return Tracking Number,Return Created Date,Type\nR4,RET4,F4,B4,2026-10-01,Return\n'
def upload(name,raw):return c.post('/api/import',auth=a,headers=h,files={'file':(name,raw,'text/csv')}).json()[0]
assert upload('one.csv',b)['status']=='saved'
assert upload('renamed.csv',b)['status']=='duplicate'
assert upload('overlap.csv',b+b'\n')['status']=='saved'
assert c.get('/api/summary',auth=a).json()['total']==1
batch=c.get('/api/table/batches',auth=a).json();assert batch['total']==1 and batch['rows'][0]['duplicates']==1 and batch['rows'][0]['files']==2
assert c.get('/api/insights/imports',auth=a).json()['duplicates']==1
r=c.get('/api/table/claims',auth=a).json()['rows'][0]
assert 'return_age' in r and 'opens_in' in r
assert c.get('/api/export/batches',auth=a).content[:2]==b'PK'
assert c.get('/api/insights/imports?scope=other',auth=a).json()['duplicates']==0
'''
 with tempfile.TemporaryDirectory() as tmp:
  subprocess.run([sys.executable,'-c',code],env=dict(os.environ,DATABASE_URL='sqlite:///'+tmp+'/test.db',ADMIN_USER='admin',ADMIN_PASSWORD='synthetic-password-2026',DEMO_MODE='0',CLAIM_START_DAYS='1',CLAIM_END_DAYS='2'),check=True)
