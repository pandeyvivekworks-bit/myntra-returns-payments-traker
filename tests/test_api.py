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
'''
    with tempfile.TemporaryDirectory() as tmp:
        env=dict(os.environ,DATABASE_URL='sqlite:///'+tmp+'/test.db',ADMIN_USER='admin',ADMIN_PASSWORD='synthetic-password-2026',DEMO_MODE='0')
        subprocess.run([sys.executable,'-c',code],env=env,check=True)
