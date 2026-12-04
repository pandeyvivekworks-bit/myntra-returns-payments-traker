"""R15 slim, persisted order-line reconciliation. No payment calculations."""
import csv, hashlib, io, json, re, os, zipfile, time, threading, logging
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from pathlib import PurePosixPath
from collections import defaultdict
from sqlalchemy import (Table, Column, String, Integer, Text, Boolean, LargeBinary, Index, UniqueConstraint, select, insert, update, delete, func, and_, or_, case, literal, true, false)
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.dialects.postgresql import insert as pg_insert
from app.db import engine, meta
from app.importer import norm, val, ident, MAX_FILE, MAX_EXPAND
from openpyxl import load_workbook

SCOPE='seller-27670'; IST=ZoneInfo('Asia/Kolkata'); MAX_ROWS=180000; BATCH=400
log=logging.getLogger('returnledger.r15')
def stamp(): return datetime.now(timezone.utc).isoformat()
def today(): return datetime.now(IST).date()
def text(x): return val(x)[:240]
def code(x):
    s=ident(x).upper()
    # Excel scientific notation loses digits; never match it as a tracking ID.
    return s if re.fullmatch(r'[A-Z0-9][A-Z0-9_-]{1,99}',s) and not re.fullmatch(r'\d+E\d+',s) else ''
def day(x):
    if isinstance(x,datetime): return x.date().isoformat()
    if isinstance(x,date): return x.isoformat()
    s=val(x)
    for pat,fmt in [(r'^\d{4}-\d{2}-\d{2}(?:$|[ T])','%Y-%m-%d'),(r'^\d{2}/\d{2}/\d{4}(?:$|[ T])','%d/%m/%Y'),(r'^\d{2}-\d{2}-\d{4}(?:$|[ T])','%d-%m-%Y')]:
        if re.match(pat,s):
            try:return datetime.strptime(s[:10],fmt).date().isoformat()
            except ValueError:return None
    return None

def chunks(xs):
    xs=list(xs)
    for i in range(0,len(xs),BATCH):yield xs[i:i+BATCH]

def col(name,typ=String(240)):return Column(name,typ,nullable=True)
orders=Table('r15_orders',meta,Column('line',String(100),primary_key=True),
    *[col(n) for n in ('release','sku','brand','portal_forward','portal_return','portal_type','portal_status','elite_forward','elite_return','elite_status','elite_type','elite_pickup','elite_cancel','elite_report','receipt_condition','tagloop','scan_code','scan_format')],
    *[col(n,String(10)) for n in ('order_date','portal_order_date','portal_date','elite_date','receipt_date','pod_date','cancel_date','pickup_date')],
    Column('portal',Boolean,nullable=False,server_default=false()),Column('elite',Boolean,nullable=False,server_default=false()),Column('received',Boolean,nullable=False,server_default=false()),Column('ready',Boolean,nullable=False,server_default=false()),Column('cancelled',Boolean,nullable=False,server_default=false()),Column('pod_ambiguous',Boolean,nullable=False,server_default=false()),col('scanned_at',String(40)))
