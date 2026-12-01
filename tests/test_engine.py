from datetime import date
from app.importer import normalize, classify, money
from app.reconcile import reconcile, claim_clock
from app.db import init

def p(kind, **r):return normalize(kind,r)
def test_claim_boundaries():
 a='2026-01-01'
 assert claim_clock(a,date(2026,3,1))[0]=='Waiting'
 assert claim_clock(a,date(2026,3,2))[0]=='Claim window'
 assert claim_clock(a,date(2026,5,1))[0]=='Urgent'
 assert claim_clock(a,date(2026,5,2))[0]=='Expired'
def test_matching_and_cohort():
 rows=[p('orders',order_release_id='R1',order_line_id='L1',seller_order_id='S1',created_on='2026-01-01',order_tracking_number='A1'),p('returns',order_id='R1',seller_order_id='S1',order_line_id='L1',forward_tracking_number='A1',return_tracking_number='B1',return_id='X1',type='Return',status='Ret Delivered',return_created_date='2026-02-01'),p('pod',awb='B1',pod_type='return',pod_date='2026-03-01',pod_reference='P1')]
 s=reconcile(rows,date(2026,4,10));assert len(s['orders'])==1;assert s['orders'][0]['status']=='Return received';assert s['orders'][0]['order_date']=='2026-01-01';assert not s['claims'];assert s['daily'][0]['returned']==1

def test_utr_alone_not_paid():
 rows=[p('orders',order_release_id='R1',order_line_id='L1',created_on='2026-01-01'),p('settlements',utr='U1',settlement_amount='100',settlement_date='2026-01-04',invoice_ref='I1'),p('elites',order_release_id='R1',sub_order_number='L1',payment_1_transaction_id='U1',payment_1_final_settlement='100')]
 s=reconcile(rows,date(2026,4,10));assert s['orders'][0]['payment']=='UTR in settlement';assert s['settlements'][0]['status']=='Bank evidence missing'
 rows.append(p('bank',utr='U1',credit_amount='100',credit_date='2026-01-05',bank_transaction_id='BANK1'));s=reconcile(rows,date(2026,4,10));assert s['orders'][0]['payment']=='Bank UTR matched; allocation pending'
 rows.append(p('allocation',order_id='R1',utr='U1',net_amount='100',allocation_id='AL1'));s=reconcile(rows,date(2026,4,10));assert s['orders'][0]['payment']=='Allocated & bank matched'

def test_ambiguous_awb():
 rows=[p('orders',order_release_id='R1',order_line_id='L1',order_tracking_number='AWB'),p('orders',order_release_id='R2',order_line_id='L2',order_tracking_number='AWB'),p('pod',awb='AWB',pod_type='pickup',pod_date='2026-01-01')]
 s=reconcile(rows,date(2026,4,10));assert len(s['orders'])==2;assert len(s['pod'])==0;assert len(s['exceptions'])==1

def test_return_snapshots_not_double_counted():
 a=p('returns',order_id='R1',seller_order_id='S1',return_id='RET1',type='RTO',order_rto_date='2026-01-01');s=reconcile([a,dict(a)],date(2026,4,10));assert len(s['orders'])==1;assert len(s['claims'])==1

def test_money():assert money('1,234.56')==123456

def test_platform_separation():
 a=p('ready',marketplace='Myntra',order_release_id='1',order_item_id='2');b=p('ready',marketplace='Flipkart',order_release_id='1',order_item_id='2');assert len(reconcile([a,b],date(2026,4,10))['orders'])==2


def test_claim_awbs_are_separate_and_missing_is_not_substituted():
 rows=[p('orders',order_release_id='R1',order_tracking_number='000F1'),p('returns',order_id='R1',return_tracking_number='000B1',type='Return',return_created_date='2026-01-01'),p('returns',order_id='R2',forward_tracking_number='F2',type='RTO',return_created_date='2026-01-01'),p('returns',order_id='R3',return_tracking_number='B3',type='Return',return_created_date='2026-01-01')]
 cs={r['order']:r for r in reconcile(rows,date(2026,4,10))['claims']}
 assert cs['R1']['forward_awb']=='000F1' and cs['R1']['return_awb']=='000B1'
 assert cs['R2']['forward_awb']=='F2' and cs['R2']['return_awb']==''
 assert cs['R3']['forward_awb']=='' and cs['R3']['return_awb']=='B3'
 rows.append(p('returns',order_id='R1',return_tracking_number='B2',type='Return',return_created_date='2026-01-01'))
 cs={r['order']:r for r in reconcile(rows,date(2026,4,10))['claims']}
 assert cs['R1']['return_awb']=='000B1, B2' and cs['R1']['awb_review']


