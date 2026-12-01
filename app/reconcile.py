from collections import defaultdict, Counter
from datetime import date,timedelta
from functools import lru_cache
import hashlib,json,os,sys
from threading import RLock
from sqlalchemy import select,func
from app.db import engine,imports,evidence,claims
from app.payment_match import compare, normalize_utr
from app.pipeline import enrich_order, scope_settlements, WORKSPACE_PAYOUT_ALIAS
from app.ledger import order_financials, bank_reconcile
from app.marketplace import select_evidence
from app.spf_policy import clock as claim_clock, policy_fields, START, END
from zoneinfo import ZoneInfo
from datetime import datetime
STRONG=('release','line','seller'); CORE={'orders','ready','elites','monthly','returns','tax_sales','cancellation','return_delivery'}
def today():return datetime.now(ZoneInfo('Asia/Kolkata')).date()
def age(d,asof):return (asof-date.fromisoformat(d)).days if d else None
def clean_status(s):return str(s or '').lower().strip()
def key_for(p):
 i=p['ids']; return next(((k,i[k]) for k in STRONG if i.get(k)),None)
def compact_id(v):return hashlib.sha256(v.encode()).hexdigest()[:22]
DATE_FIELDS={'order_date','pickup','delivered','cancel','return_created','rto','lost','return_received','return_delivered','forward_inscan','forward_hub','return_hub'}
DATE_SENTINELS={'1970-01-01','1900-01-01','1899-12-30','0001-01-01'}
def present(p,field):
 v=p.get(field);return v not in ('',None) and not (field in DATE_FIELDS and v in DATE_SENTINELS)
def latest(rows,field,preferred=()):
 for k in preferred:
  for p in reversed(rows):
   if p['source']==k and present(p,field):return p[field]
 return next((p[field] for p in reversed(rows) if present(p,field)),'')