links=Table('r15_links',meta,Column('line',String(100),primary_key=True),Column('awb',String(100),primary_key=True),Column('source',String(12),primary_key=True),Column('role',String(12),primary_key=True))
Index('ix_r15_links_lookup',links.c.awb,links.c.role,links.c.line)
pods=Table('r15_pods',meta,Column('awb',String(100),primary_key=True),Column('day',String(10),primary_key=True))
Index('ix_r15_pods_day',pods.c.day,pods.c.awb)
jobs=Table('r15_jobs',meta,Column('id',Integer,primary_key=True),Column('digest',String(64),nullable=False,unique=True),Column('name',String(240),nullable=False),Column('state',String(24),nullable=False),col('kind',String(80)),col('created',String(40)),col('updated',String(40)),col('message',Text),Column('rows',Integer,nullable=False,server_default='0'),Column('data',LargeBinary,nullable=True))
files=Table('r15_files',meta,Column('digest',String(64),primary_key=True),col('name'),col('kind',String(24)),Column('rows',Integer,nullable=False),col('created',String(40)))
Index('ix_r15_orders_ready',orders.c.ready,orders.c.scanned_at,orders.c.line)
Index('ix_r15_orders_cancel',orders.c.cancelled,orders.c.scanned_at,orders.c.line)
Index('ix_r15_orders_return',orders.c.portal,orders.c.received,orders.c.scanned_at,orders.c.line)
Index('ix_r15_orders_pod',orders.c.pod_date,orders.c.line)
Index('ix_r15_orders_receipt',orders.c.receipt_date,orders.c.line)
Index('ix_r15_orders_portal_date',orders.c.portal_date,orders.c.line)
Index('ix_r15_orders_elite_date',orders.c.elite_date,orders.c.line)
Index('ix_r15_orders_release',orders.c.release)
Index('ix_r15_orders_sku',orders.c.sku)

# A single worker per deployed app; advisory lock also prevents concurrent workers on PostgreSQL.
write_lock=threading.RLock()
def upsert(c,t,rows,keys,fields=None):
    if not rows:return
    for batch in chunks(rows):
        ins=(pg_insert if c.dialect.name=='postgresql' else sqlite_insert)(t).values(batch)
        if fields: ins=ins.on_conflict_do_update(index_elements=keys,set_={k:getattr(ins.excluded,k) for k in fields})
        else:ins=ins.on_conflict_do_nothing(index_elements=keys)
        c.execute(ins)

def rows_for(name,b):
    if name.lower().endswith('.csv'):
        try:data=b.decode('utf-8-sig')
        except UnicodeDecodeError:data=b.decode('cp1252')
        it=csv.reader(io.StringIO(data));h=[norm(x) for x in next(it,[])];yield h,(dict(zip(h,row)) for row in it);return
    if not name.lower().endswith('.xlsx'):raise ValueError('Unsupported file type')
    with zipfile.ZipFile(io.BytesIO(b)) as z:
        if sum(i.file_size for i in z.infolist())>MAX_EXPAND:raise ValueError('Workbook expanded size exceeds 180 MiB')
    wb=load_workbook(io.BytesIO(b),read_only=True,data_only=True)
    try:
        for sheet in wb.worksheets:
            sheet.reset_dimensions()
            head=next(sheet.iter_rows(max_row=1,values_only=True),())
            h=[norm(x) for x in head]
            # Skip payment columns entirely when materializing the Elites rows.
            keep=[i for i,k in enumerate(h) if k and not k.startswith('payment_')]
            if not keep:continue
            upto=max(keep)+1
            it=sheet.iter_rows(min_row=2,max_col=upto,values_only=True)
            yield h,({h[i]:row[i] for i in keep} for row in it)
    finally:wb.close()

def report_kind(name,headers):
    h=set(headers)-{''}
    if {'order_line_id','return_tracking_number','deliver_to_seller_date','seller_id','status'}<=h:return 'myntra_return'
    if {'order_item_id','awb_number','order_release_id','marketplace','alias_name'}<=h:return 'ready_ship'
    if {'sub_order_number','sent_awb','return_is_received','return_received_date','item_status','platform'}<=h:return 'elites'
    if h=={'tracking_id'} and re.match(r'^RETURNS_\d{4}-\d{2}-\d{2}(?:_|\.)',name,re.I):return 'return_pod'
    raise ValueError('Unsupported report: only Ready to Ship, Myntra Return Delivery, Elites Order Analysis and dated RETURNS POD are accepted')

