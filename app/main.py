import os, secrets, io, json, re, hmac, csv, logging
from sqlalchemy.exc import SQLAlchemyError
from app.importer import storage_error
log=logging.getLogger("returnledger.import")
from pathlib import Path
from datetime import date,timedelta,datetime
from zoneinfo import ZoneInfo
from fastapi.staticfiles import StaticFiles
from collections import Counter
from fastapi import FastAPI, Request, HTTPException, UploadFile, File, Form, Depends, Query
from fastapi.responses import HTMLResponse, StreamingResponse, FileResponse, JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from sqlalchemy import select, update, insert, func
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font, PatternFill, Alignment
from app.db import engine,init,imports,claims,now,batch_attempts,evidence
from app.importer import ingest,MAX_FILE
from app.journey import journey,journey_row,benchmarks,alerts,match_counts
from app.pipeline import monthly_totals,payment_benchmarks,payment_estimate
from app.reconcile import snapshot as base_snapshot,today,START,END,order_detail
from contextvars import ContextVar
market_filter=ContextVar("market_filter", default="all")
report_window=ContextVar("report_window", default=("",""))
from app.report_dates import report_field,iso_day,valid_window,in_window,status_style
def snapshot(scope):return base_snapshot(scope,market_filter.get())
from starlette.concurrency import run_in_threadpool
app=FastAPI(title='ReturnLedger',docs_url=None,redoc_url=None,openapi_url=None)
security=HTTPBasic(auto_error=False)
USER=os.getenv('ADMIN_USER','admin'); PASSWORD=os.getenv('ADMIN_PASSWORD',''); DEMO=os.getenv('DEMO_MODE')=='1' and not os.getenv('RAILWAY_ENVIRONMENT')
if not PASSWORD and not DEMO:raise RuntimeError('Set ADMIN_PASSWORD (or DEMO_MODE=1 for local testing only)')
if PASSWORD and len(PASSWORD)<12:raise RuntimeError('ADMIN_PASSWORD must be 12+ characters')
if os.getenv('RAILWAY_ENVIRONMENT') and not os.getenv('DATABASE_URL'):raise RuntimeError('PostgreSQL DATABASE_URL required on Railway')
init()
app.mount("/static",StaticFiles(directory=Path(__file__).parent/"static"),name="static")
def auth(c:HTTPBasicCredentials=Depends(security)):
 if DEMO and not PASSWORD:return 'demo'
 if not c or not secrets.compare_digest(c.username.encode(),USER.encode()) or not secrets.compare_digest(c.password.encode(),PASSWORD.encode()):raise HTTPException(401,'Authentication required',headers={'WWW-Authenticate':'Basic realm="ReturnLedger"'})
 return USER
@app.middleware('http')
async def guard(req:Request,call_next):
 if req.method in ('POST','PUT','PATCH','DELETE') and req.headers.get('x-returnledger')!='1':return JSONResponse({'detail':'Required same-origin request header'},403)
 market=req.query_params.get('marketplace','all')
 if market not in ('all','myntra','flipkart'):return JSONResponse({'detail':'Unsupported marketplace filter'},400)
 start,end=req.query_params.get('from_date',''),req.query_params.get('to_date','')
 if not valid_window(start,end):return JSONResponse({'detail':'Enter a valid date range (from ≤ to)'},400)
 token=market_filter.set(market if req.method=='GET' else 'all')
 window_token=report_window.set((start,end) if req.method=='GET' else ('',''))
 try:r=await call_next(req)
 finally:market_filter.reset(token);report_window.reset(window_token)
 r.headers['X-Content-Type-Options']='nosniff';r.headers['X-Frame-Options']='DENY';r.headers['Referrer-Policy']='no-referrer';r.headers['Cache-Control']='no-store';r.headers['Content-Security-Policy']="default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'"
 return r
@app.get('/health')
def health():
 with engine.connect() as c:c.execute(select(1))
 return {'status':'ok'}
def scope_ok(s):
 if not re.fullmatch(r'[A-Za-z0-9_.-]{1,120}',s):raise HTTPException(400,'Invalid workspace name')
 return s
