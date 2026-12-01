from app.marketplace import select_evidence
from app.importer import classify,normalize
from app.pipeline import scope_settlements

def test_marketplace_separates_same_awb_and_unknown_pod():
    m={'platform':'myntra','source':'orders','ids':{'fwd':'X'}};f={'platform':'flipkart','source':'orders','ids':{'fwd':'X'}};p={'platform':'unknown','source':'pod','ids':{'fwd':'X'}}
    assert select_evidence([m,p],'myntra')==[m,p]
    assert select_evidence([m,f,p],'myntra')==[m]
    assert select_evidence([m,f,p],'flipkart')==[f]
    assert select_evidence([m,f,p],'all')==[m,f,p]

def test_cost_sheet_not_a_payment():
    h=['sku','calculated_on_self_cost','user_defined_self_cost'];assert classify(h)=='sku_cost'
    r=normalize('sku_cost',dict(zip(h,['A','200.50','199.00'])));assert r['calculated_self_cost']==20050 and r['user_defined_self_cost']==19900 and r['ids']=={}

def test_archive_twins_payout_scope():
    a={'elites_alias':'MY_Twinslady'};b={'elites_alias':'OTHER'};assert scope_settlements([a,b],'archive-seller-27670-20261201-000000')==[a]

def test_reset_archive_transaction(monkeypatch, tmp_path):
    from sqlalchemy import create_engine, insert, select, func
    from app.db import meta, imports, evidence, claims, batch_attempts
    from app import clean_reset
    db=create_engine('sqlite:///'+str(tmp_path/'reset.sqlite'))
    meta.create_all(db);monkeypatch.setattr(clean_reset,'engine',db)
    with db.begin() as c:
        c.execute(insert(imports).values(scope='seller-27670',name='example.xlsx',digest='a',data=b'a'))
        c.execute(insert(evidence).values(scope='seller-27670',import_id=1,payload='{}'))
        c.execute(insert(claims).values(scope='seller-27670',case_key='a'))
        c.execute(insert(batch_attempts).values(scope='seller-27670',day='2026-05-01',name='example.xlsx',status='saved'))
    d=clean_reset.archive_workspace(); assert d['remaining']['evidence']==1
    d=clean_reset.archive_workspace(apply=True);assert all(x==0 for x in d['remaining'].values())
    with db.connect() as c:
        for t in clean_reset.TABLES:assert c.execute(select(func.count()).select_from(t).where(t.c.scope==d['archive'])).scalar_one()==1