def unpack(name,b):
    if not name.lower().endswith('.zip'): yield name,b;return
    with zipfile.ZipFile(io.BytesIO(b)) as z:
        entries=[i for i in z.infolist() if not i.is_dir() and not PurePosixPath(i.filename).name.startswith('.')]
        if len(entries)>50 or sum(i.file_size for i in entries)>MAX_EXPAND:raise ValueError('ZIP exceeds 50 files or 180 MiB expanded limit')
        if not entries:raise ValueError('Empty ZIP')
        for i in entries:
            n=PurePosixPath(i.filename).name
            if not n.lower().endswith(('.csv','.xlsx')):raise ValueError('ZIP must contain only CSV/XLSX reports')
            yield n,z.read(i)

def read_report(name,b):
    records={}; kind=None; count=0; bad_dates=0; invalid=0; outside=0
    report_match=re.search(r'Order_Analysis_(\d{2}-\d{2}-\d{4})_(\d{2}-\d{2}-\d{2})',name,re.I)
    report_version=(day(report_match[1])+'T'+report_match[2].replace('-',':')) if report_match and day(report_match[1]) else '0000-00-00T00:00:00'
    for h,rows in rows_for(name,b):
        if not h or not any(h):continue
        k=report_kind(name,h)
        if kind and k!=kind:raise ValueError('Mixed workbook report types')
        kind=k
        for r in rows:
            if not any(val(v) for v in r.values()):continue
            count+=1
            if count>MAX_ROWS:raise ValueError('Report exceeds 180,000 rows; split the file')
            if k=='return_pod':
                awb=code(r.get('tracking_id')); d=day(name[8:18])
                if not awb or not d:invalid+=1;continue
                records[awb]={'awb':awb,'day':d};continue
            if k=='ready_ship':
                if 'myntra' not in text(r.get('marketplace')).lower() or text(r.get('alias_name')).lower()!='my_twinslady':outside+=1;continue
                line=code(r.get('order_item_id')); awb=code(r.get('awb_number')); rel=code(r.get('order_release_id')); tag=code(r.get('bag_id_tagloop_id'))
                if not line or not awb:invalid+=1;continue
                if line in records and records[line][0]['elite_forward']!=awb:raise ValueError('Conflicting AWBs for the same order item in Ready to Ship report')
                records[line]=({'line':line,'release':rel,'sku':text(r.get('sku')),'brand':text(r.get('brand')),'elite_forward':awb,'order_date':day(r.get('order_date')),'tagloop':tag},[(awb,'scan')]);continue
            if k=='myntra_return':
                if ident(r.get('seller_id'))!='27670':raise ValueError('Report contains a different seller ID')
                line=code(r.get('order_line_id'))
                if not line:invalid+=1;continue
                status=text(r.get('status')); typ=text(r.get('type')); dd=day(r.get('deliver_to_seller_date'))
                if not dd:bad_dates+=1
                f1=code(r.get('forward_tracking_number_1'));f2=code(r.get('forward_tracking_number_2')); rev=code(r.get('return_tracking_number'))
                # RTO/cancel has no reverse AWB in this supplied report. Only explicit type permits forward fallback.
                ret=[rev] if rev else ([f1,f2] if 'rto' in typ.lower() or 'cancel' in typ.lower() else [])
                records[line]=({'line':line,'portal':True,'portal_forward':f1 or f2,'portal_return':rev or (next((x for x in ret if x),'')),'portal_type':typ,'portal_status':status,'portal_date':dd,'portal_order_date':day(r.get('order_created_date'))},[(x,'return') for x in ret if x]+[(x,'scan') for x in (f1,f2) if x])
            else:
                if 'myntra' not in text(r.get('platform')).lower() or text(r.get('alias_name')).lower()!='my_twinslady':raise ValueError('Only Myntra MY_Twinslady workspace is supported')
                line=code(r.get('sub_order_number'))
                if not line:invalid+=1;continue
                st=text(r.get('item_status')).lower(); can=text(r.get('is_cancelled')).lower()=='yes' or st in ('cancelled','canceled'); picked=text(r.get('pickup_scan_status')).lower()=='yes' or bool(day(r.get('pickup_scan_datetime'))); rec=text(r.get('return_is_received')).lower()=='yes'; rd=day(r.get('return_received_date')); ed=day(r.get('return_delivered_date'))
                f=code(r.get('sent_awb')); rev=code(r.get('return_awb')); rel=code(r.get('order_release_id')); tag=code(r.get('tagloop_no'))
                shipping=text(r.get('shipping_status')).lower(); typ=text(r.get('return_type'))
                ready=not(can or picked or rec or typ or ed) and (st.replace('_',' ') in {'ready to ship','ready for pickup','ready','packed','confirmed','invoiced','printed','ready to dispatch'} or (st in {'created','processing','open','pending'} and shipping=='shipment created'))
                records[line]=({'line':line,'elite':True,'release':rel,'sku':text(r.get('sku')),'brand':text(r.get('brand')),'elite_forward':f,'elite_return':rev,'elite_status':st,'elite_type':typ,'elite_pickup':'yes' if picked else 'no','elite_cancel':'yes' if can else 'no','elite_report':report_version,'order_date':day(r.get('order_date')),'elite_date':ed,'received':rec,'receipt_date':rd if rec else None,'receipt_condition':text(r.get('return_condition')),'ready':ready,'cancelled':can,'cancel_date':day(r.get('cancellation_date')),'pickup_date':day(r.get('pickup_scan_datetime')),'tagloop':tag},[(rev,'return')] if rev else [])
                records[line][1].extend((x,'scan') for x in (f,rel,tag,line) if x)
    if not kind or not records:raise ValueError('No valid report rows for MY_Twinslady'+(f'; {outside} rows belong to other seller/platform accounts' if outside else ''))
    if outside:invalid+=outside
    return kind,records,count,bad_dates,invalid