def claim_states(scope):
 with engine.connect() as c:return {r.case_key:dict(r._mapping) for r in c.execute(select(claims).where(claims.c.scope==scope))}
def claim_list(scope,s):
 states=claim_states(scope); result=[]; active=set()
 for r in s['claims']:
  key=r['case_key'];active.add(key);state=states.get(key,{})
  result.append(dict(r,workflow=state.get('status','Open'),ticket=state.get('ticket',''),note=state.get('note',''),policy_review=r.get('policy_review','')+('; Existing ticket: follow up, do not file again' if state.get('ticket') else '')))
 # Preserve saved cases when later receipt removes them from active candidates.
 for key,state in states.items():
  if key in active or (market_filter.get()!='all' and key not in s['details']):continue
  o=s['details'].get(key,{}).get('order',{}); recv=o.get('return_received','')
  result.append(dict(case_key=key,order=o.get('order',key),order_date=o.get('order_date',''),forward_awb=o.get('forward_awb',''),return_awb=o.get('return_awb',''),return_id=o.get('return_id',''),type=o.get('return_type',''),return_created=o.get('return_created',''),return_received=recv,return_age=o.get('return_age'),anchor=o.get('claim_anchor',''),opens='',opens_in=None,deadline='',days_left=None,status='Return received / history' if recv else 'Historical claim',reason='Previously saved claim; no active candidate',deduction_amount=o.get('deduction_amount'),deduction_utr=o.get('deduction_utr',''),workflow=state.get('status','Open'),ticket=state.get('ticket',''),note=state.get('note',''),policy_category='Historical claim',policy_review='Do not file again. Check compensation clawback if parcel arrived after payment.',policy_version='5.1',spf_evidence=0,eligibility='Review required'))
 for r in result:
  expired=r.get('policy_clock')=='Expired' or r.get('status')=='Expired'
  r['filing_action']='Do not file again - existing ticket' if r.get('ticket') else ('Cannot file under calculated window - historical policy unverified' if r.get('anchor','')<'2026-09-16' else 'Cannot file - deadline passed') if expired else 'Verify eligibility before filing'
 return result
@app.get('/',response_class=HTMLResponse)
def home(_=Depends(auth)):return HTMLResponse((Path(__file__).parent/'index.html').read_text(encoding='utf-8'))
@app.get('/api/scopes')
def scopes(_=Depends(auth)):
 with engine.connect() as c:return sorted({r[0] for r in c.execute(select(imports.c.scope).distinct())}|{'seller-27670'})
@app.post('/api/import')
async def upload(file:UploadFile=File(...),scope:str=Form('seller-27670'),_=Depends(auth)):
 scope_ok(scope); b=await file.read(MAX_FILE+1);await file.close()
 if len(b)>MAX_FILE:raise HTTPException(413,'45 MiB file limit')
 name=Path(file.filename or 'report').name
 try:
  results=await run_in_threadpool(ingest,scope,name,b)
 except (ValueError,OSError) as e:
  results=[{'file':name,'status':'failed','error':str(e),'rows':0}]
 except SQLAlchemyError as e:
  msg=storage_error(e); log.error('Import database error: %s',msg)
  results=[{'file':name,'status':'failed','error':msg,'rows':0}]
 except Exception as e:
  log.error('Import error type: %s',type(e).__name__)
  results=[{'file':name,'status':'failed','error':'Invalid or unsupported report','rows':0}]
 def record():
  with engine.begin() as c:
   for r in results:c.execute(insert(batch_attempts).values(scope=scope,day=today().isoformat(),name=r['file'],status=r['status'],rows=r.get('rows',0),created=now()))
 try:
  await run_in_threadpool(record)
 except SQLAlchemyError as e:
  msg=storage_error(e);log.error("Batch history write failed: %s",msg)
  # Source files commit independently; do not falsely report that they all failed.
  for r in results:r["history_warning"]="Batch history could not be saved; inspect Import history. "+msg
 return results
