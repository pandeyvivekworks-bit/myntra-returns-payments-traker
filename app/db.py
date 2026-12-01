import os
import logging, time
from sqlalchemy.exc import OperationalError
from sqlalchemy import create_engine, MetaData, Table, Column, Integer, String, Text, LargeBinary, UniqueConstraint, Index, DateTime
from sqlalchemy.orm import sessionmaker
from datetime import datetime, timezone
url=os.getenv('DATABASE_URL','sqlite:///returnledger.db')
if url.startswith('postgres://'): url=url.replace('postgres://','postgresql+psycopg://',1)
if url.startswith('postgresql://'): url=url.replace('postgresql://','postgresql+psycopg://',1)
engine=create_engine(url, pool_pre_ping=True, connect_args={'check_same_thread':False} if url.startswith('sqlite') else {'connect_timeout':5} if url.startswith('postgresql') else {})
meta=MetaData()
imports=Table('imports',meta,Column('id',Integer,primary_key=True),Column('scope',String(120),nullable=False),Column('name',Text,nullable=False),Column('digest',String(64),nullable=False),Column('kind',String(80)),Column('rows',Integer,default=0),Column('created',String(40)),Column('data',LargeBinary,nullable=False),UniqueConstraint('scope','digest'))
evidence=Table('evidence',meta,Column('id',Integer,primary_key=True),Column('scope',String(120),nullable=False,index=True),Column('import_id',Integer,nullable=False,index=True),Column('row_no',Integer),Column('kind',String(80)),Column('payload',Text,nullable=False))
claims=Table('claims',meta,Column('id',Integer,primary_key=True),Column('scope',String(120),nullable=False),Column('case_key',String(200),nullable=False),Column('status',String(40)),Column('ticket',String(120)),Column('note',Text),Column('updated',String(40)),UniqueConstraint('scope','case_key'))
batch_attempts=Table('batch_attempts',meta,Column('id',Integer,primary_key=True),Column('scope',String(120),nullable=False,index=True),Column('day',String(10),nullable=False,index=True),Column('name',Text),Column('status',String(30)),Column('rows',Integer),Column('created',String(40)))
def _startup_retryable(exc):
    original = exc.orig
    state = getattr(original, 'sqlstate', None) or getattr(original, 'pgcode', None)
    if state:
        return state in {'57P03', '08001', '08006'}
    message = str(original).lower()
    return any(part in message for part in (
        'the database system is not yet accepting connections',
        'the database system is starting up',
        'the database system is in recovery mode',
        'connection refused',
        'connection timed out',
    ))

def init():
    # Do not silently fall back to SQLite or retry permanent authentication errors.
    if engine.dialect.name != 'postgresql':
        return meta.create_all(engine)
    deadline = time.monotonic() + 60
    for attempt in range(1, 9):
        try:
            return meta.create_all(engine)
        except OperationalError as exc:
            remaining = deadline - time.monotonic()
            if not _startup_retryable(exc) or attempt == 8 or remaining <= 0:
                raise
            logging.getLogger('returnledger.db').warning(
                'PostgreSQL not ready; retrying initialization (attempt %s/8)', attempt)
            time.sleep(min(3, remaining))
def now():return datetime.now(timezone.utc).isoformat()