def reconcile(rows,asof,compact_details=False,payout_alias=None):
 groups={}; idx=defaultdict(set); exceptions=[]; rest=[]; scopes=set();
 def exc(p,msg):exceptions.append({'source':p['source'],'reason':msg,'ids':' | '.join(p['ids'].values()),'file_id':p.get('_import'),'row':p.get('_row'),'order':p['ids'].get('release',''),'forward_awb':p['ids'].get('fwd',''),'return_awb':p['ids'].get('reverse',''),'return_id':p.get('return_id','')})
 def add(key,p):
  g=groups.setdefault(key,[]);g.append(p)
  for k,v in p['ids'].items():
   if k in STRONG or k in ('fwd','reverse'):idx[(p['platform'],k,v)].add(key)
 def candidates(p,keys):
  return set().union(*(idx[(p['platform'],k,v)] for k,v in p['ids'].items() if k in keys))
 # Release ID is the verified Myntra shipment-level key. Never union different releases.
 seen=set(); unique=[]
 # Keep the last occurrence to preserve R3's latest-snapshot semantics.
 for p in reversed(rows):
  if p['source'] in CORE or p['source']=='pod':
   fingerprint=hashlib.sha256(json.dumps({k:v for k,v in p.items() if not k.startswith('_')},sort_keys=True,ensure_ascii=False).encode()).digest()
   if fingerprint in seen:continue
   seen.add(fingerprint)
  unique.append(p)
 for p in reversed(unique):
  if p['source'] in CORE and p['ids'].get('release'):
   add((p['platform'],'release',p['ids']['release']),p)
  else:rest.append(p)
 del seen,unique
 # Fallback keys are registered only if unambiguous. Different strong keys = exception.
 later=[]
 for p in rest:
  if p['source'] not in CORE:later.append(p);continue
  cand=candidates(p,('line','seller'))
  if not cand:cand=candidates(p,('fwd',))
  if len(cand)>1:exc(p,'Ambiguous order identity');continue
  if cand:
   key=next(iter(cand));existing=groups[key]
   # Do not attach if both known seller/line identity sets conflict. AWB alone may be shared.
   bad=any(p['ids'].get(k) and (old:={q['ids'][k] for q in existing if q['ids'].get(k)}) and p['ids'][k] not in old for k in ('line','seller'))
   if bad:exc(p,'Conflicting order identifiers');continue
  else:
   ident=key_for(p)
   if not ident:exc(p,'Missing durable order identifier');continue
   key=(p['platform'],*ident)
  add(key,p)
 # Check same release associated with multiple distinct line IDs (do not silently sum).
 for key,g in groups.items():
  for k in ('line','seller'):
   vals={p['ids'][k] for p in g if p['ids'].get(k)}
   if len(vals)>1:exc(g[0],f'Release has multiple {k} identifiers; review line-level allocation')
 all_portal=defaultdict(dict); portal_by_order=defaultdict(dict); unmatched_portal=defaultdict(dict); elites_transfers=defaultdict(list); payments=defaultdict(list); banks=defaultdict(list); allocations=defaultdict(dict); spf=defaultdict(dict); pod=[]; statewise=[]; unassigned=[]
 # Tracking-only attachments do not name a platform. Resolve AWBs across this seller workspace only.
 all_awbs=defaultdict(set)
 for (platform,role,awb),keys in idx.items():
  if role in ('fwd','reverse'):all_awbs[(role,awb.upper())].update(keys)
 pod_seen=set()
 def pod_candidates(p,role):
  awb=next(iter(p['ids'].values()),'').upper()
  if p.get('platform')=='unknown':return set(all_awbs[(role,awb)])
  return {k for k in all_awbs[(role,awb)] if k[0]==p['platform']}
 def known_rto(key):
  return any(p.get('rto') not in ('',None,*DATE_SENTINELS) or 'rto' in p.get('return_type','').lower() or 'courier' in p.get('return_type','').lower() for p in groups[key] if p['source'] in CORE)
 for p in later:
  kind=p['source']; utr=p.get('utr','')
  if kind=='elites_settlement':
   if utr:elites_transfers[normalize_utr(utr)].append(p)
   else:exc(p,'Missing Elites transfer UTR')
   continue
  if kind=='portal_payment':
   if utr:all_portal[normalize_utr(utr)][p['row_fingerprint']]=p
   release=p['ids'].get('release',''); key=(p['platform'],'release',release)
   # Prefer release; never attach on a shared UTR. A unique exact line can link a legacy order without release.
   cand={key} if release and key in groups else candidates(p,('line',))
   if len(cand)==1:
    k=next(iter(cand)); g=groups[k]
    conflict=(k[1]=='release' and release and k[2]!=release) or any(p['ids'].get(role) and (known:={x['ids'][role] for x in g if x['ids'].get(role)}) and p['ids'][role] not in known for role in ('line','seller'))
    if not conflict:
     fp=p['row_fingerprint']
     if fp not in portal_by_order[k]:portal_by_order[k][fp]=p;g.append(p)
     continue
   exc(p,'Myntra payment has no unique order match');unmatched_portal[(release,p['ids'].get('line',''),p['ids'].get('seller',''))][p['row_fingerprint']]=p;continue
  if kind in ('settlements','bank'):
   if not utr:exc(p,'Missing UTR; no automatic match');continue
   (payments if kind=='settlements' else banks)[normalize_utr(utr)].append(p);continue
  if kind=='statewise':statewise.append(p);continue
  if kind not in ('spf','pod','allocation'):continue
  if kind=='pod':
   typ=p.get('pod_type'); day=p.get('date'); awb=next(iter(p['ids'].values()),'')
   if typ not in ('pickup','return') or not day or not awb:exc(p,'Invalid POD type/date');continue
   tracking=bool(p.get('tracking_only')); rowkey=(typ,day,awb.upper(),p.get('platform'))
   if rowkey in pod_seen:continue
   pod_seen.add(rowkey)
   cand=pod_candidates(p,'reverse' if typ=='return' else 'fwd'); method='Return AWB' if typ=='return' else 'Forward AWB'
   # A return list can reuse the forward AWB for an RTO, but only if RTO evidence already exists.
   if typ=='return' and (tracking or p.get('allow_rto_forward')):
    forward=pod_candidates(p,'fwd')
    if cand and forward-cand:cand=cand|forward
    elif not cand and forward and any(known_rto(k) for k in forward):cand=forward;method='RTO forward AWB'
   key=next(iter(cand)) if len(cand)==1 else None
   if key:
    groups[key].append(p)
    status='Receipt verification pending' if tracking and typ=='return' else 'Pickup POD matched' if tracking else 'AWB matched'
   else:
    status='Ambiguous AWB - review' if cand else 'Unmatched AWB';exc(p,status)
   # Show unmatched original POD rows too, not just successful matches.
   if tracking or key:
    pod.append({'key':compact_id('|'.join(key)) if key else '', 'order':key[2] if key else '', 'platform':key[0] if key else p['platform'],'awb':awb,'type':typ,'date':day,'status':status,'match_method':method if key else '', 'ref':p.get('ref',''),'file_id':p.get('_import')})
   continue
  else:
   cand=candidates(p,STRONG)
   if not cand:cand=candidates(p,('fwd',))
  if len(cand)!=1:
   exc(p,'No unique order match');continue
  key=next(iter(cand));groups[key].append(p)
  if kind=='spf':spf[key][(p.get('utr'),p.get('issue'),p.get('date'),p.get('calculated'))]=p
  elif kind=='allocation':allocations[key][(utr,p.get('ref') or p.get('date'),p.get('amount'))]=p
 # Signed settlement lines keyed by invoice ref; conflicting duplicates block verification.
 settlements=[]; bank_verified=set(); portal_utrs=set(payments)
 for u in sorted(set(payments)|set(banks)):
  def dedup(items):
   d={}; conflict=False
   for p in items:
    k=p.get('ref') or (p.get('date'),p.get('category'),p.get('amount'),p.get('description'))
    if k in d and d[k].get('amount')!=p.get('amount'):conflict=True
    d[k]=p
   return list(d.values()),conflict
  ps,pc=dedup(payments[u]); bs,bc=dedup(banks[u]); expected=sum(p['amount'] or 0 for p in ps); credit=sum(p['amount'] or 0 for p in bs)
  # No UTR match by amount/date alone; actual bank data required.
  status='Review conflict' if pc or bc or any(p['amount'] is None for p in ps+bs) else 'Bank only' if not ps else 'Bank evidence missing' if not bs else 'Bank matched' if expected==credit and expected>0 else 'Amount mismatch'
  if status=='Bank matched':bank_verified.add(u)
  settlements.append({'utr':u,'date':max([p.get('date','') for p in ps+bs],default=''),'portal_amount':expected/100 if ps else None,'bank_amount':credit/100 if bs else None,'difference':(credit-expected)/100 if ps and bs else None,'status':status,'lines':len(ps)})
 coverage_months=sorted({p['date'][:7] for ps in all_portal.values() for p in ps.values() if p.get('date')}); order_rows=[]; claim_rows=[]; deduction_rows=[]; details={}; cohort=defaultdict(Counter); cities=Counter(); alloc_sums=defaultdict(int); monthly_checks=[]; provisional=[]
 for key,g in groups.items():
  g.sort(key=lambda p:p.get('_id',0)); core=[p for p in g if p['source'] in CORE]; ident={}
  for p in core:ident.update(p['ids'])
  # Keep forward and reverse evidence separate; never substitute one for the other.
  fwd_awbs=sorted({p['ids']['fwd'] for p in core if p['ids'].get('fwd')}); return_awbs=sorted({p['ids']['reverse'] for p in core if p['ids'].get('reverse')})
  claim_awbs={'forward_awb':', '.join(fwd_awbs),'return_awb':', '.join(return_awbs),'awb_review':'Multiple AWBs; verify source evidence' if len(fwd_awbs)>1 or len(return_awbs)>1 else ''}
  ref=compact_id('|'.join(key)); odate=latest(core,'order_date',('orders','elites','ready','returns','tax_sales','monthly')); alias=latest(core,'alias',('elites','ready','monthly')); brand=latest(core,'brand',('orders','elites','ready','returns')); city=latest(core,'city',('orders','elites','ready')); state=latest(core,'state',('orders','elites','ready','tax_sales'))
  pickup=latest(core,'pickup',('orders','elites','monthly','returns')); delivered=latest(core,'delivered',('orders','elites','monthly','returns')); cancel=latest(core,'cancel',('orders','elites','monthly','cancellation')); lost=latest(core,'lost'); rto=latest(core,'rto'); created=latest(core,'return_created',('returns','orders','return_delivery','monthly')); typ=latest(core,'return_type',('returns','elites','monthly')); recv=latest(core,'return_received',('elites','monthly')); rd=latest(core,'return_delivered',('return_delivery','elites','monthly')); rstatus=latest(core,'return_status',('returns',)); rawstatus=latest(core,'status',('orders','elites','monthly','ready','returns'))
  for p in g:
   if p['source']=='pod':
    if p.get('pod_type')=='pickup':pickup=pickup or p.get('date','')
    if p.get('pod_type')=='return' and not p.get('receipt_unverified'):recv=recv or p.get('date','')
  pickup_pod_date=max((p.get('date','') for p in g if p['source']=='pod' and p.get('pod_type')=='pickup'),default=''); return_pod_date=max((p.get('date','') for p in g if p['source']=='pod' and p.get('pod_type')=='return'),default='')
  isreturn=bool(typ or created or rto or recv or rstatus); isrto='rto' in typ.lower() or 'courier' in typ.lower() or bool(rto); reason='RTO' if isrto else 'Customer return' if isreturn else 'Lost shipment' if lost else ''
  status='Return received' if recv else 'RTO pending' if isrto else 'Return pending' if isreturn else 'Lost reported' if lost else 'Cancelled' if cancel or 'cancel' in rawstatus.lower() else 'Delivered' if delivered or rawstatus.lower()=='delivered' else 'In transit' if pickup or rawstatus.lower()=='shipped' else 'Ready to ship' if any(p['source']=='ready' for p in core) else 'Unconfirmed'
  # Track dispatched cancellations, lost shipments, and missing RTS/RTO independently of payments.
  cancel_in_transit=bool((cancel or 'cancel' in rawstatus.lower()) and pickup and not delivered and not recv)
  lost_reported=bool(lost or 'lost' in rawstatus.lower())
  if not isreturn and lost_reported:reason='Lost shipment';status='Lost reported'
  if not isreturn and not lost_reported and cancel_in_transit:reason='Cancelled after pickup'
  source_set=sorted({p['source'] for p in g}); anchor=(rto or created) if isrto else created if isreturn else lost if lost_reported else cancel if cancel_in_transit else ''
  # Never silently close a multiple-return case based on one receipt.
  return_ids={p['return_id'] for p in core if p.get('return_id')}
  receipt_flag=any(p.get('return_received_flag','').lower()=='yes' for p in core)
  condition=latest(core,'return_condition',('elites','monthly'))
  bad_condition=any(t in condition.lower().replace('_',' ') for t in ('damag','used','stain','wrong','fake','shortage','empty','partial','missing','defect','unsaleable','non sellable','non-sellable'))
  if recv and condition and not bad_condition and condition.lower() not in ('good','ok','sellable','fresh','pass','received'):exc(core[0],'Unclassified return condition; verify QC evidence')
  review_identity=bool(claim_awbs['awb_review'] or len(return_ids)>1 or any(len({p['ids'][k] for p in core if p['ids'].get(k)})>1 for k in ('line','seller')))
  claim=None; category=''; kind=''; claim_anchor=anchor
  if (isreturn or lost_reported or cancel_in_transit) and (not recv or review_identity):
   category='Undelivered shipment / NPR'
   if recv:kind='Receipt recorded for ambiguous return identity; verify each parcel'
   elif rd or rstatus.lower() in ('ret delivered','delivered'):kind='Courier says delivered / receipt unverified'
   elif receipt_flag:kind='Receipt flag present / date unverified'
   else:kind='Return not received' if isreturn else 'Lost shipment' if lost_reported else 'Cancelled after pickup / not received'
   if return_pod_date and not recv:kind+='; return POD listed, physical receipt unverified'
  elif recv and bad_condition:
   category='Received condition dispute';kind='Received condition: '+condition;claim_anchor=rd or recv
  elif recv and isreturn and anchor and (date.fromisoformat(rd or recv)-date.fromisoformat(anchor)).days>120:
   category='Delayed RTS / RTO delivery';kind='Return delivered after 120 days; check refusal and actual delivery date';claim_anchor=rd or recv
  if category:
   pf=policy_fields(category,claim_anchor,asof,receipt=recv,courier_date=rd,identity_review=review_identity,receipt_flag=receipt_flag,delivered_report=bool(rd or rstatus.lower() in ('ret delivered','delivered')),spf_count=len(spf[key]),model=latest(core,'model'),vms=latest(core,'forward_vms'),platform=key[0])
   if review_identity or (receipt_flag and not recv) or (recv and category=='Undelivered shipment / NPR'):pf['status']='Policy review'
   if category!='Undelivered shipment / NPR' and not rd:pf['policy_review']+='; using seller receipt date as estimate, verify actual RTS delivery date'
   claim_rows.append({'case_key':ref,'order':key[2],'order_date':odate,'type':reason,'reason':kind,'return_pod_date':return_pod_date,'anchor':claim_anchor,'alias':alias,**claim_awbs,'spf_evidence':len(spf[key]),**pf})
  if claim_rows and claim_rows[-1]['case_key']==ref:claim=claim_rows[-1]
  # Elites payment snapshots repeat across daily/monthly files. Take latest ELITES snapshot with transactions; do not add SPF twice.
  tx=[]
  for p in reversed(core):
   if p['source']=='elites' and p.get('transactions'):tx=p['transactions'];break
  if not tx:
   tx=next((p['transactions'] for p in reversed(core) if p.get('transactions')),[])
  tx=list({(t['utr'],t['date'],t['amount'],t.get('slot')):t for t in tx}.values()); al=list(allocations[key].values())
  # Deduction evidence is historical: later snapshots and positive payments must not hide a debit.
  # A repeated UTR/date/amount is one reported event, independent of slot and report.
  negative={}
  for p in core:
   for t in p.get('transactions',[]):
    if t['amount']<0:negative[(t.get('utr',''),t.get('date',''),t['amount'])]=t
  # Allocation and software evidence can describe the same debit. Prefer software for overlapping UTRs;
  # keep the separate allocation amount and mark differences for review rather than adding both.
  software_debits=list(negative.values()); software_utrs={t.get('utr','') for t in software_debits if t.get('utr')}
  allocation_debits=[t for t in al if t.get('amount') is not None and t['amount']<0]
  overlap=set(t.get('utr','') for t in allocation_debits)&software_utrs
  payment_conflict=any(sum(t['amount'] for t in software_debits if t.get('utr')==u)!=sum(t['amount'] for t in allocation_debits if t.get('utr')==u) for u in overlap)
  for t in allocation_debits:
   if t.get('utr','') not in software_utrs:negative.setdefault((t.get('utr',''),t.get('date',''),t['amount']),t)
  # Native Myntra debit rows are signed; preserve them even when software has no debit.
  # For a shared UTR, do not double-count; existing software/allocation history remains primary.
  from app.payment_match import precise, rupees
  from decimal import Decimal
  native_debits=defaultdict(list)
  for p in portal_by_order[key].values():
   n=precise(p.get('precise_amount'))
   if n is not None:native_debits[normalize_utr(p.get('utr'))].append((n,p))
  for u,items in native_debits.items():
   if not u:continue
   cents=int(Decimal(str(rupees(sum((a for a,p in items),Decimal(0)))))*100)
   existing=[t for t in negative.values() if normalize_utr(t.get('utr'))==u]
   if cents>=0:continue
   if not existing:
    day=max(p.get('date','') for a,p in items);negative[(u,day,cents)]={'utr':u,'date':day,'amount':cents,'source':'Myntra payment CSV'}
   elif abs(sum(t['amount'] for t in existing)-cents)>1:payment_conflict=True
  debits=list(negative.values()); debit_utrs=sorted({t['utr'] for t in debits if t.get('utr')})
  debit_amount=sum(t['amount'] for t in debits)/100 if debits else None
  action=''
  if debits:
   if review_identity:action='Review multiple shipment / return IDs'
   elif recv and bad_condition:action='Review received condition'
   elif recv:action='No missing-return claim'
   elif receipt_flag:action='Review receipt date missing'
   elif isreturn or lost_reported or cancel_in_transit:action='Missing return / loss - claim review'
   else:action='Review deduction - no return evidence'
   if payment_conflict:exc(core[0],'Negative payment allocation disagrees with software evidence')
  debit_fields={'deduction_amount':debit_amount,'deduction_count':len(debits),'deduction_utr':', '.join(debit_utrs),'deduction_date':max((t.get('date','') for t in debits),default=''),'deduction_action':action,'deduction_payment_review':'Allocation mismatch' if payment_conflict else 'Missing UTR' if any(not t.get('utr') for t in debits) else 'Reported debit; not bank verified' if debits else '', 'software_deduction_amount':sum(t['amount'] for t in software_debits)/100 if software_debits else None,'allocation_deduction_amount':sum(t['amount'] for t in allocation_debits)/100 if allocation_debits else None}
  if claim is not None:claim.update(debit_fields,return_received=recv,return_created=created or rto,return_age=age(created or rto,asof))
  ut=sorted({t['utr'] for t in tx+al if t.get('utr')}); portal=sorted(set(ut)&portal_utrs); bank=sorted(set(ut)&bank_verified)
  for p in al:
   if p.get('utr') and p.get('amount') is not None:alloc_sums[p['utr']]+=p['amount']
  payment='No transaction evidence' if not ut else 'UTR in settlement' if portal else 'Software UTR only'
  if bank:payment='Bank UTR matched; allocation pending'
  row={'key':ref,'order':key[2],'platform':key[0],'order_date':odate,'alias':alias,'brand':brand,'sku':latest(core,'sku',('orders','elites','ready')),'city':city,'state':state,'forward_awb':claim_awbs['forward_awb'],'return_awb':claim_awbs['return_awb'],'return_id':', '.join(sorted(return_ids)),'order_line_id':', '.join(sorted({p['ids']['line'] for p in core if p['ids'].get('line')})),'status':status,'return_type':reason,'return_created':created or rto,'claim_anchor':anchor,'return_age':age(created or rto,asof),'return_received':recv,'pickup':pickup,'pickup_pod_date':pickup_pod_date,'return_pod_date':return_pod_date,'delivery':delivered,'cancel_date':cancel,'age':age(odate,asof),'payment':payment,'utr':', '.join(ut),'software_amount':sum(t['amount'] for t in tx)/100 if tx else None,'spf_amount':sum(p.get('amount') or 0 for p in spf[key].values())/100 if spf[key] else None,'sources':', '.join(source_set),'quantity':latest(core,'quantity') or '','monthly_match':'Daily + monthly' if 'monthly' in source_set and any(x in source_set for x in ('ready','orders','elites')) else 'Monthly only' if 'monthly' in source_set else 'No monthly row','source_count':len(g)}
  row.update(compare(core,list(portal_by_order[key].values()),status,coverage_months=coverage_months,identity_conflict=any(len({p['ids'][role] for p in core if p['ids'].get(role)})>1 for role in ('line','release'))))
  if claim is not None:claim.update(return_id=row['return_id'],payment_status=row['payment_status'])
  row.update(debit_fields,claim_category=category,claim_status=claim['status'] if claim else '',claim_deadline=claim['deadline'] if claim else '',claim_days_left=claim['days_left'] if claim else None,courier_return_date=rd,return_receipt_flag=receipt_flag)
  row.update(rto_created=rto,forward_inscan=latest(core,'forward_inscan'),forward_hub=latest(core,'forward_hub'),return_hub=latest(core,'return_hub'),journey_review='Multiple shipment or return identities; estimates withheld' if review_identity else '')
  if debits:
   clock,days,left,opens,deadline=(claim['status'],claim['age'],claim['days_left'],claim['opens'],claim['deadline']) if claim else ('',None,None,'','')
   deduction_rows.append({'key':ref,'order':key[2],'order_date':odate,'alias':alias,**claim_awbs,'return_id':row['return_id'],'return_type':reason,'return_created':created or rto,'return_age':age(created or rto,asof),'claim_anchor':anchor,'opens':opens,'opens_in':claim['opens_in'] if claim else None,'return_received':recv,'return_pod_date':return_pod_date,'receipt_status':status,'return_condition':condition,'status':action,'claim_clock':clock,'deadline':deadline,'days_left':left,**debit_fields})
  row.update(order_financials(core,list(portal_by_order[key].values()),list(spf[key].values())))
  row['reco_order_status']=latest(core,'reco_order_status',('monthly',))
  enrich_order(row,asof)
  order_rows.append(row); provisional.append((row,al)); details[ref]={'order':row,'event_ids':[p['_id'] for p in g]} if compact_details else {'order':row,'events':[event_view(p) for p in g]}
  if odate:
   c=cohort[odate];c['orders']+=1;c[status]+=1;c['returned']+=bool(recv);c['pending_returns']+=bool(isreturn and not recv);c['deducted_orders']+=bool(debits);c['deduction_paise']+=sum(t['amount'] for t in debits)
  if city:cities[city]+=1
 # Compare monthly Elites transfer report separately from actual bank evidence.
 from app.payment_match import precise, rupees
 from decimal import Decimal
 settlement_by_utr={normalize_utr(r['utr']):r for r in settlements}
 for u in sorted(set(all_portal)|set(elites_transfers)):
  ps=list(all_portal[u].values()); es=elites_transfers[u]; vals=[precise(p.get('precise_amount')) for p in ps]; ev={p['amount'] for p in es if p.get('amount') is not None}; pv=sum(vals,Decimal(0)) if ps and all(v is not None for v in vals) else None; ea=Decimal(next(iter(ev)))/100 if len(ev)==1 else None
  r=settlement_by_utr.get(u)
  if r is None:
   r={'utr':u,'date':max((p.get('date','') for p in ps+es),default=''),'portal_amount':None,'bank_amount':None,'difference':None,'status':'Bank evidence missing','lines':0};settlements.append(r)
  r.update(myntra_transfer_date=max((p.get('date','') for p in ps),default=''),elites_transfer_date=max((p.get('date','') for p in es),default=''),myntra_periods=sorted({p.get('date','')[:7] for p in ps if p.get('date')}),elites_periods=sorted({p.get('date','')[:7] for p in es if p.get('date')}),elites_alias=', '.join(sorted({p.get('alias','') for p in es}-{''})),myntra_item_amount=rupees(pv),elites_transfer_amount=rupees(ea),transfer_difference=rupees(pv-ea) if pv is not None and ea is not None else None,transfer_status='Transfer report conflict' if len(ev)>1 else 'UTR total matched' if pv is not None and ea is not None and abs(Decimal(str(rupees(pv)))-ea)<=Decimal('.01') else 'Transfer amount differs' if pv is not None and ea is not None else 'Myntra detail missing' if pv is None else 'Elites transfer missing')
 bank_reconcile(settlements,banks,all_portal,order_rows,payout_alias)
 claim_index={r['key']:r for r in order_rows}
 for cl in claim_rows:
  r=claim_index[cl['case_key']];cl.update(claim_reported_amount=r['claim_reported_amount'],claim_payments=r['claim_payments'])
 # Explicit allocation must balance to bank-verified settlement total; no false paid label from UTR alone.
 verified_totals={s['utr']:round(s['portal_amount']*100) for s in settlements if s['status']=='Bank matched'}
 for row,al in provisional:
  if al and all(p['utr'] in verified_totals and alloc_sums[p['utr']]==verified_totals[p['utr']] for p in al):row['payment']='Allocated & bank matched'
 order_rows.sort(key=lambda r:(r['order_date'],r['order']),reverse=True); claim_rows.sort(key=lambda r:({'Urgent':0,'Claim window':1,'Missing anchor':2,'Policy review':2,'Waiting':3,'Expired':4}.get(r['status'],5),r['days_left'] is None,r['days_left'] or 0)); settlements.sort(key=lambda x:x['date'],reverse=True)
 deduction_rows.sort(key=lambda r:(r['days_left'] is None,r['days_left'] or 0,r['order']))
 # A later confirmed receipt is reflected on the original POD list as well.
 by_key={r['key']:r for r in order_rows}
 for r in pod:
  if r['status']=='Receipt verification pending' and by_key.get(r['key'],{}).get('return_received'):r['status']='Order receipt recorded - verify parcel'
  r.update({k:by_key.get(r['key'],{}).get(k,'') for k in ('forward_awb','return_awb','return_id')})
  if not r['key']:r['forward_awb' if r['type']=='pickup' else 'return_awb']=r['awb']
  r['receipt_date']=by_key.get(r['key'],{}).get('return_received','') if r['type']=='return' else ''
 # Multiple sources for the same physical event remain in evidence history, not duplicate display rows.
 merged_pod={}
 for r in pod:
  pk=(r['type'],r['date'],r['awb'].upper(),r['key'] or r['platform'])
  old=merged_pod.get(pk)
  if not old or r['status']=='AWB matched':merged_pod[pk]=r
 pod=list(merged_pod.values())
 pod.sort(key=lambda r:(r['date'],r['type'],r['awb']),reverse=True)
 payment_orders=[{k:v for k,v in r.items() if k in ('key','order','order_date','order_line_id','sku','quantity','alias','forward_awb','return_awb','return_id','payment_status','myntra_utr','elites_utr','matched_utr','myntra_amount','elites_amount','matched_credit_amount','matched_debit_amount','matched_net_amount','payment_difference','payment_match_count','payment_date','payment_note','reco_order_status','reco_label','payment_age_days','next_action','bank_status','bank_credit_date','invoice_no','payment_refs','order_value','claim_reported_amount')} | {'status':r['payment_status'],'order_status':r['status']} for r in order_rows]
 payment_transactions=[]
 for r in order_rows:
  for e in r['payment_entries']:
   payment_transactions.append(dict({k:v for k,v in e.items() if k not in ('myntra_parts','elites_parts')},**{k:r.get(k,'') for k in ('key','order','order_line_id','order_date','forward_awb','return_awb','return_id','sku','quantity','invoice_no','payment_refs')},date=e['myntra_date'] or e['elites_date']))
 for (release,line,seller),ps in unmatched_portal.items():
  x=compare([],list(ps.values()),'',identity_conflict=True,coverage_months=coverage_months);entries=x.pop('payment_entries',[]);payment_orders.append(dict(x,key='',order=release or line or seller or 'Unknown order',order_line_id=line,status='Unlinked Myntra payment',order_date='',forward_awb='',return_awb='',return_id=', '.join(sorted({p.get('return_id','') for p in ps.values()}-{''}))))
  for e in entries:payment_transactions.append(dict({k:v for k,v in e.items() if k not in ('myntra_parts','elites_parts')},key='',order=release or line or seller or 'Unknown order',order_line_id=line,order_date='',forward_awb='',return_awb='',return_id=payment_orders[-1]['return_id'],date=e['myntra_date'] or e['elites_date'],status='Unlinked Myntra payment'))
 # One payment row per tracked release; unmatched source payments are kept visible separately.
 payment_transactions.sort(key=lambda r:(r['date'],r['order']),reverse=True)
 return {'payment_months':coverage_months,'payment_transactions':payment_transactions,'payment_orders':payment_orders,'orders':order_rows,'deductions':deduction_rows,'claims':claim_rows,'settlements':settlements,'pod':pod,'exceptions':exceptions,'daily':[{'date':d,**{k:v for k,v in c.items() if k!='deduction_paise'},'deduction_amount':c['deduction_paise']/100} for d,c in sorted(cohort.items(),reverse=True)],'cities':[{'city':c,'orders':n} for c,n in cities.most_common()],'details':details,'statewise':[{k:p.get(k,'') for k in ('state','total_orders','total_returns','_import')} for p in statewise]}