def daily_batches(scope):
 # Historical saved imports are counted directly; R4 attempt log supplies duplicate/failure counts.
 groups={}
 def group(day):return groups.setdefault(day,{'date':day,'batch_id':'BCH-'+day.replace('-',''),'files':0,'rows':0,'duplicates':0,'failed':0,'status':'Completed'})
 with engine.connect() as c:
  ids=None # File history is workspace-wide, including unrecognized reports.
  for r in c.execute(select(imports.c.id,imports.c.created,imports.c.rows).where(imports.c.scope==scope)):
   if ids is not None and r.id not in ids:continue
   try:d=datetime.fromisoformat(r.created).astimezone(ZoneInfo('Asia/Kolkata')).date().isoformat()
   except (ValueError,TypeError):continue
   g=group(d);g['files']+=1;g['rows']+=r.rows or 0
  for r in c.execute(select(batch_attempts.c.day,batch_attempts.c.status).where(batch_attempts.c.scope==scope)):
   g=group(r.day)
   if r.status=='duplicate':g['duplicates']+=1
   if r.status=='failed':g['failed']+=1;g['status']='Needs review'
 return sorted(groups.values(),key=lambda x:x['date'],reverse=True)

@app.get('/api/insights/{view}')
def insights(view:str,scope:str='seller-27670',_=Depends(auth)):
 scope_ok(scope)
 if view in ('imports','batches'):
  if view=='imports':
   b=get_rows('batches',scope);return {'batches':len(b),'files':sum(r['files'] for r in b),'duplicates':sum(r['duplicates'] for r in b),'failed':sum(r['failed'] for r in b),'today':next((r for r in b if r['date']==today().isoformat()),{}),'exceptions':None,'exception_counts':{},'workspace_wide':True}
  rows=get_rows('batches',scope);return {'total':len(rows),'counts':Counter(r['status'] for r in rows),'deductions':0}
 s=snapshot(scope)
 if view=='claims':
  rows=get_rows('claims',scope);counts=Counter(r['status'] if r['workflow']=='Open' else r['workflow'] for r in rows)
  ages=[r['return_age'] for r in rows if r.get('return_age') is not None];left=[r['days_left'] for r in rows if r.get('days_left') is not None]
  return {'counts':counts,'courier_review':sum(r.get('workflow')=='Open' and 'Courier says delivered' in r.get('reason','') for r in rows),'total':len(rows),'received':sum(r['status']=='Return received' for r in get_rows('returns',scope)),'deductions':sum(r['deduction_amount'] or 0 for r in rows),'average_age':round(sum(ages)/len(ages)) if ages else None,'average_left':round(sum(left)/len(left)) if left else None,'aging':[{'label':label,'age':sum(lo<=n<=hi for n in ages),'left':sum(lo<=n<=hi for n in left)} for label,lo,hi in [('0–30',0,30),('31–60',31,60),('61–90',61,90),('91+',91,100000)]],'age_total':len(ages),'left_total':len(left)}
 if view in ('payment_orders','payment_transactions'):
  rows=get_rows(view,scope);return {'total':len(rows),'counts':Counter(r['status'] for r in rows),'payment_months':s['payment_months'],'bank_counts':Counter(r.get('bank_status','') for r in rows if r.get('bank_status')),'deductions':0}
 if view=='settlements':
  rows=get_rows(view,scope);return {'total':len(rows),'counts':Counter(r.get('transfer_status') or r['status'] for r in rows),'monthly_totals':monthly_totals(rows),'bank_counts':Counter(r.get('bank_status','') for r in rows if r.get('bank_status')),'deductions':0}
 if view=='journey':
  rows=get_rows('orders',scope);return {'total':len(rows),'counts':Counter(r['status'] for r in rows),'bank_counts':Counter(r.get('bank_status','') for r in rows if r.get('bank_status')),'deductions':0}
 if view=='followups':
  rows=get_rows('followups',scope);return {'total':len(rows),'counts':Counter(r['status'] for r in rows),'deductions':0}
 if view=='dashboard':
  return {'payouts':get_rows('settlements',scope)[:7]}
 if view not in VIEWS:raise HTTPException(404)
 rows=get_rows(view,scope);return {'total':len(rows),'counts':Counter(str(r.get('status') or r.get('monthly_match') or r.get('type') or r.get('kind') or 'Records') for r in rows),'deductions':round(sum(r.get('deduction_amount') or 0 for r in rows),2)}

