import csv, io, json, re, hashlib, zipfile, os, logging
from sqlalchemy.exc import SQLAlchemyError
log=logging.getLogger("returnledger.importer")
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import PurePosixPath
from dateutil import parser
from openpyxl import load_workbook
from sqlalchemy import select, insert, update, func
from app.db import engine, imports, evidence, now
from app.ledger import source_amounts, PORTAL_FIELDS, MONTHLY_FIELDS, ELITE_PART_FIELDS
MAX_FILE=45*1024*1024; MAX_EXPAND=180*1024*1024; MAX_ROWS=180000
NULLS={'','-','nan','none','null','n/a','na','nat'}
def norm(s):return re.sub(r'[^a-z0-9]+','_',str(s or '').strip().lower()).strip('_')
def val(x):
 if x is None:return ''
 if isinstance(x,float) and x.is_integer():return str(int(x))
 s=str(x).strip()
 return '' if s.lower() in NULLS else s
def ident(x):
 s=val(x);
 if s.lower() in {'0','false','undefined','not available'}:return ''
 return re.sub(r'\.0$','',s) if re.fullmatch(r'\d+\.0',s) else s

def dt(x):
 s=val(x)
 if not s:return ''
 try:
  if re.match(r'^\d{4}[-/]\d{2}[-/]\d{2}',s):return date.fromisoformat(s[:10].replace('/','-')).isoformat()
  return parser.parse(s,dayfirst=True).date().isoformat()
 except (ValueError,OverflowError):return ''
def money(x):
 try:
  d=Decimal(val(x).replace(',','').replace('₹',''));return int((d*100).quantize(Decimal('1'))) if d.is_finite() else None
 except (InvalidOperation,ValueError):return None

def rows_for(name,b):
 if name.lower().endswith('.csv'):
  try:s=b.decode('utf-8-sig')
  except UnicodeDecodeError:s=b.decode('cp1252')
  r=csv.reader(io.StringIO(s)); head=next(r,[]); yield [norm(h) for h in head], (dict(zip(map(norm,head),row)) for row in r)
 elif name.lower().endswith('.xlsx'):
  with zipfile.ZipFile(io.BytesIO(b)) as z:
   if sum(i.file_size for i in z.infolist())>MAX_EXPAND:raise ValueError('Workbook expanded size exceeds limit')
  w=load_workbook(io.BytesIO(b),read_only=True,data_only=True)
  try:
   for sheet in w.worksheets:
    if tracking_pod_name(name):sheet.reset_dimensions()
    it=sheet.values; head=[norm(h) for h in next(it,[])]; yield head,(dict(zip(head,row)) for row in it)
  finally:w.close()
 else: raise ValueError('Unsupported report type')

def tracking_pod_name(name):
 m=re.match(r'^(PICKUPS|RETURNS)_(\d{4}-\d{2}-\d{2})(?:_|\.)',PurePosixPath(name).name,re.I)
 if not m:return None
 try:day=date.fromisoformat(m[2]).isoformat()
 except ValueError:return None
 return ('pickup' if m[1].lower()=='pickups' else 'return',day)

def tracking_pod(name,h):
 return tracking_pod_name(name) if set(h)-{''}=={'tracking_id'} else None

def normalize_tracking_pod(name,r,info):
 typ,day=info
 awb=ident(r.get('tracking_id')).upper()
 if not re.fullmatch(r'[A-Z0-9-]{3,100}',awb):raise ValueError('Invalid Tracking ID in POD')
 p=normalize('pod',{'awb':awb,'pod_type':typ,'pod_date':day,'pod_reference':name})
 p.update(platform='unknown',receipt_unverified=True,tracking_only=True)
 return p

def classify(h):
 h=set(h)
 for kind, required in [('sku_cost',{'sku','calculated_on_self_cost','user_defined_self_cost'}),('portal_payment',{'neft_ref','settled_amount','order_release_id'}),('return_delivery',{'deliver_to_seller_date','return_id','order_id','return_tracking_number'}),('elites_settlement',{'settlement_number','actual_transfer_amount','payment_date'}),('returns',{'return_id','return_created_date','forward_tracking_number'}),('spf',{'issue_category','utr','final_spf_calculations'}),('settlements',{'settlement_amount','settlement_type','utr'}),('tax_sales',{'sale_order_code','tracking_no','seller_order_id'}),('orders',{'order_line_id','order_release_id','order_tracking_number'}),('ready',{'order_item_id','awb_number','order_release_id'}),('elites',{'sub_order_number','sent_awb','return_is_received'}),('monthly',{'sub_order_no','fwd_awb','transaction_id'}),('statewise',{'state','total_orders','total_returns'}),('bank',{'utr','credit_amount','credit_date'}),('pod',{'awb','pod_type','pod_date'}),('cancellation',{'order_id','cancelled_date'}),('allocation',{'order_id','utr','net_amount'})]:
  if required<=h:return kind
 return 'other'

