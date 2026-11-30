import argparse,json
from pathlib import Path
from app.db import init
from app.importer import ingest
from app.reconcile import snapshot
p=argparse.ArgumentParser();p.add_argument('action',choices=['import','verify']);p.add_argument('--scope',default='seller-27670');p.add_argument('--file');a=p.parse_args();init()
if a.action=='import':
 f=Path(a.file);print(json.dumps(ingest(a.scope,f.name,f.read_bytes()),indent=2),flush=True)
s=snapshot(a.scope);print(json.dumps({k:len(v) for k,v in s.items()},indent=2),flush=True)
