"""Select a marketplace before reconciliation; unknown PODs never cross known markets."""
from collections import defaultdict

def select_evidence(rows, marketplace='all'):
    if marketplace in ('','all'): return rows
    known={r.get('platform') for r in rows if r.get('platform') not in ('',None,'unknown')}
    owners=defaultdict(set)
    if len(known)>1:
        for r in rows:
            if r.get('platform') in known:
                for role,awb in r.get('ids',{}).items():
                    if role in ('fwd','reverse'): owners[str(awb).upper()].add(r['platform'])
    out=[]
    for r in rows:
        if r.get('platform')==marketplace: out.append(r)
        elif r.get('source')=='pod' and r.get('platform')=='unknown':
            ids=r.get('ids',{}); awb=next(iter(ids.values()),'')
            # With one marketplace in the workspace keep unmatched PODs visible.
            if known=={marketplace} or owners[str(awb).upper()]=={marketplace}:out.append(r)
    return out
