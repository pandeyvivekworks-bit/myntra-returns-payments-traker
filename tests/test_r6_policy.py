from datetime import date
from app.importer import normalize
from app.reconcile import reconcile
from app.spf_policy import policy_fields

def p(kind,**kw):return normalize(kind,kw)
def test_npr_independent_of_debits_and_window():
 r=p('returns',order_id='A',type='RTO',order_rto_date='2026-10-01',forward_tracking_number='F1')
 s=reconcile([r],date(2026,12,1));c=s['claims'][0]
 assert c['status']=='Claim window' and c['deadline']=='2027-01-29' and c['days_left']==59 and c['age']==61
 assert c['deduction_amount'] is None and c['policy_category']=='Undelivered shipment / NPR'
 assert c['liquidation_date']=='2027-02-28' and 'VMS' in c['policy_review']
 assert reconcile([r],date(2027,1,30))['claims'][0]['status']=='Expired'

def test_cancel_pickup_and_lost():
 rows=[p('orders',order_release_id='A',cancelled_on='2026-10-01',fmpu_date='2026-09-30'),p('orders',order_release_id='B',cancelled_on='2026-10-01'),p('orders',order_release_id='C',lost_date='2026-10-02'),p('orders',order_release_id='D',order_status='Lost')]
 cs={r['order']:r for r in reconcile(rows,date(2026,12,1))['claims']}
 assert set(cs)=={'A','C','D'} and cs['A']['type']=='Cancelled after pickup' and cs['D']['status']=='Missing anchor'

def test_delivery_not_receipt_and_seven_day_watch():
 r=p('returns',order_id='A',type='Return',return_created_date='2026-11-01',status='Ret Delivered',return_tracking_number='B1')
 e=p('elites',order_release_id='A',return_delivered_date='2026-11-29',return_is_received='No')
 c=reconcile([r,e],date(2026,12,1))['claims'][0]
 assert c['status']=='Waiting' and c['delivery_dispute_watch']=='2026-12-06' and not c['return_received']
 e.update(return_received='2026-11-29',return_received_flag='Yes',return_condition='Damaged')
 c=reconcile([r,e],date(2026,12,1))['claims'][0]
 assert c['deadline']=='2026-12-06' and c['opens_in']==0 and c['days_left']==5 and c['policy_category']=='Received condition dispute'

def test_delayed_delivery_and_receipt_identity():
 r=p('returns',order_id='A',type='Return',return_created_date='2026-09-16',return_tracking_number='B1',return_id='X1')
 pod=p('pod',awb='B1',pod_type='return',pod_date='2027-01-15')
 c=reconcile([r,pod],date(2027,1,16))['claims'][0];assert c['policy_category']=='Delayed RTS / RTO delivery' and c['deadline']=='2027-01-22'
 r2=p('returns',order_id='A',type='Return',return_created_date='2026-09-16',return_tracking_number='B2',return_id='X2')
 c=reconcile([r,r2,pod],date(2027,1,16))['claims'][0];assert c['status']=='Policy review'

def test_scope_policy_and_prior_evidence():
 for kwargs in ({'platform':'flipkart'},{'model':'Self Ship'}):
  r=policy_fields('Undelivered shipment / NPR','2026-10-01',date(2026,12,1),**kwargs);assert r['status']=='Policy review' and not r['deadline']
 r=policy_fields('Undelivered shipment / NPR','2026-10-01',date(2026,12,1),spf_count=1);assert 'Prior SPF' in r['policy_review']

def test_saved_claim_history_and_ticket_protection():
 import subprocess,sys,os,tempfile
 code=r'''
from fastapi.testclient import TestClient
from app.main import app
c=TestClient(app); a=('admin','synthetic-password-2026');h={'x-returnledger':'1'}
def upload(n,b):return c.post('/api/import',auth=a,headers=h,files={'file':(n,b)}).json()
upload('returns.csv',b'Order ID,Return ID,Forward Tracking Number,Return Tracking Number,Return Created Date,Type\nR1,RET1,F1,B1,2026-10-01,Return\n')
r=c.get('/api/table/claims',auth=a).json()['rows'][0];url='/api/claim/'+r['case_key']
assert c.post(url,auth=a,headers=h,json={'status':'Filed','ticket':'T1'}).status_code==200
assert c.post(url,auth=a,headers=h,json={'status':'Filed','ticket':'T2'}).status_code==409
upload('receipt.csv',b'AWB,POD Type,POD Date\nB1,return,2026-11-30\n')
r=c.get('/api/table/claims',auth=a).json()['rows'][0];assert r['status']=='Return received / history' and r['ticket']=='T1'
assert c.post(url,auth=a,headers=h,json={'status':'Closed','ticket':'T1'}).status_code==200
assert c.get('/api/export/claims',auth=a).content[:2]==b'PK'
'''
 with tempfile.TemporaryDirectory() as tmp:subprocess.run([sys.executable,'-c',code],env=dict(os.environ,DATABASE_URL='sqlite:///'+tmp+'/test.db',ADMIN_PASSWORD='synthetic-password-2026',ADMIN_USER='admin',DEMO_MODE='0'),check=True)