def refresh_pod(c,affected,awbs):
    # Recompute only lines touched by changed AWBs, including peers for ambiguity.
    for batch in chunks(awbs):
        affected.update(c.execute(select(links.c.line).where(links.c.role=='return',links.c.awb.in_(batch))).scalars())
    if not affected:return
    line_awbs=defaultdict(set)
    for batch in chunks(affected):
        for line,awb in c.execute(select(links.c.line,links.c.awb).where(links.c.role=='return',links.c.line.in_(batch))):line_awbs[line].add(awb)
    all_awbs=set().union(*line_awbs.values()) if line_awbs else set(); counts={}; dates={}
    for batch in chunks(all_awbs):
        counts.update(dict(c.execute(select(links.c.awb,func.count(func.distinct(links.c.line))).where(links.c.role=='return',links.c.awb.in_(batch)).group_by(links.c.awb)).all()))
        dates.update(dict(c.execute(select(pods.c.awb,func.min(pods.c.day)).where(pods.c.awb.in_(batch)).group_by(pods.c.awb)).all()))
    values=[]
    for line in affected:
        a=line_awbs[line]; ds=[dates[x] for x in a if x in dates and counts[x]==1]
        values.append(dict(line=line,pod_date=min(ds) if ds else None,pod_ambiguous=any(x in dates and counts[x]>1 for x in a)))
    upsert(c,orders,values,['line'],['pod_date','pod_ambiguous'])

def report_digest(name,b):
    h=hashlib.sha256(b)
    # The dated mail filename is evidence; identical tracking IDs on another day are a different POD.
    if re.match(r'^RETURNS_\d{4}-\d{2}-\d{2}(?:_|\.)',name,re.I):h.update(name[8:18].encode())
    return h.hexdigest()