def normalize(kind,r):
 def g(*ks):return next((val(r.get(k)) for k in ks if val(r.get(k))), '')
 def i(*ks):return ident(g(*ks))
 def d(*ks):return dt(g(*ks))
 p={'platform':'flipkart' if 'flipkart' in g('platform','marketplace').lower() else ('myntra' if kind not in ('bank','pod','allocation','cancellation','statewise') or 'myntra' in g('platform','marketplace').lower() else g('platform','marketplace').lower() or 'myntra'),'source':kind,'ids':{},'order_date':'','brand':g('brand'),'alias':g('alias_name','company_name'),'sku':g('seller_sku_code','sku','master_sku','sku_code'),'city':g('city'),'state':g('state','customer_state'),'status':g('order_status','item_status','status'),'quantity':g('quantity','item_qty','qt'),'amount':money(g('final_amount','selling_price','invoice_amount','total_amount'))}
 def ids(**kw):p['ids']={k:v for k,v in kw.items() if v}
 if kind=='sku_cost':
  p.update(sku=g('sku'),calculated_self_cost=money(g('calculated_on_self_cost')),user_defined_self_cost=money(g('user_defined_self_cost')))
 elif kind=='portal_payment':
  ids(release=i('order_release_id'),line=i('order_line_id'),seller=i('seller_order_id'))
  p.update(utr=i('neft_ref'),amount=money(g('settled_amount')),precise_amount=g('settled_amount'),date=d('payment_date'),return_id=i('return_id'),payment_type=g('order_type'),financial_fields=source_amounts(r,PORTAL_FIELDS),payment_ref=i('payment_id','transaction_id'),invoice_no=i('invoice_no','invoice_number'),row_fingerprint=hashlib.sha256(json.dumps({k:val(v) for k,v in r.items()},sort_keys=True).encode()).hexdigest())
 elif kind=='elites_settlement':
  p.update(alias=g('alias'),utr=i('settlement_number') if i('settlement_number')!='-' else '',amount=money(g('actual_transfer_amount')),date=d('payment_date'),ref=i('settlement_number'),category='Elites monthly transfer (not bank statement)')
 elif kind=='return_delivery':
  ids(release=i('order_id'),line=i('order_line_id'),seller=i('seller_order_id'),fwd=i('forward_tracking_number_1','forward_tracking_number_2'),reverse=i('return_tracking_number'))
  p.update(order_date=d('order_created_date'),delivered=d('customer_delivered_date'),return_created=d('return_created_date'),rto=d('rto_cancel_date') if 'rto' in g('type').lower() else '',return_id=i('return_id'),return_type=g('type'),return_status=g('status'),return_delivered=d('deliver_to_seller_date'),return_reason=g('return_reason'),gatepass=g('gatepass_status'))
 elif kind=='orders':
  ids(line=i('order_line_id'),release=i('order_release_id'),seller=i('seller_order_id'),order=i('store_order_id'),order_fk=i('order_id_fk'),fwd=i('order_tracking_number'))
  p.update(order_date=d('created_on'),pickup=d('fmpu_date','shipped_on'),delivered=d('delivered_on'),cancel=d('cancelled_on'),return_created=d('return_creation_date'),rto=d('rto_creation_date'),lost=d('lost_date'))
 elif kind=='returns':
  ids(release=i('order_id'),seller=i('seller_order_id'),line=i('order_line_id'),fwd=i('forward_tracking_number'),reverse=i('return_tracking_number'))
  p.update(order_date=d('order_created_date'),pickup=d('fmpu_date'),delivered=d('order_delivered_date'),return_created=d('return_created_date'),rto=d('order_rto_date'),return_id=i('return_id'),return_type=g('type'),return_status=g('status'),return_reason=g('return_reason'),courier_return_status=g('return_status'),gatepass=g('gatepass_status'))
 elif kind=='ready':
  ids(seller=i('order_id'),line=i('order_item_id'),release=i('order_release_id'),fwd=i('awb_number'))
  p.update(order_date=d('order_date'),status='Ready to ship')
 elif kind in ('elites','monthly'):
  ids(seller=i('reference_code','order_no'),line=i('sub_order_number','sub_order_no'),release=i('order_release_id'),fwd=i('sent_awb','fwd_awb'),reverse=i('return_awb'))
  p.update(invoice_no=i('invoice_no','invoice_number'),financial_fields=source_amounts(r,MONTHLY_FIELDS if kind=='monthly' else ('selling_price','supplier_transfer_price','total_amount','order_amount','nsv','net_sales_value')),reco_order_status=g('reco_order_status'),order_date=d('order_date'),pickup=d('pickup_scan_datetime','pick_up_date'),delivered=d('forward_delivery_date','fwd_delivery_date'),cancel=d('cancellation_date','cancel_date') if (kind=='monthly' or g('is_cancelled').lower()=='yes') else '',return_created=d('return_date'),return_type=g('return_type'),return_received=d('return_received_date','received_date') if kind=='monthly' or g('return_is_received').lower()=='yes' else '',return_received_flag=g('return_is_received'),return_delivered=d('return_delivered_date','rtn_delivered_date'),return_reason=g('return_reason'),return_condition=g('return_condition','rtn_condition'),payment_status=g('payment_status'),transactions=[])
  for j in range(1,6) if kind=='elites' else [0]:
   pre=f'payment_{j}_' if j else ''; txn=i(pre+'transaction_id'); amt=money(g(pre+'final_settlement' if j else 'final_sett_amt')); day=d(pre+'date' if j else 'payment_date')
   if amt is not None and (txn or amt<0):p['transactions'].append({'utr':txn,'amount':amt,'date':day,'status':g(pre+'status','payment_status'),'slot':j,'charges':source_amounts(r,ELITE_PART_FIELDS,pre) if j else {}})
 elif kind=='tax_sales':
  ids(release=i('sale_order_code'),order_fk=i('order_code'),seller=i('seller_order_id'),fwd=i('tracking_no'));p.update(order_date=d('order_created_date'),status='',amount=money(g('total_amount')))
 elif kind=='spf':
  ids(release=i('order_id'));p.update(utr=i('utr'),amount=money(g('utr_amount')),calculated=money(g('final_spf_calculations')),date=d('utr_date'),issue=g('issue_category'),status=g('nod_name'))
 elif kind=='settlements':p.update(utr=i('utr'),amount=money(g('settlement_amount')),date=d('settlement_date'),category=g('settlement_type'),ref=g('invoice_ref'),description=g('settlement_description'))
 elif kind=='bank':p.update(utr=i('utr'),amount=money(g('credit_amount')),date=d('credit_date'),ref=g('bank_transaction_id'))
 elif kind=='pod':
  typ=g('pod_type').lower(); ids(**({'reverse':i('awb')} if typ=='return' else {'fwd':i('awb')}));p.update(pod_type=typ,date=d('pod_date'),ref=g('pod_reference'));
  if g('pod_match_method')=='RTO forward AWB':p['allow_rto_forward']=True
 elif kind=='cancellation':ids(release=i('order_id'),line=i('order_line_id'),fwd=i('forward_awb'));p.update(cancel=d('cancelled_date'),order_date=d('order_date'),status='Cancelled')
 elif kind=='allocation':ids(release=i('order_id'),line=i('order_line_id'),fwd=i('forward_awb'));p.update(utr=i('utr'),amount=money(g('net_amount')),date=d('payment_date'),ref=g('allocation_id'))
 elif kind=='statewise':p.update(state=g('state'),total_orders=g('total_orders'),total_returns=g('total_returns'))
 if kind in ('orders','returns','elites','monthly'):
  for key,value in [('forward_inscan',d('inscanned_on')),('forward_hub',d('forward_hub_arrival_date','forward_hub_arrived_at')),('return_hub',d('return_hub_arrival_date','return_hub_arrived_at'))]:
   if value:p[key]=value
 for key,value in [('model',g('model')),('forward_vms',g('forward_vms_status')),('return_vms',g('return_vms_status'))]:
  if value and kind in ('orders','returns','elites','monthly'):p[key]=value
 return p