def event_view(p):
 return {'source':p['source'],'file_id':p.get('_import'),'row':p.get('_row'),'fields':{k:v for k,v in p.items() if not k.startswith('_') and v not in ('',None,[],{})}}
def order_detail(scope,key,s=None):
 d=(s if s is not None else snapshot(scope))['details'].get(key)
 if not d:return None
 if 'events' in d:return d
 ids=d['event_ids']; found={}
 with engine.connect() as c:
  for offset in range(0,len(ids),500):
   for r in c.execute(select(evidence).where(evidence.c.scope==scope,evidence.c.id.in_(ids[offset:offset+500]))):
    p=json.loads(r.payload);p.update(_id=r.id,_import=r.import_id,_row=r.row_no);found[r.id]=event_view(p)
 return {'order':d['order'],'events':[found[i] for i in ids if i in found]}
@lru_cache(maxsize=1)
def cached(scope,revision,asof,marketplace="all"):
 pool={}
 def shared(obj):
  result={}
  for k,v in obj.items():
   if isinstance(v,str) and len(v)<128:
    if v in pool:v=pool[v]
    elif len(pool)<50000:pool[v]=v
   result[sys.intern(k)]=v
  return result
 with engine.connect() as c:
  rows=[]
  for r in c.execution_options(yield_per=1000).execute(select(evidence).where(evidence.c.scope==scope).order_by(evidence.c.id)):
   p=json.loads(r.payload,object_hook=shared);p.update(_id=r.id,_import=r.import_id,_row=r.row_no);rows.append(p)
 rows=select_evidence(rows,marketplace)
 file_ids={p['_import'] for p in rows}
 costs=[dict(sku=p.get('sku',''),calculated_self_cost=(p['calculated_self_cost']/100 if p.get('calculated_self_cost') is not None else None),user_defined_self_cost=(p['user_defined_self_cost']/100 if p.get('user_defined_self_cost') is not None else None),file_id=p['_import'],row=p['_row'],platform=p.get('platform')) for p in rows if p['source']=='sku_cost']
 s=reconcile(rows,date.fromisoformat(asof),compact_details=True,payout_alias=WORKSPACE_PAYOUT_ALIAS.get('seller-27670') if scope.startswith('archive-seller-27670-') else WORKSPACE_PAYOUT_ALIAS.get(scope));s['sku_costs']=costs;s['source_file_ids']=file_ids;s['settlements']=scope_settlements(s['settlements'],scope);s['_revision_token']=(scope,revision,asof,marketplace);return s
_snapshot_lock=RLock()
_cached_key=None
def snapshot(scope,marketplace="all"):
 global _cached_key
 with _snapshot_lock:
  with engine.connect() as c:
   revision=(c.execute(select(func.max(imports.c.id)).where(imports.c.scope==scope)).scalar() or 0,c.execute(select(func.max(evidence.c.id)).where(evidence.c.scope==scope)).scalar() or 0)
  key=(scope,revision,today().isoformat(),marketplace)
  if key!=_cached_key:
   cached.cache_clear()
   _cached_key=key
  return cached(*key)
