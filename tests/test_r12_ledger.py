from datetime import date
from app.importer import normalize
from app.reconcile import reconcile
from app.pipeline import monthly_totals
A=date(2026,12,1)
def order(i):return normalize('orders',dict(order_release_id=i,order_line_id='L'+i,order_tracking_number='F'+i,created_on='2026-05-01',final_amount='1000',delivered_on='2026-05-05'))
def elite(i,amt='100',utr='U'):
 return normalize('elites',dict(order_release_id=i,sub_order_number='L'+i,invoice_no='INV'+i,payment_1_transaction_id=utr,payment_1_final_settlement=amt,payment_1_date='2026-05-20',payment_1_commission='10'))
def portal(i,amt='100',utr='U',comment='a'):
 return normalize('portal_payment',dict(order_release_id=i,order_line_id='L'+i,neft_ref=utr,settled_amount=amt,payment_date='2026-05-20',comments=comment,shipping_fee='12.345',payment_id='PAY'+i))
def transfer(amt='200',alias='MY_Twinslady',utr='U'):
 return normalize('elites_settlement',dict(settlement_number=utr,actual_transfer_amount=amt,payment_date='2026-05-20',alias=alias))
def bank(amt='200',ref='B1',utr='U'):
 return normalize('bank',dict(utr=utr,credit_amount=amt,credit_date='2026-05-21',bank_transaction_id=ref,marketplace='myntra'))
def fixture():return [order('1'),order('2'),elite('1'),elite('2'),portal('1','60',comment='a'),portal('1','40',comment='b'),portal('2'),transfer()]
def test_one_bank_credit_two_orders_and_split():
 s=reconcile(fixture()+[bank()],A,payout_alias='MY_Twinslady')
 assert {r['bank_status'] for r in s['orders']}=={'Bank confirmed'}
 assert s['settlements'][0]['bank_amount']==200 and s['settlements'][0]['bank_status']=='Bank payout confirmed'
 assert monthly_totals(s['settlements'])[0]['bank_confirmed']==200
 assert sum(r['matched_net_amount'] for r in s['orders'])==200
 r=next(r for r in s['orders'] if r['order']=='1');assert r['invoice_no']=='INV1' and r['order_value']==1000 and r['explicit_nsv']=={}
 assert r['payment_entries'][0]['myntra_parts'][0]['charges']['shipping_fee']=='12.345'
 assert r['payment_entries'][0]['elites_parts'][0]['charges']['commission']=='10'
def test_bank_optional_or_wrong_amount():
 s=reconcile(fixture(),A);assert all(r['payment_status']=='Payment matched' and r['bank_status']=='Bank statement not supplied' for r in s['orders'])
 s=reconcile(fixture()+[bank('199')],A);assert all(r['bank_status']=='Bank amount mismatch' for r in s['orders'])
def test_unmatched_item_not_confirmed_even_when_payout_matches():
 f=fixture();f.remove(next(p for p in f if p['source']=='elites' and p['ids']['release']=='2'))
 s=reconcile(f+[bank()],A);r=next(r for r in s['orders'] if r['order']=='2');assert r['bank_status']=='Partial bank coverage / item review'
def test_other_alias_cannot_confirm():
 f=fixture()[:-1]+[transfer(alias='OTHER'),bank()];s=reconcile(f,A,payout_alias='MY_Twinslady');assert not any(r['bank_status']=='Bank confirmed' for r in s['orders'])
def test_duplicate_and_conflicting_bank_reference():
 s=reconcile(fixture()+[bank(),bank()],A);assert s['settlements'][0]['bank_amount']==200
 s=reconcile(fixture()+[bank(),bank('201')],A);assert s['settlements'][0]['bank_status']=='Bank evidence ambiguous'
def test_claim_credit_not_inferred():
 spf=normalize('spf',dict(order_id='1',utr='U',utr_amount='20',final_spf_calculations='25',utr_date='2026-05-20',issue_category='NPR'))
 s=reconcile(fixture()+[bank(),spf],A);r=next(r for r in s['orders'] if r['order']=='1');assert r['claim_reported_amount']==20 and r['claim_payments'][0]['bank_status']=='Payout bank confirmed; claim allocation review'
def test_multiple_utrs_require_all_bank_credits():
 e=normalize('elites',dict(order_release_id='1',sub_order_number='L1',payment_1_transaction_id='U',payment_1_final_settlement='60',payment_1_date='2026-05-20',payment_2_transaction_id='V',payment_2_final_settlement='40',payment_2_date='2026-06-20'))
 f=[order('1'),e,portal('1','60'),portal('1','40','V'),transfer('60'),transfer('40',utr='V'),bank('60')]
 assert reconcile(f,A)['orders'][0]['bank_status']=='Partial bank coverage / item review'
 assert reconcile(f+[bank('40','B2','V')],A)['orders'][0]['bank_status']=='Bank confirmed'