def ingest_one(scope,name,b):
 if len(b)>MAX_FILE:raise ValueError('File exceeds 45 MiB')
 digest=hashlib.sha256(b).hexdigest()
 with engine.begin() as c:
  old=c.execute(select(imports.c.id,imports.c.kind,imports.c.name).where(imports.c.scope==scope,imports.c.digest==digest).with_for_update()).first()
  # Repair only previously unparsed files when a supported new mapping is found; do not alter mapped evidence.
  repair=bool(old and old.kind=='other' and not c.execute(select(evidence.c.id).where(evidence.c.import_id==old.id,evidence.c.scope==scope).limit(1)).first())
  if old and not repair:return {'file':name,'status':'duplicate','rows':0}
  parsed=[]; kinds=set(); n=0
  if name.lower().endswith(('.csv','.xlsx')):
   for h,rows in rows_for(name,b):
    info=tracking_pod(name,h); kind='pod' if info else classify(h); kinds.add(kind)
    for r in rows:
     if not any(val(v) for v in r.values()):continue
     n+=1
     if n>MAX_ROWS:raise ValueError('Too many rows')
     if kind!='other':parsed.append((kind,n,normalize_tracking_pod(name,r,info) if info else normalize(kind,r)))
  elif name.lower().endswith(('.pdf','.eml','.png','.jpg','.jpeg')):kinds.add('evidence_attachment')
  else:raise ValueError('Only CSV, XLSX, PDF, EML and image POD supported')
  label=', '.join(sorted(kinds)) or 'other'
  if repair and (not parsed or not all(k in ('portal_payment','return_delivery','elites_settlement') or (k=='pod' and p.get('tracking_only')) for k,_,p in parsed)):
   return {'file':name,'status':'duplicate','rows':0}
  if repair:
   pk=old.id; c.execute(update(imports).where(imports.c.id==pk).values(kind=label,rows=n))
  else:pk=c.execute(insert(imports).values(scope=scope,name=name,digest=digest,kind=label,rows=n,created=now(),data=b)).inserted_primary_key[0]
  for start in range(0,len(parsed),1000):
   c.execute(insert(evidence),[dict(scope=scope,import_id=pk,row_no=i,kind=k,payload=json.dumps(p,ensure_ascii=False)) for k,i,p in parsed[start:start+1000]])
  return {'file':name,'status':'saved','kind':label,'rows':n,'mapped':len(parsed),'recovered':repair}
