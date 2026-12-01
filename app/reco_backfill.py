"""Backfill only missing Reco Order Status / settlement alias from retained original files.
Dry-run by default; run when no imports are active, then restart web service after apply.
"""
import argparse,json
from collections import Counter
from sqlalchemy import select,update
from app.db import engine,imports,evidence
from app.importer import rows_for,classify,normalize,val

def backfill(scope,apply=False):
    counts=Counter()
    with engine.connect() as c:
        files=list(c.execute(select(imports.c.id,imports.c.name).where(imports.c.scope==scope)))
    for fid,name in files:
        if not name.lower().endswith('.xlsx'):continue
        with engine.begin() as c:
            stored=list(c.execute(select(evidence.c.id,evidence.c.row_no,evidence.c.kind,evidence.c.payload).where(evidence.c.scope==scope,evidence.c.import_id==fid,evidence.c.kind.in_(['monthly','elites_settlement']))))
            if not stored:continue
            old={(r.row_no,r.kind):r for r in stored}
            if len(old)!=len(stored):raise RuntimeError(f'Ambiguous source rows in file {fid}')
            data=c.execute(select(imports.c.data).where(imports.c.id==fid,imports.c.scope==scope)).scalar_one()
            n=0
            for h,rows in rows_for(name,data):
                kind=classify(h)
                for raw in rows:
                    if not any(val(v) for v in raw.values()):continue
                    n+=1
                    r=old.get((n,kind))
                    if r is None:continue
                    p=json.loads(r.payload); new=normalize(kind,raw)
                    field='reco_order_status' if kind=='monthly' else 'alias'
                    if not new.get(field) or p.get(field)==new[field]:continue
                    # Require matching source identity and amount/date where applicable.
                    if p.get('ids')!=new.get('ids') or (kind=='monthly' and p.get('order_date')!=new.get('order_date')) or (kind=='elites_settlement' and (p.get('utr'),p.get('amount'),p.get('date'))!=(new.get('utr'),new.get('amount'),new.get('date'))):
                        counts['identity_conflict_skipped']+=1;continue
                    if p.get(field):counts['existing_value_conflict_skipped']+=1;continue
                    p[field]=new[field];counts[field]+=1
                    if apply:c.execute(update(evidence).where(evidence.c.id==r.id,evidence.c.scope==scope,evidence.c.payload==r.payload).values(payload=json.dumps(p,ensure_ascii=False)))
    return dict(counts)
if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--scope',required=True);parser.add_argument('--apply',action='store_true');args=parser.parse_args()
    if args.scope.startswith('archive-'):parser.error('Archive is read-only for this maintenance command')
    print('APPLY' if args.apply else 'DRY RUN',backfill(args.scope,args.apply))
    if args.apply:print('Restart web service to invalidate in-memory reconciliation cache.')