def import_one(name,b):
    digest=report_digest(name,b)
    with engine.connect() as c:
        prior=c.execute(select(files.c.rows,files.c.kind).where(files.c.digest==digest)).first()
    if prior:return prior.kind,prior.rows,'Duplicate file — skipped'
    kind,records,count,bad,invalid=read_report(name,b)
    with write_lock,engine.begin() as c:
        if c.execute(select(files.c.digest).where(files.c.digest==digest)).first():return kind,count,'Duplicate file — skipped'
        if kind=='return_pod':
            upsert(c,pods,list(records.values()),['awb','day']);refresh_pod(c,set(),set(records))
        elif kind=='ready_ship':
            # Ready snapshots provide dispatch evidence only, never overwrite lifecycle or receipt evidence.
            existing={}
            for batch in chunks(records):
                for row in c.execute(select(orders).where(O.line.in_(batch))).mappings():existing[row['line']]=dict(row)
            updates=[]; link_rows=[]; skipped=0
            for line,(r,ls) in records.items():
                old=existing.get(line,{})
                blocked=bool(old.get('scanned_at') or old.get('cancelled') or old.get('portal') or old.get('received') or old.get('pod_date') or old.get('pod_ambiguous') or old.get('elite_date') or old.get('elite_type') or old.get('elite_pickup')=='yes' or (old.get('elite') and not old.get('ready')))
                if blocked:skipped+=1;continue
                # Conflicting AWBs need review rather than replacing a parcel identifier.
                if old.get('elite_forward') and old['elite_forward']!=r['elite_forward']:skipped+=1;continue
                r={k:(old.get(k) or v) for k,v in r.items()};r['ready']=True
                updates.append(r);link_rows.extend(dict(line=line,awb=x,source='ready',role=role) for x,role in ls)
            if updates:upsert(c,orders,updates,['line'],[k for k in updates[0] if k!='line'])
            upsert(c,links,link_rows,['line','awb','source','role'])
        else:
            src='portal' if kind=='myntra_return' else 'elite'; affected=set(records); awbs=set(); existing={}
            for batch in chunks(affected):
                for r in c.execute(select(orders).where(orders.c.line.in_(batch))).mappings():existing[r['line']]=dict(r)
            rows=[]; link_rows=[]; changed=set()
            for line,(r,ls) in records.items():
                old=existing.get(line,{})
                if src=='elite':
                    if old.get('elite_report') and old['elite_report']>r['elite_report']:
                        # Older receipt evidence can still fill an unconfirmed receipt.
                        if r['received'] and not old.get('received'):
                            c.execute(update(orders).where(orders.c.line==line).values(received=True,receipt_date=r['receipt_date'],receipt_condition=r['receipt_condition'],ready=False))
                        continue
                    if old.get('received'):
                        r['received']=True;r['receipt_date']=old.get('receipt_date') or r['receipt_date'];r['ready']=False
                    if old.get('scanned_at'):r['ready']=False;r['cancelled']=True
                elif old.get('portal_date') and not r['portal_date']:r['portal_date']=old['portal_date']
                rows.append(r);changed.add(line);link_rows.extend(dict(line=line,awb=x,source=src,role=role) for x,role in set(ls))
                awbs.update(x for x,role in ls if role=='return')
            for batch in chunks(changed):
                awbs.update(c.execute(select(links.c.awb).where(links.c.line.in_(batch),links.c.source==src,links.c.role=='return')).scalars())
                c.execute(delete(links).where(links.c.line.in_(batch),links.c.source==src))
            if rows:upsert(c,orders,rows,['line'],[k for k in rows[0] if k!='line'])
            upsert(c,links,link_rows,['line','awb','source','role']);refresh_pod(c,changed,awbs)
        c.execute(insert(files).values(digest=digest,name=name,kind=kind,rows=count,created=stamp()))
    return kind,count,f'{len(records):,} valid unique rows; {bad:,} missing full delivery dates; {invalid:,} invalid / out-of-workspace rows skipped'+(f'; {skipped:,} protected/conflicting existing orders skipped' if kind=='ready_ship' else '')

