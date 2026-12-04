"""R15 focused seller operations. Legacy tables remain untouched."""
import os, secrets, io, threading, re, csv
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Request, Depends, UploadFile, File, Query
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel
from sqlalchemy import select
from app.db import engine,init
from app import returns15 as r
from starlette.concurrency import run_in_threadpool
USER=os.getenv('ADMIN_USER','admin'); PASSWORD=os.getenv('ADMIN_PASSWORD',''); DEMO=os.getenv('DEMO_MODE')=='1' and not os.getenv('RAILWAY_ENVIRONMENT')
if not PASSWORD and not DEMO:raise RuntimeError('Set ADMIN_PASSWORD (or DEMO_MODE=1 for local testing only)')
if PASSWORD and len(PASSWORD)<12:raise RuntimeError('ADMIN_PASSWORD must be 12+ characters')
if os.getenv('RAILWAY_ENVIRONMENT') and not os.getenv('DATABASE_URL'):raise RuntimeError('PostgreSQL DATABASE_URL required on Railway')
@asynccontextmanager
async def lifespan(app):
    init()
    if engine.dialect.name=='sqlite':
        with engine.connect() as c:c.exec_driver_sql('PRAGMA journal_mode=WAL');c.commit()
    r.stop.clear();r.wake.clear();t=threading.Thread(target=r.worker,daemon=True,name='returnledger-import');t.start()
    yield
    r.stop.set();r.wake.set();t.join(timeout=3)
app=FastAPI(title='ReturnLedger R15.4',docs_url=None,redoc_url=None,openapi_url=None,lifespan=lifespan)
app.mount('/static',StaticFiles(directory=Path(__file__).parent/'static'),name='static')
security=HTTPBasic(auto_error=False)
def auth(c:HTTPBasicCredentials=Depends(security)):
    if DEMO and not PASSWORD:return 'demo'
    if not c or not secrets.compare_digest(c.username.encode(),USER.encode()) or not secrets.compare_digest(c.password.encode(),PASSWORD.encode()):raise HTTPException(401,'Authentication required',headers={'WWW-Authenticate':'Basic realm="ReturnLedger"'})
    return USER
@app.middleware('http')
async def guard(req:Request,call_next):
    if req.method in ('POST','PUT','PATCH','DELETE') and req.headers.get('x-returnledger')!='1':return JSONResponse({'detail':'Required same-origin request header'},403)
    out=await call_next(req)
    out.headers.update({'X-Content-Type-Options':'nosniff','X-Frame-Options':'DENY','Referrer-Policy':'no-referrer','Cache-Control':'private, max-age=86400' if req.url.path.startswith('/static/r15.') else 'no-store','Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'",'Permissions-Policy':'camera=(self), microphone=(), geolocation=()'})
    return out
@app.get('/health')
def health():
    with engine.connect() as c:c.execute(select(1))
    return {'status':'ok'}
@app.get('/',response_class=HTMLResponse)
def home(_=Depends(auth)):return HTMLResponse((Path(__file__).parent/'index.html').read_text(encoding='utf-8'))
@app.get('/api/scopes')
def scopes(_=Depends(auth)):return [r.SCOPE]
@app.get('/api/dashboard')
def dashboard(_=Depends(auth)):return r.dashboard()
@app.get('/api/page/{view}')
def page(view:str,q:str=Query('',max_length=100),from_date:str='',to_date:str='',series:str=Query('',max_length=10),page:int=Query(1,ge=1,le=100000),size:int=Query(20,ge=1,le=100),_=Depends(auth)):
    if any(v and r.day(v)!=v for v in (from_date,to_date)) or (from_date and to_date and from_date>to_date):raise HTTPException(400,'Invalid date range')
    try:total,rows=r.page(view,q.strip(),from_date,to_date,(page-1)*size,size,series)
    except ValueError as e:raise HTTPException(400,str(e))
    return {'total':total,'page':page,'size':size,'rows':rows}
@app.post('/api/import',status_code=202)
async def upload(file:UploadFile=File(...),_=Depends(auth)):
    name=Path((file.filename or '').replace('\\','/')).name[:240]
    if not name.lower().endswith(('.csv','.xlsx','.zip')):raise HTTPException(415,'Only CSV/XLSX/ZIP reports accepted')
    try:b=await file.read(r.MAX_FILE+1)
    finally:await file.close()
    if len(b)>r.MAX_FILE:raise HTTPException(413,'45 MiB upload limit')
    if not b:raise HTTPException(400,'Empty upload')
    jid,dup=await run_in_threadpool(r.enqueue,name,b)
    return {'id':jid,'duplicate':dup,'status':'queued' if not dup else 'existing'}
@app.get('/api/jobs/{jid}')
def job(jid:int,_=Depends(auth)):
    with engine.connect() as c:row=c.execute(select(*[x for x in r.jobs.c if x.name not in ('data','digest')]).where(r.jobs.c.id==jid)).mappings().first()
    if not row:raise HTTPException(404,'Job not found')
    return dict(row)
class Scan(BaseModel):
    barcode:str
    format:str='manual'
@app.post('/api/cancel/scan')
def scan(s:Scan,_=Depends(auth)):
    try:return r.cancel_scan(s.barcode,s.format)
    except LookupError as e:raise HTTPException(404,str(e))
    except ValueError as e:raise HTTPException(409,str(e))
@app.get('/api/export/{view}')
def export(view:str,q:str=Query('',max_length=100),from_date:str='',to_date:str='',series:str=Query('',max_length=10),_=Depends(auth)):
    if view not in {*r.conditions(),'pod','imports'}:raise HTTPException(400,'Unknown view')
    if any(v and r.day(v)!=v for v in (from_date,to_date)) or (from_date and to_date and from_date>to_date):raise HTTPException(400,'Invalid dates')
    if series not in ('','MYS','MYR','MYE','OTHER','UNKNOWN'):raise HTTPException(400,'Unknown AWB series')
    def stream():
        yield '\ufeff';offset=0; keys=None
        while True:
            total,rows=r.page(view,q,from_date,to_date,offset,100,series)
            if not rows:break
            f=io.StringIO();w=csv.writer(f)
            if keys is None:keys=list(rows[0]);w.writerow(keys)
            def safe(v):
                s='' if v is None else str(v)
                return "'"+s if s.lstrip().startswith(('=','+','-','@')) else s
            for row in rows:w.writerow([safe(row.get(k)) for k in keys])
            yield f.getvalue();offset+=len(rows)
            if offset>=total:break
    return StreamingResponse(stream(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':f'attachment; filename="returnledger_{view}.csv"'})
