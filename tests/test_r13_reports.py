from app.report_dates import valid_window,in_window,iso_day,status_style,report_field
from datetime import date

def test_inclusive_ist_dates_and_undated_rows():
 assert valid_window('2026-11-01','2026-11-01')
 assert not valid_window('2026-11-02','2026-11-01')
 assert not valid_window('2026-02-30','')
 assert iso_day('2026-11-01T20:00:00+00:00')=='2026-11-02'
 assert in_window({'d':'2026-11-01'},'d','2026-11-01','2026-11-01')
 assert not in_window({'d':''},'d','2026-11-01','')
 assert in_window({'d':''},'d','','')
 assert report_field('returns')=='return_created' and report_field('settlements')=='date'

def test_excel_status_colors():
 assert status_style('Bank confirmed')==('DCF4E4','176238')
 assert status_style('Bank amount mismatch')==('FCE4E4','9F2020')
 assert status_style('Return received')==('DCF4E4','176238')
 assert status_style('Return not received')==('FFF1CB','805000')
 assert status_style('Expired')==('FCE4E4','9F2020')
 assert status_style('RTO')==('EDE6FA','634597')

def test_range_search_export_api(tmp_path):
 import os,subprocess,sys
 code='''
from fastapi.testclient import TestClient
from app.main import app
from openpyxl import load_workbook
from io import BytesIO
c=TestClient(app); auth=('admin','test-password-2026');hdr={'x-returnledger':'1'}
r=c.post('/api/import',auth=auth,headers=hdr,files={'file':('orders.csv',b'order release id,order line id,order tracking number,created on,delivered on,final amount,city,state\\nO1,L1,F1,2026-05-01,2026-05-05,150,Surat,GJ\\nO2,L2,F2,2026-06-01,2026-06-05,150,Delhi,DL\\n','text/csv')},data={'scope':'seller-27670'});assert r.status_code==200,r.text
base='?scope=seller-27670&marketplace=myntra&from_date=2026-05-01&to_date=2026-05-01'
for path in ('/api/table/orders','/api/page/journey'):
 r=c.get(path+base,auth=auth);assert r.status_code==200,r.text;d=r.json();d=d.get('table',d);assert d['total']==1 and d['rows'][0]['order']=='O1',d
r=c.get('/api/dashboard-page'+base,auth=auth);assert r.status_code==200,r.text;assert r.json()['summary']['total']==1
r=c.get('/api/table/cities'+base,auth=auth);assert r.status_code==200,r.text;assert r.json()['rows'][0]['city']=='Surat'
r=c.get('/api/search?scope=seller-27670&marketplace=myntra&q=F2',auth=auth);assert r.status_code==200 and r.json()['results'][0]['order']=='O2',r.text
assert c.get('/api/search?q=F2',auth=auth).status_code==200
assert c.get('/api/table/orders?from_date=2026-05-02&to_date=2026-05-01',auth=auth).status_code==400
r=c.get('/api/export/orders'+base,auth=auth);assert r.status_code==200,r.text
w=load_workbook(BytesIO(r.content));rows=list(w.active.values);assert len(rows)==2,rows
status=rows[0].index('status')+1;assert w.active.cell(2,status).fill.fgColor.rgb.endswith('DCF4E4')
'''
 subprocess.run([sys.executable,'-c',code],env=dict(os.environ,DATABASE_URL='sqlite:///'+str(tmp_path/'r13.db'),ADMIN_USER='admin',ADMIN_PASSWORD='test-password-2026',DEMO_MODE='0'),check=True)