wake=threading.Event(); stop=threading.Event()
def enqueue(name,b):
    digest=report_digest(name,b)
    with engine.begin() as c:
        r=c.execute(select(jobs.c.id,jobs.c.state).where(jobs.c.digest==digest)).first()
        if r and r.state not in ('failed','partial'):return r.id,True
        if r:
            c.execute(update(jobs).where(jobs.c.id==r.id).values(state='queued',data=b,updated=stamp(),message='',rows=0));jid=r.id
        else:
            ins=(pg_insert if c.dialect.name=='postgresql' else sqlite_insert)(jobs).values(digest=digest,name=name,state='queued',created=stamp(),updated=stamp(),data=b).on_conflict_do_nothing(index_elements=['digest']).returning(jobs.c.id)
            jid=c.execute(ins).scalar_one_or_none()
            if jid is None:return c.execute(select(jobs.c.id).where(jobs.c.digest==digest)).scalar_one(),True
    wake.set();return jid,False

def worker():
    # PostgreSQL advisory lock is held for worker lifetime. One process performs durable jobs.
    lock_conn=None
    try:
        if engine.dialect.name=='postgresql':
            from sqlalchemy import text as sqltext
            lock_conn=engine.connect()
            if not lock_conn.execute(sqltext('SELECT pg_try_advisory_lock(15027670)')).scalar():return
            lock_conn.commit()
        with engine.begin() as c:c.execute(update(jobs).where(jobs.c.state=='running').values(state='queued',message='Recovered interrupted job',updated=stamp()))
        while not stop.is_set():
            try:
                with engine.begin() as c:
                    j=c.execute(select(jobs).where(jobs.c.state=='queued').order_by(jobs.c.id).limit(1)).mappings().first()
                    if j:c.execute(update(jobs).where(jobs.c.id==j['id']).values(state='running',updated=stamp()))
                if not j:wake.wait(1);wake.clear();continue
                messages=[];total=0;types=[];errors=0
                try:
                    for name,b in unpack(j['name'],bytes(j['data'])):
                        try:
                            kind,count,msg=import_one(name,b);total+=count;types.append(kind);messages.append(f'{name}: {msg}')
                        except Exception as e:
                            errors+=1;messages.append(f'{name}: {str(e)[:300] if isinstance(e,ValueError) else type(e).__name__}');log.warning('Report import failed: %s',type(e).__name__)
                        with engine.begin() as c:c.execute(update(jobs).where(jobs.c.id==j['id']).values(rows=total,message='\n'.join(messages),updated=stamp()))
                except Exception as e:errors+=1;messages.append(str(e)[:300] if isinstance(e,ValueError) else type(e).__name__)
                state='partial' if errors and types else 'failed' if errors else 'complete'
                with engine.begin() as c:c.execute(update(jobs).where(jobs.c.id==j['id']).values(state=state,kind=','.join(sorted(set(types)))[:80],rows=total,message='\n'.join(messages),updated=stamp(),data=None))
            except Exception:log.exception('Worker loop failed');stop.wait(2)
    finally:
        if lock_conn is not None:
            try:
                lock_conn.execute(sqltext('SELECT pg_advisory_unlock(15027670)'));lock_conn.commit()
            finally:lock_conn.close()

# All page reads use persisted fields and SQL filtering; no Python snapshot/reconciliation.
O=orders.c
anchor=func.coalesce(O.portal_date,O.elite_date,O.pod_date)
anchor_source=case((O.portal_date.is_not(None),'Myntra delivery'),(O.elite_date.is_not(None),'Elites delivery'),(O.pod_date.is_not(None),'POD date (provisional)'),else_='Date unavailable')
active=O.scanned_at.is_(None)
expected=or_(and_(O.portal.is_(True),func.lower(O.portal_status).in_(['ret delivered','delivered','return delivered'])),O.elite_date.is_not(None),O.pod_date.is_not(None))
return_related=or_(O.portal.is_(True),O.received.is_(True),O.elite_date.is_not(None),O.pod_date.is_not(None),and_(O.elite_type.is_not(None),O.elite_type!=''))
def conditions():
    cutoff=(today()-timedelta(days=7)).isoformat()
    missing=and_(active,expected,O.received.is_(False),O.pod_ambiguous.is_(False),anchor.is_not(None),anchor<=cutoff)
    pending=and_(active,expected,O.received.is_(False),O.pod_ambiguous.is_(False),anchor.is_not(None),anchor>cutoff)
    review=and_(active,return_related,or_(O.pod_ambiguous.is_(True),and_(expected,O.received.is_(False),anchor.is_(None)),and_(O.received.is_(True),O.receipt_date.is_(None))))
    ready=and_(active,O.ready.is_(True),O.cancelled.is_(False),O.portal.is_(False),O.pod_date.is_(None))
    cancelled=or_(O.scanned_at.is_not(None),O.cancelled.is_(True))
    return {'returns':and_(active,return_related),'missing':missing,'pending':pending,'review':review,'ready':ready,'cancelled':cancelled,'received':and_(active,O.received.is_(True))}
