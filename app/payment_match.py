"""Two-source per-release UTR reconciliation, not bank credit verification."""
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation

def normalize_utr(s):
    return str(s or '').strip().upper()

def precise(s):
    try:
        d=Decimal(str(s).replace(',','').strip())
        return d if d.is_finite() else None
    except (InvalidOperation,ValueError):return None

def rupees(d):
    return float(d.quantize(Decimal('.01'),rounding=ROUND_HALF_UP)) if d is not None else None

def compare(core, portal, order_status, identity_conflict=False, coverage_months=()):
    # Detailed Elites snapshots are authoritative per UTR; repeated exports are not additive.
    # A monthly row can be a net of multiple transactions, not a UTR allocation. Use it
    # as fallback only when it is the sole known software UTR and portal has one UTR.
    detailed={}; monthly={}; missing=False
    for p in core:
        if p.get('source') not in ('elites','monthly'):continue
        group=defaultdict(list)
        for t in p.get('transactions',[]):
            u=normalize_utr(t.get('utr'))
            if not u:missing=True;continue
            if t.get('amount') is not None:group[u].append(t)
        target=detailed if p['source']=='elites' else monthly
        for u,ts in group.items():
            # one report snapshot per UTR; retain legitimate multiple slots within it
            target[u]=ts
    mp=defaultdict(list); bad=False
    for p in portal:
        u=normalize_utr(p.get('utr')); amt=precise(p.get('precise_amount'))
        if not u or amt is None:bad=True;continue
        mp[u].append((amt,p))
    sw=dict(detailed)
    if not sw and len(monthly)==1 and len(mp)<=1:sw.update(monthly)
    monthly_unallocated=bool(monthly and not detailed and len(mp)>1)
    entries=[]; matched_credit=Decimal(0); matched_debit=Decimal(0); portal_total=Decimal(0); elite_total=Decimal(0)
    for u in sorted(set(mp)|set(sw)):
        ps=mp.get(u,[]); es=sw.get(u,[])
        pa=sum((a for a,p in ps),Decimal(0)) if ps else None
        ea=sum((Decimal(t['amount'])/100 for t in es),Decimal(0)) if es else None
        if pa is not None:portal_total+=pa
        if ea is not None:elite_total+=ea
        diff=pa-ea if pa is not None and ea is not None else None
        # Portal has fractional paise, round the group total before comparing.
        equal=diff is not None and abs(Decimal(str(rupees(pa)))-Decimal(str(rupees(ea))))<=Decimal('.01')
        status=('UTR & amount matched' if pa>0 else 'Debit / zero net matched') if equal else 'Amount mismatch' if diff is not None else 'Myntra only' if ps else 'Elites only'
        ed=max((t.get('date','') for t in es),default='')
        if status=='Elites only' and ed and ed[:7] not in coverage_months:status='Outside uploaded payment period'
        if equal and pa>0:matched_credit+=pa
        if equal and pa<0:matched_debit+=pa
        entries.append(dict(utr=u,myntra_amount=rupees(pa),elites_amount=rupees(ea),difference=rupees(diff),status=status,myntra_date=max((p.get('date','') for a,p in ps),default=''),elites_date=max((t.get('date','') for t in es),default=''),portal_lines=len(ps),elites_slots=len(es),myntra_credit=rupees(sum((a for a,p in ps if a>0),Decimal(0))) if ps else None,myntra_debit=rupees(sum((a for a,p in ps if a<0),Decimal(0))) if ps else None,elites_credit=rupees(sum((Decimal(t['amount'])/100 for t in es if t['amount']>0),Decimal(0))) if es else None,elites_debit=rupees(sum((Decimal(t['amount'])/100 for t in es if t['amount']<0),Decimal(0))) if es else None,myntra_parts=[dict(amount=rupees(a),source_precision=str(a),date=p.get('date',''),type=p.get('payment_type',''),payment_ref=p.get('payment_ref',''),invoice_no=p.get('invoice_no',''),charges=p.get('financial_fields',{})) for a,p in ps],elites_parts=[dict(amount=rupees(Decimal(t['amount'])/100),date=t.get('date',''),slot=t.get('slot'),status=t.get('status',''),charges=t.get('charges',{})) for t in es],elites_source='Elites detail' if u in detailed else 'Monthly fallback' if es else ''))
    matches=sum(e['status'] in ('UTR & amount matched','Debit / zero net matched') for e in entries)
    all_match=bool(entries) and matches==len(entries) and not (missing or bad or identity_conflict or monthly_unallocated)
    net=matched_credit+matched_debit
    if identity_conflict or bad or monthly_unallocated or missing:status='Payment review required'
    elif all_match:status='Payment matched' if net>0 else 'Debit / zero net matched'
    elif matches:status='Partial payment match'
    elif any(e['status']=='Amount mismatch' for e in entries):status='Payment amount mismatch'
    elif mp and not sw:status='Elites payment missing'
    elif sw and not mp:status='Outside uploaded payment period' if all(e['status']=='Outside uploaded payment period' for e in entries) else 'Myntra payment missing'
    elif entries:status='UTR not matched'
    elif order_status=='Cancelled':status='Cancelled - payment review'
    else:status='No payment evidence'
    return dict(payment_status=status,myntra_utr=', '.join(sorted(mp)),elites_utr=', '.join(sorted(sw)),matched_utr=', '.join(e['utr'] for e in entries if e['status'] in ('UTR & amount matched','Debit / zero net matched')),myntra_amount=rupees(portal_total) if mp else None,elites_amount=rupees(elite_total) if sw else None,matched_credit_amount=rupees(matched_credit),matched_debit_amount=rupees(matched_debit),matched_net_amount=rupees(net),payment_difference=rupees(portal_total-elite_total) if mp and sw else None,payment_entries=entries,payment_match_count=matches,payment_date=max((max(e['myntra_date'],e['elites_date']) for e in entries),default=''),payment_note='Reports matched only; bank credit not independently verified. Missing evidence is not proof of unpaid status.'+(' Multiple or incomplete payment identities; verify source.' if identity_conflict or missing or bad or monthly_unallocated else ''))