def test_negative_payment_survives_positive_net_and_repeated_snapshots():
 a=p('elites',order_release_id='R1',sub_order_number='L1',order_date='2026-01-01',sent_awb='F',return_awb='B',return_type='customer_return',payment_1_transaction_id='U1',payment_1_final_settlement='600',payment_2_transaction_id='U2',payment_2_final_settlement='-450',payment_2_date='2026-02-01')
 b=p('elites',order_release_id='R1',sub_order_number='L1',payment_1_transaction_id='U2',payment_1_final_settlement='-450',payment_1_date='2026-02-01')
 ret=p('returns',order_id='R1',return_id='RT1',return_tracking_number='B',type='Return',return_created_date='2026-02-01')
 s=reconcile([a,b,a,ret],date(2026,4,10));d=s['deductions'][0];assert d['deduction_amount']==-450 and d['deduction_count']==1;assert s['orders'][0]['software_amount']==150;assert d['status']=='Missing return / loss - claim review';assert s['claims'][0]['deduction_amount']==-450 and s['daily'][0]['deducted_orders']==1
 pod=p('pod',awb='B',pod_type='return',pod_date='2026-04-11');s=reconcile([a,b,a,ret,pod],date(2026,4,12));assert s['deductions'][0]['status']=='No missing-return claim' and not s['claims']


def test_negative_history_and_no_return_evidence():
 a=p('elites',order_release_id='R1',payment_1_transaction_id='U1',payment_1_final_settlement='-123')
 b=p('elites',order_release_id='R1',payment_1_transaction_id='U2',payment_1_final_settlement='500')
 s=reconcile([a,b],date(2026,4,10));assert s['deductions'][0]['deduction_amount']==-123;assert s['deductions'][0]['status']=='Review deduction - no return evidence';assert not s['claims']


def test_negative_allocation_overlap_and_missing_utr():
 a=p('elites',order_release_id='R1',payment_1_transaction_id='U1',payment_1_final_settlement='-123')
 b=p('allocation',order_id='R1',utr='U1',net_amount='-123',allocation_id='A1')
 c=p('allocation',order_id='R1',utr='U2',net_amount='-50',allocation_id='A2')
 s=reconcile([a,b,c],date(2026,4,10));assert s['deductions'][0]['deduction_amount']==-173
 b['amount']=-12400;s=reconcile([a,b,c],date(2026,4,10));assert s['deductions'][0]['deduction_payment_review']=='Allocation mismatch'
 no=p('elites',order_release_id='R2',payment_1_final_settlement='-10');s=reconcile([no],date(2026,4,10));assert s['deductions'][0]['deduction_payment_review']=='Missing UTR'


def test_received_condition_and_ambiguous_return():
 a=p('elites',order_release_id='R1',return_awb='B',return_type='customer_return',return_is_received='Yes',return_received_date='2026-02-01',return_condition='Damaged',payment_1_transaction_id='U1',payment_1_final_settlement='-100')
 s=reconcile([a],date(2026,4,10));assert s['deductions'][0]['status']=='Review received condition' and s['claims'][0]['status']=='Expired' and s['claims'][0]['deadline']=='2026-02-08'
 b=p('returns',order_id='R1',return_tracking_number='B2',type='Return');s=reconcile([a,b],date(2026,4,10));assert s['deductions'][0]['status']=='Review multiple shipment / return IDs'

def test_r4_dates_and_pod_dedup():
 from app.reconcile import START, END
 assert (START,END)==(60,120)
 r=p('returns',order_id='R4',type='RTO',order_rto_date='2026-10-01',return_created_date='1970-01-01',return_tracking_number='REV4')
 s=reconcile([r],date(2026,11,30));c=s['claims'][0]
 assert c['return_created']=='2026-10-01' and c['return_age']==60 and c['opens_in']==0 and c['days_left']==60
 pod=p('pod',awb='REV4',pod_type='return',pod_date='2026-12-01',pod_reference='P4')
 s=reconcile([r,pod,dict(pod)],date(2026,12,2));assert len(s['pod'])==1 and len(s['orders'])==1 and not s['claims']