def detail_row(r):
    r=dict(r); a=r.get('anchor'); rec=r.get('receipt_date'); scanned=r.get('scanned_at'); age=(today()-date.fromisoformat(a)).days if a else None
    due=(date.fromisoformat(a)+timedelta(days=7)).isoformat() if a else None
    if scanned:status='Cancelled — barcode scanned'
    elif r['pod_ambiguous']:status='Review — shared POD AWB'
    elif r['received']:status='Received — late' if rec and due and rec>due else 'Received' if rec else 'Received flag — date review'
    elif r['expected']:status='Date review' if not a else 'Missing 7+ days' if age>=7 else 'Waiting within 7 days'
    elif r['ready']:status='Ready to ship'
    elif r['cancelled']:status='Cancelled — source report'
    else:status='Return / order review'
    return {k:r.get(k) for k in ['line','release','sku','brand','portal','elite','portal_forward','portal_return','elite_forward','elite_return','portal_type','portal_status','elite_status','elite_type','order_date','portal_order_date','portal_date','elite_date','receipt_date','receipt_condition','pod_date','pod_ambiguous','cancel_date','scanned_at','scan_code','scan_format','anchor','anchor_source']} | {'status':status,'age':age,'due':due,'received':r['received'],'receipt_delay_days':(date.fromisoformat(rec)-date.fromisoformat(a)).days if rec and a else None,'forward_awb':r['elite_forward'] or r['portal_forward'],'return_awb':r['elite_return'] or r['portal_return']}
def order_select():return select(orders,anchor.label('anchor'),anchor_source.label('anchor_source'),expected.label('expected'))
def query_view(view,q='',start='',end=''):
    filters=conditions()
    if view not in filters:raise ValueError('Unknown view')
    pred=[filters[view]]
    if q:
        # exact ID/AWB lookup with indexes; prefix SKU/brand for operational search.
        token=q.upper(); like=q.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%'
        pred.append(or_(O.line==token,O.release==token,O.scan_code==token,O.sku.ilike(like,escape='\\'),O.brand.ilike(like,escape='\\'),O.line.in_(select(links.c.line).where(links.c.awb==token))))
    dt=func.coalesce(func.substr(O.scanned_at,1,10),O.cancel_date) if view=='cancelled' else func.coalesce(O.order_date,O.portal_order_date) if view=='ready' else O.receipt_date if view=='received' else anchor
    if start:pred.append(dt>=start)
    if end:pred.append(dt<=end)
    return pred