@app.get('/api/summary')
def summary(scope:str='seller-27670',_=Depends(auth)):
 s=snapshot(scope_ok(scope));s=dict(s,**{k:get_rows(k,scope) for k in ('orders','settlements','exceptions','deductions','daily','cities','payment_orders')});c=Counter(r['status'] for r in s['orders']); cl=get_rows('claims',scope);cc=Counter(r['status'] for r in cl if r['workflow']=='Open');p=Counter(r['status'] for r in s['settlements']);last=max((r['date'] for r in s['settlements'] if r['portal_amount'] is not None and r['date']),default='');next_est=(date.fromisoformat(last)+timedelta(days=3)).isoformat() if last else ''
 return {'total':len(s['orders']),'statuses':c,'claim_counts':cc,'settlement_counts':p,'pending_returns':c['RTO pending']+c['Return pending'],'received':c['Return received'],'exceptions':len(s['exceptions']),'claim_total':len(cl),'deduction_total':len(s['deductions']),'deduction_amount':round(sum(r['deduction_amount'] for r in s['deductions']),2),'deduction_pending':sum(r['status']=='Missing return / loss - claim review' for r in s['deductions']),'last_payment':last,'next_estimate':next_est,'claim_start':START,'claim_end':END,'today':today().isoformat(),'daily':s['daily'][:14],'cities':s['cities'][:7],'bank_matched_amount':sum(r['bank_amount'] or 0 for r in s['settlements'] if r.get('bank_status')=='Bank payout confirmed'),'portal_net':round(sum(r['portal_amount'] or 0 for r in s['settlements']),2),'recent_claims':cl[:6],'payment_counts':Counter(r['status'] for r in s['payment_orders']),'payout_totals':monthly_totals(s['settlements']),'bank_counts':Counter(r.get('bank_status','') for r in s['orders']),'pickup_count':sum(bool(r.get('pickup') or r.get('pickup_pod_date')) for r in s['orders']),'delivery_count':sum(bool(r.get('delivery')) for r in s['orders'])}
@app.get('/api/order/{key}')
def order(key:str,scope:str='seller-27670',_=Depends(auth)):
 s=snapshot(scope_ok(scope));d=order_detail(scope,key,s)
 if not d:raise HTTPException(404,'Order not found')
 d=dict(d); d['journey']=journey(d['order'],benchmarks(s['orders'],today()),today());d['payment_estimate']=payment_estimate(d['order'],payment_benchmarks(s['orders'],today()),today())
 return d
@app.get('/api/notifications')
def notifications(scope:str='seller-27670',_=Depends(auth)):
 s=snapshot(scope_ok(scope)); a=alerts(claim_list(scope,s),today()); return {'total':len(a),'actionable':sum(r['status'] not in ('Filing deadline passed','Delivery dispute watch passed') for r in a),'counts':Counter(r['status'] for r in a),'followup_count':sum(1 for _ in iter_followups(s))}
@app.get('/api/match-counts')
def matches(scope:str='seller-27670',safe:bool=False,_=Depends(auth)):
 scope_ok(scope)
 if safe:
  with engine.connect() as c:n=c.execute(select(func.count()).select_from(evidence).where(evidence.c.scope==scope)).scalar_one()
  if n>60000:raise HTTPException(409,'Large workspace: automatic summary deferred. Verify server capacity before checking matching totals.')
 s=snapshot(scope);return dict(match_counts(s),payment_matched=sum(r['status']=='Payment matched' for r in s['payment_orders']),payment_review=sum(r['status'] not in ('Payment matched','Debit / zero net matched','Cancelled - payment review') for r in s['payment_orders']))