def test_backfill_dry_run_apply_idempotent(monkeypatch,tmp_path):
 import hashlib,json
 from sqlalchemy import create_engine,insert,select
 from app.db import meta,imports,evidence
 from app import ledger_backfill
 db=create_engine('sqlite:///'+str(tmp_path/'r12.db'));meta.create_all(db);monkeypatch.setattr(ledger_backfill,'engine',db)
 raw={'order_release_id':'1','order_line_id':'L1','neft_ref':'U','settled_amount':'100','payment_date':'2026-05-20','shipping_fee':'10'}
 b=(','.join(raw)+'\n'+','.join(raw.values())+'\n').encode();old=normalize('portal_payment',raw);old.pop('financial_fields')
 with db.begin() as c:
  fid=c.execute(insert(imports).values(scope='s',name='p.csv',digest=hashlib.sha256(b).hexdigest(),kind='portal_payment',data=b)).inserted_primary_key[0]
  c.execute(insert(evidence).values(scope='s',import_id=fid,row_no=1,kind='portal_payment',payload=json.dumps(old)))
 assert ledger_backfill.backfill('s')['financial_fields']==1
 with db.connect() as c:assert 'financial_fields' not in json.loads(c.execute(select(evidence.c.payload)).scalar_one())
 assert ledger_backfill.backfill('s',True)['financial_fields']==1
 assert ledger_backfill.backfill('s')=={}

def test_bank_upload_api_optional_and_filter():
 import tempfile,os,subprocess,sys
 code='''
from fastapi.testclient import TestClient
from app.main import app
c=TestClient(app);auth=('admin','test-password-2026');hdr={'x-returnledger':'1'}
def upload(name,text):
 r=c.post('/api/import',auth=auth,headers=hdr,files={'file':(name,text.encode(),'text/csv')},data={'scope':'seller-27670'});assert r.status_code==200,r.text;assert r.json()[0]['status']=='saved',r.text
upload('order.csv','order release id,order line id,order tracking number,created on,delivered on,final amount\\nO1,L1,F1,2026-05-01,2026-05-05,150\\n')
upload('elite.csv','Order Release ID,Sub Order Number,Sent AWB,Return Is Received,Payment 1 Transaction ID,Payment 1 Final Settlement,Payment 1 Date,Invoice No\\nO1,L1,F1,No,U1,100,2026-05-20,INV1\\n')
upload('portal.csv','NEFT_Ref,Settled_Amount,order_release_id,order_line_id,Payment_Date,Commission\\nU1,100,O1,L1,2026-05-20,5\\n')
upload('payout.csv','Settlement Number,Actual Transfer Amount,Payment Date,Alias,Marketplace\\nU1,100,2026-05-20,MY_Twinslady,Myntra\\n')
assert c.get('/api/table/payment_orders?scope=seller-27670',auth=auth).json()['rows'][0]['bank_status']=='Bank statement not supplied'
upload('bank.csv','UTR,Credit Amount,Credit Date,Bank Transaction ID,Marketplace\\nU1,100,2026-05-21,B1,Myntra\\n')
r=c.get('/api/page/payment_orders?scope=seller-27670&marketplace=myntra&status=Bank%20confirmed',auth=auth).json();assert r['table']['total']==1 and r['table']['rows'][0]['invoice_no']=='INV1'
k=r['table']['rows'][0]['key'];d=c.get('/api/order/'+k+'?scope=seller-27670&marketplace=myntra',auth=auth).json();assert d['order']['payment_entries'][0]['myntra_parts'][0]['charges']['commission']=='5'
assert c.get('/api/page/settlements?scope=seller-27670&marketplace=myntra',auth=auth).json()['insights']['monthly_totals'][0]['bank_confirmed']==100
assert c.get('/api/export/payment_orders?scope=seller-27670&marketplace=myntra&status=Bank%20confirmed',auth=auth).content[:2]==b'PK'
'''
 with tempfile.TemporaryDirectory() as tmp:subprocess.run([sys.executable,'-c',code],env=dict(os.environ,DATABASE_URL='sqlite:///'+tmp+'/test.db',ADMIN_USER='admin',ADMIN_PASSWORD='test-password-2026',DEMO_MODE='0'),check=True)