def storage_error(e):
 code=getattr(getattr(e,'orig',None),'sqlstate',None)
 if code=='53100':return 'Database disk full (SQLSTATE 53100). Pause uploads and check PostgreSQL volume.'
 if code and code.startswith('08'):return 'Database connection interrupted. Check Railway service and retry safely.'
 if code=='53200':return 'Database memory exhausted (SQLSTATE 53200).'
 return 'Database write failed'+(f' (SQLSTATE {code})' if code and re.fullmatch(r'[A-Z0-9]{5}',code) else '')+'. Check Railway database logs.'

def ingest(scope,name,b):
 if not name.lower().endswith('.zip'):return [ingest_one(scope,name,b)]
 if len(b)>MAX_FILE:raise ValueError('ZIP exceeds 45 MiB')
 with zipfile.ZipFile(io.BytesIO(b)) as z:
  files=[i for i in z.infolist() if not i.is_dir()]
  if len(files)>200 or sum(i.file_size for i in files)>MAX_EXPAND:raise ValueError('ZIP exceeds expanded limits')
  results=[]
  for position,f in enumerate(files):
   n=PurePosixPath(f.filename).name
   if n.startswith('.') or not n.lower().endswith(('.csv','.xlsx','.pdf','.eml','.png','.jpg','.jpeg')):continue
   try:results.append(ingest_one(scope,n,z.read(f)))
   except SQLAlchemyError as e:
    msg=storage_error(e);log.error('ZIP database error: %s',msg);results.append({'file':n,'status':'failed','error':msg});results.extend({'file':PurePosixPath(x.filename).name,'status':'not_processed','error':'Stopped after database write error'} for x in files[position+1:] if not PurePosixPath(x.filename).name.startswith('.') and x.filename.lower().endswith(('.csv','.xlsx','.pdf','.eml','.png','.jpg','.jpeg')));break
   except Exception as e:
    log.warning('ZIP member import error: %s',type(e).__name__);results.append({'file':n,'status':'failed','error':type(e).__name__})
  return results
