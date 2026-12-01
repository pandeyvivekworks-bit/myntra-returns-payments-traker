"""Recover R12 fields from existing retained sources. Dry-run unless --apply."""
import argparse,json
from collections import Counter
from sqlalchemy import select,update
from app.db import engine,imports,evidence
from app.importer import rows_for,classify,normalize,val,tracking_pod
KINDS=('elites','monthly','portal_payment')

def backfill(scope,apply=False):
    if scope.startswith('archive-'):raise ValueError('Archive is read-only for backfill')
    counts=Counter()
    with engine.connect() as c:
        files=list(c.execute(select(imports.c.id,imports.c.name).where(imports.c.scope==scope)))
    for fid,name in files:
        if not name.lower().endswith(('.csv','.xlsx')):continue
        with engine.begin() as c:
            stored=list(c.execute(select(evidence.c.id,evidence.c.row_no,evidence.c.kind,evidence.c.payload).where(evidence.c.scope==scope,evidence.c.import_id==fid,evidence.c.kind.in_(KINDS))))
            if not stored:continue
            old={(r.row_no,r.kind):r for r in stored}
            if len(old)!=len(stored):raise RuntimeError(f'Ambiguous stored source rows for file {fid}')
            data=c.execute(select(imports.c.data).where(imports.c.id==fid,imports.c.scope==scope)).scalar_one();n=0
            for h,rows in rows_for(name,data):
                kind='pod' if tracking_pod(name,h) else classify(h)
                for raw in rows:
                    if not any(val(v) for v in raw.values()):continue
                    n+=1
                    r=old.get((n,kind))
                    if r is None:continue
                    p=json.loads(r.payload);new=normalize(kind,raw)
                    if p.get('ids')!=new.get('ids') or (kind=='portal_payment' and p.get('row_fingerprint')!=new.get('row_fingerprint')) or (kind!='portal_payment' and p.get('order_date')!=new.get('order_date')):
                        counts['identity_conflict_skipped']+=1;continue
                    changed=False
                    for field in ('invoice_no','payment_ref','financial_fields'):
                        if new.get(field) and not p.get(field):p[field]=new[field];counts[field]+=1;changed=True
                    if kind=='elites':
                        oldtx=p.get('transactions',[]);newtx=new.get('transactions',[])
                        sig=lambda t:(t.get('utr'),t.get('amount'),t.get('date'),t.get('slot'))
                        if [sig(t) for t in oldtx]==[sig(t) for t in newtx]:
                            for a,b in zip(oldtx,newtx):
                                if b.get('charges') and not a.get('charges'):a['charges']=b['charges'];counts['transaction_charges']+=1;changed=True
                        elif newtx:counts['transaction_conflict_skipped']+=1
                    if changed:
                        counts['evidence_rows_changed']+=1
                        if apply:
                            result=c.execute(update(evidence).where(evidence.c.id==r.id,evidence.c.scope==scope,evidence.c.payload==r.payload).values(payload=json.dumps(p,ensure_ascii=False)))
                            if result.rowcount!=1:raise RuntimeError('Concurrent evidence update; stop imports and retry')
    return dict(counts)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--scope',required=True);p.add_argument('--apply',action='store_true');a=p.parse_args();print('APPLY' if a.apply else 'DRY RUN',backfill(a.scope,a.apply));
    if a.apply:print('Restart the web service to refresh cached snapshots.')
