"""Conservative, auditable three-way payout confirmation and source charge details."""
from collections import defaultdict
from decimal import Decimal
from app.payment_match import normalize_utr, precise, rupees

PORTAL_FIELDS=('customer_paid_amt','sale_total_customer_paid','taxable_amount','mrp','commission','shipping_fee','pick_and_pack_fee','fixed_fee','payment_gateway_fee','logistics_commission','igst_tcs','cgst_tcs','sgst_tcs','tds','igst_amount','cgst_amount','sgst_amount','seller_discount','platform_discount','total_discount','fwdadditionalcharges','rvsadditionalcharges','techenablement','airlogistics','royaltycharges','marketingcharges','marketingcontribution','commission_discount','nsv','net_sales_value')
ELITE_PART_FIELDS=('recovery','return_charge','compensation','forward_shipping','commission','tcs','tds')
MONTHLY_FIELDS=('invoice_amount','tax_amount','unit_amount','cost','forward_shipping_charge_excl_gst','forward_additional_charge','return_shipping_charge_excl_gst','return_additional_charge','seller_discount','platform_discount','collection_fee','mp_fix_fee','mp_commission','mp_refund_commission_excl_gst','mp_refund_commission_gst','mp_fees_tax','claim','compensation','recovery','total_tcs','tds','order_item_sett_amt','final_sett_amt','nsv','net_sales_value')

def source_amounts(row, fields, prefix=''):
    return {k:str(v) for k in fields if (v:=precise(row.get(prefix+k))) is not None}

def order_financials(core, portal, spf):
    # Snapshot fields are not summed across exports; keep one latest report per source.
    snapshots={}
    for p in core:
        if p.get('financial_fields'): snapshots[p['source']]=p['financial_fields']
    explicit_nsv={k:v.get('nsv',v.get('net_sales_value')) for k,v in snapshots.items() if 'nsv' in v or 'net_sales_value' in v}
    invoices=sorted({p['invoice_no'] for p in core if p.get('invoice_no')})
    order_values=[p['amount'] for p in core if p['source']=='orders' and p.get('amount') is not None]
    spf_rows=[dict(utr=p.get('utr',''),date=p.get('date',''),issue=p.get('issue',''),reported_amount=p['amount']/100 if p.get('amount') is not None else None,calculated=p['calculated']/100 if p.get('calculated') is not None else None) for p in spf]
    return dict(invoice_no=', '.join(invoices),order_value=order_values[-1]/100 if order_values else None,payment_refs=', '.join(sorted({p['payment_ref'] for p in portal if p.get('payment_ref')})),financial_sources=snapshots,explicit_nsv=explicit_nsv,claim_payments=spf_rows,claim_reported_amount=rupees(sum((Decimal(str(p['reported_amount'])) for p in spf_rows if p['reported_amount'] is not None),Decimal(0))) if spf_rows and all(p['reported_amount'] is not None for p in spf_rows) else None)

def bank_reconcile(settlements,banks,portal,orders,payout_alias=None):
    """Bank credit is checked once per payout, never multiplied by the number of items.
    Existing per-release match remains unchanged. Missing bank evidence is not non-payment.
    """
    eligible={}; by_utr={}
    for s in settlements:
        u=normalize_utr(s['utr']); by_utr[u]=s
        rows=banks.get(u,[]); refs={}; conflict=False
        for p in rows:
            # No stable transaction id: multiple rows cannot be disambiguated safely.
            ref=p.get('ref') or ('unreferenced',p.get('date'),p.get('amount'))
            if ref in refs and (refs[ref].get('amount'),refs[ref].get('date'))!=(p.get('amount'),p.get('date')):conflict=True
            refs[ref]=p
        if len(rows)>1 and any(not p.get('ref') for p in rows):conflict=True
        amounts=[p.get('amount') for p in refs.values()]
        total=sum(amounts)/100 if amounts and all(a is not None for a in amounts) else None
        platforms={p.get('platform') for p in portal.get(u,{}).values()}
        bank_platforms={p.get('platform') for p in rows}
        s['bank_amount']=total
        m=s.get('myntra_item_amount'); e=s.get('elites_transfer_amount')
        s['bank_difference']=rupees(Decimal(str(total))-Decimal(str(m))) if total is not None and m is not None else None
        allowed=not payout_alias or (s.get('elites_alias') or '').strip().casefold()==payout_alias.casefold()
        if not rows: status='Bank statement not supplied'
        elif conflict or total is None or any(not p.get('date') for p in rows):status='Bank evidence ambiguous'
        elif not allowed or len(platforms)!=1 or bank_platforms!=platforms:status='Bank payout ownership review'
        elif s.get('transfer_status')!='UTR total matched' or m is None or e is None:status='Myntra / Elites payout review'
        elif total<=0 or abs(Decimal(str(total))-Decimal(str(m)))>Decimal('.01') or abs(Decimal(str(total))-Decimal(str(e)))>Decimal('.01'):status='Bank amount mismatch'
        else:status='Bank payout confirmed';eligible[u]=s
        s['bank_status']=status;s['bank_credit_date']=max((p.get('date','') for p in refs.values()),default='')
    for r in orders:
        entries=r.get('payment_entries',[])
        for e in entries:
            u=normalize_utr(e['utr']); s=by_utr.get(u,{})
            e['bank_status']=s.get('bank_status','Bank statement not supplied');e['bank_credit_date']=s.get('bank_credit_date','')
        matched=r.get('payment_status') in ('Payment matched','Debit / zero net matched')
        if matched and entries and all(normalize_utr(e['utr']) in eligible for e in entries):
            r['bank_status']='Bank confirmed' if r.get('matched_net_amount',0)>0 else 'Bank reconciled debit / zero net'
            r['bank_credit_date']=max((e['bank_credit_date'] for e in entries),default='')
        elif any(e['bank_status']=='Bank payout confirmed' for e in entries):r['bank_status']='Partial bank coverage / item review'
        elif any(e['bank_status']=='Bank amount mismatch' for e in entries):r['bank_status']='Bank amount mismatch'
        elif any(e['bank_status'] not in ('Bank statement not supplied',) for e in entries):r['bank_status']='Bank reconciliation review'
        else:r['bank_status']='Bank statement not supplied'
        for p in r.get('claim_payments',[]):
            p['bank_status']='Payout bank confirmed; claim allocation review' if normalize_utr(p['utr']) in eligible else 'Claim credit not independently confirmed'
    return eligible
