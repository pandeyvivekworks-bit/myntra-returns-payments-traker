from datetime import date
from app.reconcile import reconcile
from app.importer import normalize, classify, dt
from app.payment_match import compare
A=date(2026,12,1)
def order(i='1',line='L1'):
    return normalize('orders',dict(order_release_id=i,order_line_id=line,created_on='2026-05-01',order_tracking_number='F'+i,delivered_on='2026-05-05'))
def elite(i='1',line='L1',utr='U',amt='100',day='2026-05-08'):
    return normalize('elites',dict(order_release_id=i,sub_order_number=line,payment_1_transaction_id=utr,payment_1_final_settlement=amt,payment_1_date=day))
def portal(i='1',line='L1',utr='U',amt='100',day='2026-05-08',comment='a'):
    return normalize('portal_payment',dict(order_release_id=i,order_line_id=line,neft_ref=utr,settled_amount=amt,payment_date=day,comments=comment))
def test_actual_header_mapping():
    assert classify(['neft_ref','settled_amount','order_release_id'])=='portal_payment'
    assert classify(['settlement_number','actual_transfer_amount','payment_date'])=='elites_settlement'
    assert classify(['deliver_to_seller_date','return_id','order_id','return_tracking_number'])=='return_delivery'
    assert dt('2026/05/04')=='2026-05-04'
def test_same_utr_different_orders_never_match():
    s=reconcile([order(),order('2','L2'),elite(),portal('2','L2')],A)
    rs={r['order']:r for r in s['payment_orders']}
    assert rs['1']['status']=='Myntra payment missing' and rs['2']['status']=='Elites payment missing'
def test_aggregate_fractional_paise_and_repeat_file():
    a=portal(amt='60.005',comment='a'); b=portal(amt='39.995',comment='b');
    s=reconcile([order(),elite(),a,a,b],A);r=s['payment_orders'][0]
    assert r['status']=='Payment matched' and r['myntra_amount']==100 and r['matched_net_amount']==100
    assert len(s['payment_transactions'])==1 and s['payment_transactions'][0]['portal_lines']==2
    assert s['orders'][0]['payment']!='Allocated & bank matched'
def test_amount_mismatch_and_debit_not_green():
    s=reconcile([order(),elite(amt='100'),portal(amt='99')],A);assert s['payment_orders'][0]['status']=='Payment amount mismatch'
    s=reconcile([order(),elite(amt='-100'),portal(amt='-100')],A);assert s['payment_orders'][0]['status']=='Debit / zero net matched';assert s['payment_transactions'][0]['status']=='Debit / zero net matched';assert s['deductions'][0]['deduction_amount']==-100
    s=reconcile([order(),portal(amt='-100')],A);assert s['deductions'][0]['deduction_amount']==-100

def test_unmatched_and_conflicting_identity():
    s=reconcile([order(),elite(),portal(line='WRONG'),portal('2','L2')],A)
    assert sum(r['status']=='Unlinked Myntra payment' for r in s['payment_orders'])==2
    assert not any(r['status']=='Payment matched' for r in s['payment_orders'])
def test_outside_payment_month():
    s=reconcile([order(),order('2','L2'),elite(day='2026-06-08'),portal('2','L2')],A)
    assert next(r for r in s['payment_orders'] if r['order']=='1')['status']=='Outside uploaded payment period'
def test_return_delivery_does_not_confirm_receipt():
    p=normalize('return_delivery',dict(order_id='1',order_line_id='L1',return_id='RET1',return_tracking_number='R1',forward_tracking_number_1='F1',return_created_date='2026-05-06',deliver_to_seller_date='2026-05-10',type='Return',status='Ret Delivered'))
    s=reconcile([order(),p],A);r=s['orders'][0];assert r['return_id']=='RET1' and r['return_awb']=='R1' and not r['return_received'];assert r['courier_return_date']=='2026-05-10' and s['claims'][0]['status']=='Expired'
def test_transfer_match_not_bank_credit():
    p=normalize('elites_settlement',dict(settlement_number='U',actual_transfer_amount='100',payment_date='2026-05-08'))
    s=reconcile([order(),elite(),portal(),p],A);r=s['settlements'][0];assert r['transfer_status']=='UTR total matched' and r['status']!='Bank matched'

def test_recover_previously_unparsed_and_api():
    import hashlib,os,subprocess,sys,tempfile
    code='''
from fastapi.testclient import TestClient
from sqlalchemy import insert,select,func
from app.main import app
from app.db import engine,imports,evidence,now
import hashlib
b=b'NEFT_Ref,Settled_Amount,order_release_id,order_line_id,Payment_Date\\nU1,100,O1,L1,2026-05-20\\n'
with engine.begin() as c:c.execute(insert(imports).values(scope='s',name='part.csv',digest=hashlib.sha256(b).hexdigest(),kind='other',rows=1,created=now(),data=b))
c=TestClient(app);auth=('admin','test-password-2026');hdr={'x-returnledger':'1'}
def upload(name,data):return c.post('/api/import',auth=auth,headers=hdr,files={'file':(name,data,'text/csv')},data={'scope':'s'}).json()
assert upload('part.csv',b)[0]['recovered']
assert upload('part.csv',b)[0]['status']=='duplicate'
assert upload('order.csv',b'order release id,order line id,order tracking number,created on,delivered on\\nO1,L1,F1,2026-05-01,2026-05-05\\n')[0]['status']=='saved'
assert upload('elite.csv',b'Order Release ID,Sub Order Number,Sent AWB,Return Is Received,Payment 1 Transaction ID,Payment 1 Final Settlement,Payment 1 Date\\nO1,L1,F1,No,U1,100,2026-05-20\\n')[0]['status']=='saved'
assert c.get('/api/page/payment_orders?scope=s').status_code==401
r=c.get('/api/page/payment_orders?scope=s&month=2026-05&status=Payment%20matched',auth=auth).json();assert r['table']['total']==1 and r['table']['rows'][0]['forward_awb']=='F1'
assert c.get('/api/page/payment_transactions?scope=s&month=2026-06',auth=auth).json()['table']['total']==0
assert c.get('/api/page/payment_transactions?scope=s&month=2026-05',auth=auth).json()['table']['total']==1
assert c.get('/api/dashboard-page?scope=s',auth=auth).json()['summary']['payment_counts']['Payment matched']==1
assert c.get('/api/export/payment_orders?scope=s&month=2026-05',auth=auth).content[:2]==b'PK'
'''
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([sys.executable,'-c',code],env=dict(os.environ,DATABASE_URL='sqlite:///'+tmp+'/test.db',ADMIN_USER='admin',ADMIN_PASSWORD='test-password-2026',DEMO_MODE='0'),check=True)
