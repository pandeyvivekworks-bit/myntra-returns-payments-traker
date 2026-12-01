from datetime import date
from app.journey import duration, benchmarks, journey, alerts, match_counts
from app.importer import normalize
from app.reconcile import reconcile
A=date(2026,12,1)

def test_actual_source_dates_and_unknown_hub():
    p=normalize('orders',{'order_release_id':'1','created_on':'2026-11-01','fmpu_date':'2026-11-02','inscanned_on':'2026-11-03','delivered_on':'2026-11-05'})
    r=reconcile([p],A)['orders'][0];j=journey(r,{},A)
    assert r['forward_inscan']=='2026-11-03' and not r['forward_hub']
    assert j['durations']['order_to_customer']==4 and j['durations']['pickup_to_hub'] is None

def test_explicit_hub_and_invalid_date():
    p=normalize('orders',{'order_release_id':'1','created_on':'2026-11-01','fmpu_date':'2026-11-02','forward_hub_arrival_date':'2026-11-03','delivered_on':'2026-11-05'})
    j=journey(reconcile([p],A)['orders'][0],{},A)
    assert j['durations']['pickup_to_hub']==1 and j['durations']['hub_to_customer']==2
    assert duration('2026-11-03','2026-11-01',A) is None and duration('1970-01-01','2026-11-01',A) is None

def test_estimates_minimum_samples_and_scope_group():
    r={'platform':'myntra','status':'In transit','pickup':'2026-11-29'}
    completed=[{'platform':'myntra','pickup':'2026-11-01','delivery':'2026-11-05'}]*5
    assert not journey(r,benchmarks(completed[:4],A),A)['estimates'][0]['expected']
    assert journey(r,benchmarks(completed,A),A)['estimates'][0]['expected']=='2026-12-03'
    assert not journey(dict(r,platform='flipkart'),benchmarks(completed,A),A)['estimates'][0]['expected']
    assert not journey(dict(r,journey_review='ambiguous'),benchmarks(completed,A),A)['estimates']

def test_return_separate_from_rto():
    rows=[{'platform':'myntra','return_created':'2026-11-01','return_received':'2026-11-09','return_type':'RTO'}]*5
    stats=benchmarks(rows,A)
    r={'platform':'myntra','return_created':'2026-11-28','return_type':'Customer return','status':'Return pending'}
    assert not journey(r,stats,A)['estimates'][0]['expected']
    assert journey(dict(r,return_type='RTO',status='RTO pending'),stats,A)['estimates'][0]['expected']=='2026-12-06'

def test_alerts_separate_watch_and_existing_ticket():
    r={'order':'1','status':'Claim window','deadline':'2027-01-30','days_left':60,'delivery_dispute_watch':'2026-11-30'}
    a=alerts([r,dict(r,order='2',ticket='T1'),{'order':'3','status':'Waiting','opens_in':6,'opens':'2026-12-07'}],A)
    assert {x['status'] for x in a}=={'Review for filing','Opening soon','Delivery dispute watch passed'}
    assert all(x['order']!='2' for x in a)

def test_pod_matching_not_receipt():
    s={'orders':[{'return_received':''}], 'pod':[{'type':'return','key':'1','status':'Receipt verification pending'}], 'claims':[]}
    assert match_counts(s)['return_matches']==1 and match_counts(s)['receipt_records']==0

def test_api_r8():
    import os,tempfile,subprocess,sys
    code='''from fastapi.testclient import TestClient
from app.main import app
c=TestClient(app); a=('admin','synthetic-password-2026'); h={'x-returnledger':'1'}
assert c.get('/api/notifications').status_code==401
assert c.get('/api/notifications',auth=a).json()['total']==0
f=b'Order Release ID,Order Line ID,Order Tracking Number,Created On,FMPU Date,Inscanned On,Delivered On\\nRL8,L8,AWB8,2026-11-01,2026-11-02,2026-11-03,2026-11-05\\n'
assert c.post('/api/import',auth=a,headers=h,files={'file':('orders.csv',f)}).json()[0]['status']=='saved'
r=c.get('/api/table/journey',auth=a).json()['rows'][0]
assert r['pickup_to_customer']==3
j=c.get('/api/order/'+r['key'],auth=a).json()['journey'];assert j['durations']['order_to_customer']==4
assert c.get('/api/match-counts',auth=a).json()['orders']==1
assert c.get('/api/match-counts?scope=other',auth=a).json()['orders']==0
assert c.get('/api/table/alerts',auth=a).status_code==200
assert c.get('/api/export/journey',auth=a).status_code==200
'''
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([sys.executable,'-c',code],env=dict(os.environ,DATABASE_URL='sqlite:///'+tmp+'/test.db',ADMIN_USER='admin',ADMIN_PASSWORD='synthetic-password-2026',DEMO_MODE='0'),check=True)
