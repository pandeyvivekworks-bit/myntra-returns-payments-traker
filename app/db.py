import os
from sqlalchemy import create_engine, MetaData, Table, Column, Integer, String, Text, LargeBinary, UniqueConstraint, Index, DateTime
from sqlalchemy.orm import sessionmaker
from datetime import datetime, timezone
url=os.getenv('DATABASE_URL','sqlite:///returnledger.db')
if url.startswith('postgres://'): url=url.replace('postgres://','postgresql+psycopg://',1)
if url.startswith('postgresql://'): url=url.replace('postgresql://','postgresql+psycopg://',1)
engine=create_engine(url, pool_pre_ping=True, connect_args={'check_same_thread':False} if url.startswith('sqlite') else {})
meta=MetaData()
imports=Table('imports',meta,Column('id',Integer,primary_key=True),Column('scope',String(120),nullable=False),Column('name',Text,nullable=False),Column('digest',String(64),nullable=False),Column('kind',String(80)),Column('rows',Integer,default=0),Column('created',String(40)),Column('data',LargeBinary,nullable=False),UniqueConstraint('scope','digest'))
evidence=Table('evidence',meta,Column('id',Integer,primary_key=True),Column('scope',String(120),nullable=False,index=True),Column('import_id',Integer,nullable=False,index=True),Column('row_no',Integer),Column('kind',String(80)),Column('payload',Text,nullable=False))
claims=Table('claims',meta,Column('id',Integer,primary_key=True),Column('scope',String(120),nullable=False),Column('case_key',String(200),nullable=False),Column('status',String(40)),Column('ticket',String(120)),Column('note',Text),Column('updated',String(40)),UniqueConstraint('scope','case_key'))
batch_attempts=Table('batch_attempts',meta,Column('id',Integer,primary_key=True),Column('scope',String(120),nullable=False,index=True),Column('day',String(10),nullable=False,index=True),Column('name',Text),Column('status',String(30)),Column('rows',Integer),Column('created',String(40)))
def init(): meta.create_all(engine)
def now():return datetime.now(timezone.utc).isoformat()