@app.post('/api/pod/confirm-receipt')
async def confirm_pod_receipt(request:Request,scope:str='seller-27670',_=Depends(auth)):
 scope_ok(scope); data=await request.json()
 if not isinstance(data,dict) or data.get('confirmed') is not True:raise HTTPException(400,'Physical receipt confirmation required')
 key,awb,pod_day,receipt_day=(str(data.get(k,'')) for k in ('key','awb','pod_date','receipt_date'))
 try:received=date.fromisoformat(receipt_day)
 except ValueError:raise HTTPException(400,'Valid receipt date required')
 if received>today():raise HTTPException(400,'Receipt date cannot be in the future')
 s=await run_in_threadpool(snapshot,scope)
 matches=[r for r in s['pod'] if r['key']==key and r['awb']==awb and r['date']==pod_day and r['type']=='return' and r['status']=='Receipt verification pending']
 if len(matches)!=1:raise HTTPException(409,'No unique pending return POD. Refresh and verify evidence.')
 row=matches[0]; detail=await run_in_threadpool(order_detail,scope,key,s)
 if not detail:raise HTTPException(409,'Order not found')
 order=detail['order']; fields=[e['fields'] for e in detail['events'] if e['source']!='pod']
 # Order-level receipt is not safe for multiple shipments or separate return IDs.
 for k in ('fwd','reverse','line','seller'):
  if len({f.get('ids',{}).get(k) for f in fields if f.get('ids',{}).get(k)})>1:raise HTTPException(409,'Multiple shipment identifiers; verify in Review Queue before confirming')
 if len({f.get('return_id') for f in fields if f.get('return_id')})>1:raise HTTPException(409,'Multiple returns; manual review required')
 if order.get('return_created') and receipt_day<order['return_created']:raise HTTPException(400,'Receipt precedes recorded return creation')
 buf=io.StringIO();w=csv.writer(buf);w.writerow(['AWB','POD Type','POD Date','POD Reference','Platform','POD Match Method']);w.writerow([awb,'return',received.isoformat(),f'Physical receipt confirmed from source {row["file_id"]}, POD date {pod_day}',row['platform'],row['match_method']])
 results=await run_in_threadpool(ingest,scope,'receipt-confirmation.csv',buf.getvalue().encode('utf-8'))
 return results[0]
@app.get('/api/imports/{id}/file')
def download_original(id:int,scope:str='seller-27670',_=Depends(auth)):
 with engine.connect() as c:r=c.execute(select(imports.c.name,imports.c.data).where(imports.c.id==id,imports.c.scope==scope_ok(scope))).first()
 if not r:raise HTTPException(404)
 from urllib.parse import quote
 return StreamingResponse(io.BytesIO(r.data),media_type='application/octet-stream',headers={'Content-Disposition':"attachment; filename*=UTF-8''"+quote(r.name,safe='')})
VIEWS={'sku_costs','payment_transactions','payment_orders','journey','followups','alerts','batches','deductions','orders','claims','settlements','pod','exceptions','daily','cities','statewise','imports','monthly','returns','cancelled','ready'}
from threading import RLock
_projection_lock=RLock()
_projection_snapshot=None
_projection_journey=None
def journey_projection(s):
 global _projection_snapshot,_projection_journey
 with _projection_lock:
  # retain only rows, not a second snapshot; revision token supplied by snapshot
  token=s.get('_revision_token')
  if token is not None and token==_projection_snapshot and _projection_journey is not None:return _projection_journey
  asof=today();stats=benchmarks(s['orders'],asof); paystats=payment_benchmarks(s['orders'],asof); result=[]
  for r in s['orders']:
   r=journey_row(r);j=journey(r,stats,asof);est={e['phase']:e['expected'] for e in j['estimates']}
   result.append(dict({k:r.get(k,'') for k in ('key','order','platform','order_date','pickup','forward_inscan','forward_hub','delivery','return_created','return_hub','courier_return_date','return_received','return_pod_date','status','forward_awb','return_awb','return_id','sku','invoice_no','payment_refs','journey_review','reco_order_status','reco_label','payment_status','bank_status','bank_credit_date','payment_date','payment_age_days','return_age','claim_days_left','claim_status','claim_deadline','next_action','tracking_age_days')},**j['durations'],expected_customer=est.get('forward',''),expected_return=est.get('return',''),**payment_estimate(r,paystats,asof)))
  _projection_snapshot=token;_projection_journey=result
  return result
