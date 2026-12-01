"""Seller-readable order lifecycle and payment-period totals (not bank confirmation)."""
from decimal import Decimal
from collections import defaultdict
from statistics import median
from datetime import timedelta
from app.journey import valid, duration

RECO_LABELS={'Success-Paid':'Delivered / paid in Elites','Returned-Rtn-Received-Good':'Customer return received · good','Returned-Rto-Received-Good':'RTO received · good','PreInvoice-Cancelled':'Cancelled before invoice','PostInvoice-Cancelled-Received-Good':'Cancelled after invoice · received good','Returned-Rtn-NotReceived':'Customer return not received','PostInvoice-Cancelled-NotReceived':'Cancelled after invoice · not received','Returned-Rto-NotReceived':'RTO not received','Manifested-Cancelled-NotReceived':'Manifested cancellation · not received','Returned-Rtn-Received-Bad-ClaimNotReceived':'Return received damaged · claim not received'}
def enrich_order(r,asof):
    r['reco_label']=RECO_LABELS.get(r.get('reco_order_status'),r.get('reco_order_status') or 'Not available')
    paid=r.get('payment_status',''); st=r.get('status',''); claim=r.get('claim_status','')
    r['payment_age_days']=duration(r.get('delivery') or r.get('order_date'),r.get('payment_date'),asof)
    r['first_credit_date']=min((e.get('myntra_date') for e in r.get('payment_entries',[]) if e.get('status')=='UTR & amount matched' and e.get('myntra_date')),default='')
    r['tracking_age_days']=duration(r.get('order_date'),asof.isoformat(),asof)
    r['next_action']='Monitor order updates'
    if claim in ('Urgent','Claim window'):r['next_action']='Review claim evidence now'
    elif claim=='Expired':r['next_action']='Calculated deadline passed — verify historical policy; do not file blindly'
    elif claim in ('Policy review','Missing anchor'):r['next_action']='Verify claim dates / evidence'
    elif st in ('Return pending','RTO pending'):r['next_action']='Check return AWB and physical receipt'
    elif st=='In transit':r['next_action']='Check latest delivery report'
    elif st=='Ready to ship':r['next_action']='Check pickup POD'
    elif paid=='Outside uploaded payment period':r['next_action']='Upload payment report for later month'
    elif paid not in ('Payment matched','Debit / zero net matched','Cancelled - payment review'):r['next_action']='Review payment evidence / pending settlement'
    else:r['next_action']='Monitor later deductions / returns'
    return r

def payment_benchmarks(orders,asof):
    groups=defaultdict(list)
    for r in orders:
        if r.get('payment_status')!='Payment matched' or r.get('journey_review'):continue
        n=duration(r.get('delivery'),r.get('first_credit_date'),asof)
        if n is not None:groups[r.get('platform','')].append(n)
    return {k:(int(median(v)+0.5),len(v)) for k,v in groups.items() if len(v)>=5}

def payment_estimate(r,stats,asof):
    start=valid(r.get('delivery'),asof); base=stats.get(r.get('platform',''))
    if not start or not base or r.get('first_credit_date') or r.get('status')!='Delivered' or r.get('journey_review'):return {}
    days,n=base; expected=start+timedelta(days=days)
    return dict(expected_payment=expected.isoformat(),payment_estimate_samples=n,payment_estimate_days=days,payment_estimate_overdue=max(0,(asof-expected).days))

def monthly_totals(settlements):
    def period(r,source):
        periods=r.get(source+'_periods')
        if periods is not None:return periods[0] if len(periods)==1 else ''
        return (r.get(source+'_transfer_date') or r.get('date') or '')[:7]
    months=sorted({period(r,source) for r in settlements for source,field in [('myntra','myntra_item_amount'),('elites','elites_transfer_amount')] if r.get(field) is not None}-{''},reverse=True)
    out=[]
    for month in months:
        mp=[r for r in settlements if r.get('myntra_item_amount') is not None and period(r,'myntra')==month]
        el=[r for r in settlements if r.get('elites_transfer_amount') is not None and period(r,'elites')==month]
        def total(field,rows):
            vals=[Decimal(str(r[field])) for r in rows if r.get(field) is not None]
            return float(sum(vals)) if vals else None
        matched=[r for r in mp if r.get('transfer_status')=='UTR total matched' and period(r,'elites')==month]
        aliases=[]
        for alias in sorted({r.get('elites_alias') or 'Unspecified alias' for r in el}):
            ar=[r for r in el if (r.get('elites_alias') or 'Unspecified alias')==alias]
            am=[r for r in ar if r.get('transfer_status')=='UTR total matched' and period(r,'myntra')==month]
            aliases.append(dict(alias=alias,elites=total('elites_transfer_amount',ar),matched=total('elites_transfer_amount',am),utrs=len(ar),matched_utrs=len(am)))
        out.append(dict(month=month,myntra=total('myntra_item_amount',mp),elites=total('elites_transfer_amount',el),matched_myntra=total('myntra_item_amount',matched),matched_elites=total('elites_transfer_amount',matched),aliases=aliases,matched_utrs=len(matched),myntra_utrs=len(mp),elites_utrs=len(el),bank_confirmed=total('bank_amount',[r for r in matched if r.get('bank_status')=='Bank payout confirmed']),bank_confirmed_utrs=sum(r.get('bank_status')=='Bank payout confirmed' for r in matched),elites_without_myntra=total('elites_transfer_amount',[r for r in el if r.get('transfer_status')=='Myntra detail missing'])))
    return out

# Current workspace is dedicated to TWINS. Other workspace mappings can be added
# explicitly later; do not infer the seller from a shared UTR or brand name.
WORKSPACE_PAYOUT_ALIAS = {'seller-27670': 'MY_Twinslady'}
def scope_settlements(rows, scope):
    alias=WORKSPACE_PAYOUT_ALIAS.get(scope)
    if scope.startswith('archive-seller-27670-'):alias=WORKSPACE_PAYOUT_ALIAS['seller-27670']
    if not alias:return rows
    return [r for r in rows if (r.get('elites_alias') or '').strip().casefold()==alias.casefold()]
