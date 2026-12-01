from datetime import date
from app.importer import normalize
from app.reconcile import reconcile
from app.pipeline import monthly_totals,payment_benchmarks,payment_estimate
from app.payment_match import compare
A=date(2026,12,1)
def test_reco_is_display_evidence_not_payment_proof():
 p=normalize('monthly',{'sub_order_no':'L','fwd_awb':'F','reco_order_status':'Success-Paid','order_date':'2026-05-01'})
 r=reconcile([p],A)['orders'][0]
 assert r['reco_label']=='Delivered / paid in Elites' and r['payment_status']=='No payment evidence'
def test_split_debits_and_cross_month():
 e=normalize('elites',{'order_release_id':'O','payment_1_transaction_id':'U','payment_1_final_settlement':'100','payment_1_date':'2026-05-01','payment_2_transaction_id':'U','payment_2_final_settlement':'-20','payment_2_date':'2026-05-01','payment_3_transaction_id':'J','payment_3_final_settlement':'50','payment_3_date':'2026-06-01'})
 a=normalize('portal_payment',{'neft_ref':'U','settled_amount':'100','payment_date':'2026-05-01'});b=normalize('portal_payment',{'neft_ref':'U','settled_amount':'-20','payment_date':'2026-05-01'})
 r=compare([e],[a,b],'Delivered',coverage_months=['2026-05']); assert r['payment_status']=='Partial payment match' and r['matched_net_amount']==80
 ent=next(x for x in r['payment_entries'] if x['utr']=='U');assert len(ent['myntra_parts'])==2 and len(ent['elites_parts'])==2 and ent['myntra_amount']==80
 assert compare([e],[],'Delivered')['payment_status']=='Outside uploaded payment period'
def test_period_totals_alias():
 rows=[dict(date='2026-05-01',myntra_item_amount=100,elites_transfer_amount=100,elites_alias='A',transfer_status='UTR total matched'),dict(date='2026-05-02',elites_transfer_amount=50,elites_alias='B',transfer_status='Myntra detail missing'),dict(date='',elites_transfer_amount=150)]
 r=monthly_totals(rows)[0];assert r['elites']==150 and r['matched_myntra']==100 and r['elites_without_myntra']==50 and len(r['aliases'])==2
 def no(x):return x.get('matched') is None
 assert no(r['aliases'][1])
def test_estimates_require_completed_history():
 r={'platform':'myntra','payment_status':'Payment matched','delivery':'2026-05-01','first_credit_date':'2026-05-08'}; pending={'platform':'myntra','status':'Delivered','delivery':'2026-06-01'}
 assert payment_estimate(pending,payment_benchmarks([r]*4,A),A)=={}
 assert payment_estimate(pending,payment_benchmarks([r]*5,A),A)['expected_payment']=='2026-06-08'

def test_twins_settlement_scope_excludes_other_alias_and_unknown():
 from app.pipeline import scope_settlements
 rows=[dict(elites_alias=a) for a in ('MY_Twinslady','MY_PREMNAD','MY_MFB-Moda','','MY_Twinslady, MY_PREMNAD')]
 assert scope_settlements(rows,'seller-27670')==rows[:1]
 assert scope_settlements(rows,'other')==rows