def iter_followups(s):
 # Separate operational reminders from claim eligibility and from late payment proof.
 asof=today();stats=benchmarks(s['orders'],asof);paystats=payment_benchmarks(s['orders'],asof)
 for original in s['orders']:
  r=journey_row(original);j=journey(r,stats,asof);est={e['phase']:e['expected'] for e in j['estimates']}
  r=dict({k:r.get(k,'') for k in ('key','order','platform','order_date','pickup','forward_inscan','forward_hub','delivery','return_created','return_hub','courier_return_date','return_received','return_pod_date','status','forward_awb','return_awb','return_id','sku','invoice_no','payment_refs','journey_review','reco_order_status','reco_label','payment_status','bank_status','bank_credit_date','payment_date','payment_age_days','return_age','claim_days_left','claim_status','claim_deadline','next_action','tracking_age_days')},**j['durations'],expected_customer=est.get('forward',''),expected_return=est.get('return',''),**payment_estimate(r,paystats,asof))
  if r.get('status') in ('In transit','Return pending','RTO pending'):
   expected=r.get('expected_customer') if r['status']=='In transit' else r.get('expected_return')
   if expected and expected<today().isoformat():yield dict(r,status='Past historical delivery estimate',next_action='Check updated courier / return reports',followup_date=expected)
  if r.get('payment_status')=='Outside uploaded payment period':yield dict(r,status='Later payment report needed',followup_date=r.get('payment_date',''),next_action='Upload corresponding payment month')
  elif r.get('payment_estimate_overdue',0)>0:yield dict(r,status='Past historical payment estimate',followup_date=r.get('expected_payment',''),next_action='Check latest payout reports; estimate is not a due date')
  elif r.get('payment_status') in ('Myntra payment missing','Elites payment missing','Partial payment match','Payment amount mismatch','UTR not matched','Payment review required','No payment evidence') and r.get('status')=='Delivered':yield dict(r,status='Payment evidence review',followup_date=r.get('payment_date',''),next_action='Review settlement and UTR; not proof of unpaid order')
def followup_rows(s):return list(iter_followups(s))

def raw_rows(view,scope):
 scope_ok(scope)
 if view=='batches':return daily_batches(scope)
 if view=='imports':
  ids=None # File history is workspace-wide, including unrecognized reports.
  with engine.connect() as c:return [dict(r._mapping) for r in c.execute(select(*[col for col in imports.c if col.name!='data']).where(imports.c.scope==scope).order_by(imports.c.id.desc())) if ids is None or r.id in ids]
 s=snapshot(scope)
 if view=='alerts':return alerts(claim_list(scope,s),today())
 if view=='journey':return journey_projection(s)
 if view=='followups':return followup_rows(s)
 if view=='claims':return claim_list(scope,s)
 if view=='monthly':return [r for r in s['orders'] if r['monthly_match']!='No monthly row']
 if view=='returns':return [r for r in s['orders'] if r['return_type'] in ('RTO','Customer return','Lost shipment','Cancelled after pickup')]
 if view=='cancelled':return [r for r in s['orders'] if r['status']=='Cancelled']
 if view=='ready':return [r for r in s['orders'] if 'ready' in r['sources'].split(', ')]
 return s[view]
def date_rows(rows,view,scope):
 start,end=report_window.get()
 if not start and not end:return rows
 field=report_field(view)
 if field=='source_date':
  with engine.connect() as c: dates={r.id:iso_day(r.created) for r in c.execute(select(imports.c.id,imports.c.created).where(imports.c.scope==scope))}
  rows=[dict(r,source_date=dates.get(r.get('file_id',r.get('_import')),'')) for r in rows]
 return [r for r in rows if in_window(r,field,start,end)]