def page(view,q,start,end,offset,size):
    if view=='pod':
        pred=[]
        if q:pred.append(pods.c.awb==q.upper())
        if start:pred.append(pods.c.day>=start)
        if end:pred.append(pods.c.day<=end)
        owners=select(func.count(func.distinct(links.c.line))).where(links.c.awb==pods.c.awb,links.c.role=='return').correlate(pods).scalar_subquery()
        with engine.connect() as c:
            total=c.execute(select(func.count()).select_from(pods).where(*pred)).scalar_one()
            rows=[dict(r) for r in c.execute(select(pods,owners.label('matched_lines')).where(*pred).order_by(pods.c.day.desc(),pods.c.awb).offset(offset).limit(size)).mappings()]
        for r in rows:r['status']='Matched to order — POD only' if r['matched_lines']==1 else 'Review — ambiguous' if r['matched_lines']>1 else 'Unmatched POD'
        return total,rows
    if view=='imports':
        pred=[]
        if q:pred.append(jobs.c.name.ilike('%'+q.replace('%','').replace('_','')+'%'))
        with engine.connect() as c:
            total=c.execute(select(func.count()).select_from(jobs).where(*pred)).scalar_one()
            rows=[dict(r) for r in c.execute(select(*[x for x in jobs.c if x.name not in ('data','digest')]).where(*pred).order_by(jobs.c.id.desc()).offset(offset).limit(size)).mappings()]
        return total,rows
    pred=query_view(view,q,start,end)
    with engine.connect() as c:
        total=c.execute(select(func.count()).select_from(orders).where(*pred)).scalar_one()
        rows=[detail_row(r) for r in c.execute(order_select().where(*pred).order_by(O.line).offset(offset).limit(size)).mappings()]
        if view=='cancelled':
            for row in rows:
                if not row['scanned_at']:row['status']='Cancelled — source report'
    return total,rows

def dashboard():
    with engine.connect() as c:
        counts=dict(c.execute(select(*[func.count(case((v,1))).label(k) for k,v in conditions().items()])).mappings().one())
        counts['pod']=c.execute(select(func.count()).select_from(pods)).scalar_one()
        counts['imports']=c.execute(select(func.count()).select_from(files)).scalar_one()
        counts['jobs_active']=c.execute(select(func.count()).select_from(jobs).where(jobs.c.state.in_(['queued','running']))).scalar_one()
    return counts
LINEAR={'code_128','code_39','code_93','codabar','ean_13','ean_8','itf','upc_a','upc_e','rss_14','rss_expanded','code_11','msi','industrial_2_of_5','standard_2_of_5'}
def cancel_scan(raw,fmt):
    if fmt not in LINEAR and fmt!='manual':raise ValueError('Only linear barcodes are allowed; QR/2D codes are rejected')
    token=code(raw)
    if not token:raise ValueError('Invalid barcode')
    with write_lock,engine.begin() as c:
        match=and_(O.line.in_(select(links.c.line).where(links.c.awb==token,links.c.role=='scan')),or_(O.elite_forward==token,O.portal_forward==token,O.scan_code==token))
        if fmt=='manual':match=or_(match,O.line==token,O.release==token)
        # Do not cancel by SKU, tagloop, return AWB or arbitrary 2D payload.
        stmt=select(orders).where(match).limit(3)
        if c.dialect.name=='postgresql':stmt=stmt.with_for_update()
        rs=c.execute(stmt).mappings().all()
        if not rs:raise LookupError('Barcode not found in imported orders')
        if len(rs)!=1:raise ValueError('Barcode belongs to multiple order lines; use a unique line barcode')
        r=rs[0]
        if r['scanned_at']:return {'status':'already_scanned','line':r['line'],'scanned_at':r['scanned_at']}
        if r['portal'] or r['received'] or r['pod_date'] or r['pod_ambiguous'] or r['elite_date'] or r['elite_pickup']=='yes' or (r['elite_type'] and r['elite_type'].lower() not in ('cancelled','canceled','cancel')) or not(r['ready'] or r['cancelled']):raise ValueError('Order is not an unshipped ready/cancelled parcel; no change made')
        t=datetime.now(IST).isoformat(timespec='seconds')
        c.execute(update(orders).where(O.line==r['line'],O.scanned_at.is_(None)).values(scanned_at=t,scan_code=token,scan_format=fmt,cancelled=True,ready=False))
        return {'status':'cancelled','line':r['line'],'scanned_at':t}
