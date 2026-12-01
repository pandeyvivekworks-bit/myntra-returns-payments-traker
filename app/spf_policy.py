"""Myntra SPF v5.1 (effective 2026-09-16). Standard seller, non-self-ship.
A clock is not a determination of eligibility. Missing facts stay visible.
"""
from datetime import date, timedelta
VERSION='5.1'
EFFECTIVE='2026-09-16'
START,END=60,120

def clock(anchor, asof, start=START, end=END):
    if not anchor:return ('Missing anchor',None,None,'','')
    try:a=date.fromisoformat(anchor)
    except (ValueError,TypeError):return ('Missing anchor',None,None,'','')
    n=(asof-a).days; opens=a+timedelta(days=start); deadline=a+timedelta(days=end)
    return ('Waiting' if n<start else 'Expired' if n>end else 'Urgent' if n>=max(start,end-15 if end>7 else end-2) else 'Claim window',n,(deadline-asof).days,opens.isoformat(),deadline.isoformat())

def policy_fields(category, anchor, asof, *, receipt='', courier_date='', identity_review=False, receipt_flag=False, delivered_report=False, spf_count=0, model='', vms='', platform='myntra'):
    npr=category=='Undelivered shipment / NPR'; start,end=(60,120) if npr else (0,7)
    status,age,left,opens,deadline=clock(anchor,asof,start,end)
    if platform!='myntra' or ('self' in model.lower() and 'ship' in model.lower()):status,age,left,opens,deadline='Policy review',None,None,'',''
    notes=[]
    if platform!='myntra':notes.append('Myntra policy does not apply to this marketplace')
    if anchor and anchor<EFFECTIVE:notes.append('Event predates v5.1; verify applicable policy version')
    if not anchor:notes.append('Creation/delivery date missing; obtain source report immediately')
    if age is not None and age<0:notes.append('Future anchor date; verify source')
    if 'self' in model.lower() and 'ship' in model.lower():notes.append('Self-ship excluded from this policy')
    if identity_review:notes.append('Multiple shipment/return identifiers; verify item-level receipt')
    if receipt_flag and not receipt:notes.append('Receipt flag without date; verify physical receipt')
    if delivered_report and npr:notes.append('Courier reports delivery; reconcile physical count and OTC/OBD now; do not wait for day 60 if a delivery dispute applies')
    if spf_count:notes.append('Prior SPF compensation/report evidence exists; verify existing ticket before filing')
    if npr:notes.append('Forward QC video on VMS mandatory for NPR; verify actual footage')
    if npr and status=='Expired':notes.append('120-day filing limit passed; 150-day liquidation is not a claim extension')
    if not npr:notes.append('Check RTS delivery date, condition evidence, OTC/OBD and category requirements')
    return {'policy_clock':status,'policy_version':VERSION if platform=='myntra' else '', 'policy_category':category,'status':status,'age':age,'days_left':left,'opens':opens,'deadline':deadline,'opens_in':max(0,start-age) if age is not None else None,'liquidation_date':(date.fromisoformat(anchor)+timedelta(days=150)).isoformat() if npr and age is not None else '', 'policy_review':'; '.join(notes),'vms_status':vms,'courier_return_date':courier_date,'policy':'Myntra SPF v5.1 Annexure 1 item 8 (standard seller)' if npr else 'Myntra SPF v5.1 Annexure 1 items 2–7; confirm dispute category','eligibility':'Review required', 'delivery_dispute_watch':clock(courier_date,asof,0,7)[4] if npr and delivered_report and courier_date and platform=='myntra' else ''}