def get_rows(view,scope):
 if view in ('cities','statewise') and any(report_window.get()):
  orders=date_rows(raw_rows('orders',scope),'orders',scope);groups={}
  for r in orders:
   k=r.get('city' if view=='cities' else 'state')
   if not k:continue
   a=groups.setdefault(k,[0,0]);a[0]+=1;a[1]+=bool(r.get('return_type') in ('RTO','Customer return','Lost shipment','Cancelled after pickup'))
  return [({'city':k,'orders':a[0]} if view=='cities' else {'state':k,'total_orders':a[0],'total_returns':a[1],'_import':'Order cohort'}) for k,a in sorted(groups.items(),key=lambda x:(-x[1][0],x[0]))]
 return date_rows(raw_rows(view,scope),view,scope)

@app.get('/api/search')
def global_search(scope:str='seller-27670',q:str=Query('',max_length=150),_=Depends(auth)):
 scope_ok(scope);term=q.strip().casefold()
 if len(term)<2:return {'results':[]}
 s=snapshot(scope);hits={}
 fields=('order','order_line_id','forward_awb','return_awb','return_id','sku','invoice_no','payment_refs','myntra_utr','elites_utr','matched_utr','utr','payment_id','order_id','key')
 def match(r):return any(term in str(r.get(k,'')).casefold() for k in fields)
 for r in s['orders']:
  if match(r):hits[r['key']]=r
 for r in s['payment_transactions']:
  if r.get('key') and match(r) and r['key'] in s['details']:hits[r['key']]=s['details'][r['key']]['order']
 results=sorted(hits.values(),key=lambda r:(str(r.get('order','')).casefold()!=term,str(r.get('order',''))))[:12]
 return {'results':[{k:r.get(k,'') for k in ('key','order','sku','forward_awb','return_awb','status','payment_status','bank_status')} for r in results],'total':len(hits)}

def filtered(rows,q='',day='',status='',month='',month_field='order_date'):
 if month:rows=[r for r in rows if iso_day(r.get(month_field,r.get('date',''))).startswith(month+'-')]
 if q:rows=[r for r in rows if q.lower() in ' '.join(str(v) for v in r.values()).lower()]
 if day:rows=[r for r in rows if iso_day(r.get(month_field,r.get('date','')))==day]
 if status=='Courier receipt review':rows=[r for r in rows if r.get('workflow')=='Open' and 'Courier says delivered' in r.get('reason','')]
 elif status=='Payment not verified':rows=[r for r in rows if r.get('status') in ('Myntra payment missing','Elites payment missing','UTR not matched','Payment amount mismatch','No payment evidence','Payment review required','Partial payment match','Unlinked Myntra payment')]
 elif status:rows=[r for r in rows if r.get('bank_status')==status or r.get('transfer_status')==status or r.get('next_action')==status or (r.get('workflow') if r.get('workflow') not in (None,'Open') else (r.get('status') or r.get('monthly_match') or r.get('type') or r.get('kind') or 'Records'))==status or (status=='Open' and r.get('workflow')=='Open')]
 return rows
@app.get('/api/table/{view}')
def table(view:str,scope:str='seller-27670',q:str='',day:str='',status:str='',page:int=Query(1,ge=1),size:int=Query(20,ge=1,le=100),month:str='',_=Depends(auth)):
 if view not in VIEWS:raise HTTPException(404)
 rows=filtered(get_rows(view,scope),q,day,status,month,report_field(view));return {'rows':[{k:v for k,v in r.items() if k not in ('payment_entries','financial_sources','claim_payments','explicit_nsv')} for r in rows[(page-1)*size:page*size]],'total':len(rows),'page':page,'size':size}
@app.get('/api/dashboard-page')
def dashboard_page(scope:str='seller-27670',batch_page:int=Query(1,ge=1),_=Depends(auth)):
 return {'summary':summary(scope,_),'claims':insights('claims',scope,_),'imports':insights('imports',scope,_),'batches':table('batches',scope,'','','',batch_page,5,'',_)}
@app.get('/api/page/{view}')
def page_bundle(view:str,scope:str='seller-27670',q:str='',day:str='',status:str='',page:int=Query(1,ge=1),size:int=Query(10,ge=1,le=100),month:str='',batch_page:int=Query(1,ge=1),_=Depends(auth)):
 if view not in VIEWS:raise HTTPException(404)
 return {'table':table(view,scope,q,day,status,page,size,month,_),'insights':insights(view,scope,_),'batches':table('batches',scope,'','','',batch_page,5,'',_) if view=='imports' else None}
