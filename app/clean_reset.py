"""Archive the active workspace in one transaction, with dry-run default.
Run only after uploads are finished. No schema/configuration or source files deleted.
"""
import argparse
from datetime import datetime
from zoneinfo import ZoneInfo
from sqlalchemy import select, func, update
from app.db import engine, imports, evidence, claims, batch_attempts
TABLES=(evidence,claims,batch_attempts,imports)
def archive_workspace(scope='seller-27670',apply=False):
    if scope!='seller-27670':raise ValueError('This reset only supports the active TWINS workspace')
    archive='archive-'+scope+'-'+datetime.now(ZoneInfo('Asia/Kolkata')).strftime('%Y%m%d-%H%M%S')
    with engine.begin() as c:
        # Prevent concurrent writes during the short archival transaction on PostgreSQL.
        if apply and c.dialect.name=='postgresql':
            from sqlalchemy import text
            c.execute(text('LOCK TABLE evidence, claims, batch_attempts, imports IN SHARE ROW EXCLUSIVE MODE'))
        def count(t,s):return c.execute(select(func.count()).select_from(t).where(t.c.scope==s)).scalar_one()
        before={t.name:count(t,scope) for t in TABLES}
        if apply and any(before.values()):
            if any(count(t,archive) for t in TABLES):raise RuntimeError('Archive workspace already exists; try again')
            for t in TABLES:c.execute(update(t).where(t.c.scope==scope).values(scope=archive))
            for t in TABLES:
                if count(t,scope)!=0 or count(t,archive)!=before[t.name]:raise RuntimeError('Archive verification failed; rolled back')
        return {'mode':'APPLY' if apply else 'DRY RUN','scope':scope,'archive':archive if any(before.values()) else None,'before':before,'remaining':{t.name:count(t,scope) for t in TABLES}}
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--scope',default='seller-27670');p.add_argument('--apply',action='store_true');a=p.parse_args()
    import json
    print(json.dumps(archive_workspace(a.scope,a.apply),indent=2))
    if a.apply:print('Archive complete. Restart service to clear caches before fresh import.')
