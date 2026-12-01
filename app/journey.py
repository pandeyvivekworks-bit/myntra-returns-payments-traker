"""Evidence-only shipment dates, historical estimates and deadline alerts."""
from datetime import date, timedelta
from statistics import median
from collections import defaultdict

BAD={'1970-01-01','1900-01-01','1899-12-30','0001-01-01'}
def valid(v, asof):
    try:
        d=date.fromisoformat(v)
        return d if v not in BAD and d<=asof else None
    except (ValueError,TypeError): return None

def duration(a,b,asof):
    a,b=valid(a,asof),valid(b,asof)
    return (b-a).days if a and b and b>=a else None

STAGES=[('order_date','Order created'),('pickup','Pickup recorded'),('forward_inscan','Forward in-scan (location unverified)'),('forward_hub','Forward hub arrival'),('delivery','Customer delivered'),('return_created','Return / RTO created'),('return_hub','Return hub arrival'),('courier_return_date','Courier return delivery'),('return_pod_date','Return POD listed (not receipt proof)'),('return_received','Seller receipt recorded')]

def journey_row(row):
    if row.get('return_type')=='RTO' and row.get('rto_created'):
        return dict(row,return_created=row['rto_created'])
    return row

def timing(row, asof):
    row=journey_row(row)
    return {k:None if row.get('journey_review') else duration(row.get(a),row.get(b),asof) for k,a,b in [('order_to_pickup','order_date','pickup'),('pickup_to_hub','pickup','forward_hub'),('hub_to_customer','forward_hub','delivery'),('pickup_to_customer','pickup','delivery'),('order_to_customer','order_date','delivery'),('customer_to_return','delivery','return_created'),('return_to_courier_delivery','return_created','courier_return_date'),('courier_to_seller','courier_return_date','return_received'),('return_to_hub','return_created','return_hub'),('hub_to_seller','return_hub','return_received'),('return_to_seller','return_created','return_received'),('order_to_seller','order_date','return_received')]}

def benchmarks(rows,asof):
    groups=defaultdict(list)
    for r in rows:
        r=journey_row(r)
        if r.get('journey_review'):continue
        for phase,a,b,typ in [('forward','pickup','delivery',''),('return','return_created','return_received',r.get('return_type',''))]:
            if phase=='return' and typ not in ('RTO','Customer return'):continue
            n=duration(r.get(a),r.get(b),asof)
            if n is not None:groups[(r.get('platform',''),phase,typ)].append(n)
    return {k:{'samples':len(v),'days':int(median(v)+0.5) if len(v)>=5 else None} for k,v in groups.items()}

def journey(row,stats,asof):
    row=journey_row(row)
    stages=[{'field':k,'label':label,'date':row.get(k) if valid(row.get(k),asof) else ''} for k,label in STAGES]
    estimates=[]
    for phase,a,b,typ in [('forward','pickup','delivery',''),('return','return_created','return_received',row.get('return_type',''))]:
        if row.get(b) or row.get('journey_review'):continue
        if phase=='forward' and row.get('status')!='In transit':continue
        if phase=='return' and row.get('status') not in ('RTO pending','Return pending'):continue
        start=valid(row.get(a),asof); base=stats.get((row.get('platform',''),phase,typ),{})
        days=base.get('days'); expected=(start+timedelta(days=days)).isoformat() if start and days is not None else ''
        estimates.append({'phase':phase,'expected':expected,'samples':base.get('samples',0),'typical_days':days,'overdue_days':max(0,(asof-date.fromisoformat(expected)).days) if expected else None})
    return {'stages':stages,'durations':timing(row,asof),'estimates':estimates,'review':row.get('journey_review','')}

def alerts(rows,asof):
    out=[]
    def add(r,status,deadline,days,action):
        out.append(dict(r,claim_status=r.get('status'),status=status,alert_date=deadline,alert_days=days,alert_action=action))
    for r in rows:
        if r.get('workflow','Open')!='Open' or r.get('ticket'):continue
        st=r.get('status'); left=r.get('days_left'); opens=r.get('opens_in')
        if st in ('Claim window','Urgent','Expired','Missing anchor','Policy review'):
            add(r,{'Claim window':'Review for filing','Urgent':'Deadline near','Expired':'Filing deadline passed','Missing anchor':'Missing creation date','Policy review':'Policy / evidence review'}[st],r.get('deadline',''),left,'Verify policy, actual receipt and VMS before filing. Do not file twice.')
        elif st=='Waiting' and opens is not None and 0<=opens<=7:
            add(r,'Opening soon',r.get('opens',''),opens,'Prepare evidence; filing window not yet open.')
        watch=r.get('delivery_dispute_watch')
        if watch:
            try: n=(date.fromisoformat(watch)-asof).days
            except (TypeError,ValueError):continue
            add(r,'Delivery dispute review' if n>=0 else 'Delivery dispute watch passed',watch,n,'Check physical receipt, OTC/OBD and applicable 7-day dispute rule now; NPR clock is separate.')
    rank={'Deadline near':0,'Delivery dispute review':0,'Review for filing':1,'Missing creation date':2,'Policy / evidence review':2,'Opening soon':3,'Filing deadline passed':4,'Delivery dispute watch passed':4}
    return sorted(out,key=lambda r:(rank.get(r['status'],9),r['alert_days'] is None,r['alert_days'] or 0,r.get('order','')))

def match_counts(s):
    return {'orders':len(s['orders']),'pickup_matches':sum(r['type']=='pickup' and bool(r['key']) for r in s['pod']),'return_matches':sum(r['type']=='return' and bool(r['key']) for r in s['pod']),'receipt_records':sum(bool(r.get('return_received')) for r in s['orders']),'unmatched':sum(r['status']=='Unmatched AWB' for r in s['pod']),'ambiguous':sum(r['status']=='Ambiguous AWB - review' for r in s['pod']),'claims':len(s['claims'])}