@app.post('/api/claim/{key}')
async def save_claim(key:str,request:Request,scope:str='seller-27670',_=Depends(auth)):
 scope_ok(scope); data=await request.json();status=data.get('status');ticket=str(data.get('ticket',''))[:120];note=str(data.get('note',''))[:2000]
 if status not in ('Open','Filed','Approved','Rejected','Closed'):raise HTTPException(400,'Invalid claim status')
 if not any(r['case_key']==key for r in claim_list(scope,snapshot(scope))):raise HTTPException(404,'Claim not found')
 if status=='Filed' and not ticket:raise HTTPException(400,'Ticket required')
 with engine.begin() as c:
  where=(claims.c.scope==scope)&(claims.c.case_key==key);vals=dict(status=status,ticket=ticket,note=note,updated=now())
  existing=c.execute(select(claims.c.id,claims.c.ticket,claims.c.status).where(where).with_for_update()).first()
  if existing and existing.ticket and (ticket!=existing.ticket or status=='Open'):raise HTTPException(409,'Existing claim ticket must be retained; follow up on the original ticket')
  if existing:c.execute(update(claims).where(where).values(**vals))
  else:c.execute(insert(claims).values(scope=scope,case_key=key,**vals))
 return {'status':'saved'}
def safe_cell(v):
 if isinstance(v,(int,float)) or v is None:return v
 s=str(v);return "'"+s if s.startswith(('=','+','-','@','\t','\r')) else s
@app.get('/api/export/{view}')
def export(view:str,scope:str='seller-27670',q:str='',day:str='',status:str='',month:str='',_=Depends(auth)):
 if view not in VIEWS|{'all'}:raise HTTPException(404)
 w=Workbook(write_only=True)
 for name in (sorted(VIEWS) if view=='all' else [view]):
  ws=w.create_sheet(name[:31]);rows=filtered(get_rows(name,scope),q,day,status,month,report_field(name));headers=list(dict.fromkeys(k for r in rows for k in r if k not in ('payment_entries','myntra_periods','elites_periods','financial_sources','claim_payments','explicit_nsv') and (name!='settlements' or k not in ('portal_amount','difference','status','lines')))) or ['No records']
  from openpyxl.utils import get_column_letter
  ws.sheet_view.showGridLines=True;ws.freeze_panes='A2';ws.auto_filter.ref=f'A1:{get_column_letter(len(headers))}{len(rows)+1}'
  for i,h in enumerate(headers,1):ws.column_dimensions[get_column_letter(i)].width=min(46,max(14,len(h)+3))
  cells=[]
  for h in headers:
   cell=WriteOnlyCell(ws,value=h);cell.fill=PatternFill('solid',fgColor='14342F');cell.font=Font(color='FFFFFF',bold=True);cells.append(cell)
  ws.append(cells)
  status_fields={'status','payment_status','bank_status','transfer_status','claim_status','claim_clock','workflow','order_status','receipt_status','filing_action','deduction_action','reco_label','reco_order_status','return_type','type','policy_clock'}
  for r in rows:
   cells=[]
   for k in headers:
    v=r.get(k);cell=WriteOnlyCell(ws,value=safe_cell(v));style=status_style(v) if k in status_fields else None
    if style:
     cell.fill=PatternFill('solid',fgColor=style[0]);cell.font=Font(color=style[1],bold=True)
    if isinstance(v,(float,int)) and (k.endswith(('_amount','_cost')) or k in ('difference','payment_difference','transfer_difference','payment','order_value')):
     cell.number_format='#,##0.00;[Red](#,##0.00);0.00'
    cells.append(cell)
   ws.append(cells)
 b=io.BytesIO();w.save(b);b.seek(0)
 return StreamingResponse(b,media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={'Content-Disposition':f'attachment; filename="returnledger-{view}.xlsx"'})
