import subprocess,sys,os

def test_import_history_does_not_build_snapshot_and_history_failure(tmp_path):
 code=r'''
from fastapi.testclient import TestClient
from sqlalchemy import event,select,func
from sqlalchemy.exc import OperationalError
from app import main
from app.db import engine,imports,evidence
c=TestClient(main.app);a=('admin','test-password-2026');h={'x-returnledger':'1'}
raw=b'Order ID,Cancelled Date,Order Date,Platform\nO1,2026-11-30,2026-11-29,myntra\n'
def bad(*args,**kwargs):raise AssertionError('snapshot should not run')
main.snapshot=bad
@event.listens_for(engine,'before_cursor_execute')
def fail_history(conn,cursor,statement,parameters,context,executemany):
 if statement.lstrip().upper().startswith('INSERT INTO BATCH_ATTEMPTS'):raise OperationalError('test',None,Exception('synthetic failure'))
r=c.post('/api/import',auth=a,headers=h,files={'file':('order.csv',raw,'text/csv')})
assert r.status_code==200,r.text
assert r.json()[0]['status']=='saved' and r.json()[0]['history_warning'],r.text
r=c.get('/api/page/imports?marketplace=myntra',auth=a);assert r.status_code==200,r.text
assert r.json()['table']['total']==1,r.text
assert r.json()['insights']['workspace_wide'] is True
assert r.json()['insights']['exceptions'] is None
with engine.connect() as conn:assert conn.execute(select(func.count()).select_from(evidence)).scalar()==1
'''
 subprocess.run([sys.executable,'-c',code],env=dict(os.environ,DATABASE_URL='sqlite:///'+str(tmp_path/'test.db'),ADMIN_USER='admin',ADMIN_PASSWORD='test-password-2026',DEMO_MODE='0'),check=True)

def test_zip_stops_on_database_error(monkeypatch):
 import io,zipfile
 from sqlalchemy.exc import OperationalError
 from app import importer
 b=io.BytesIO()
 with zipfile.ZipFile(b,'w') as z:
  for n in ['first.csv','second.csv','third.csv']:z.writestr(n,b'a,b\n1,2')
 calls=[]
 def fake(scope,name,data):
  calls.append(name)
  if name=='second.csv':raise OperationalError('test',None,Exception('secret'))
  return {'file':name,'status':'saved','rows':1,'mapped':1}
 monkeypatch.setattr(importer,'ingest_one',fake)
 result=importer.ingest('test','a.zip',b.getvalue())
 assert calls==['first.csv','second.csv']
 assert [r['status'] for r in result]==['saved','failed','not_processed']
 assert 'secret' not in str(result)
