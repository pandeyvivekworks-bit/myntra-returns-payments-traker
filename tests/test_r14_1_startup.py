from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from sqlalchemy.exc import OperationalError
from app import db

class PgError(Exception):
    def __init__(self, state, msg='test'):
        super().__init__(msg)
        self.sqlstate = state

def error(state, message='test'):
    return OperationalError(None, None, PgError(state, message))

@pytest.fixture
def pg(monkeypatch):
    monkeypatch.setattr(db, 'engine', SimpleNamespace(dialect=SimpleNamespace(name='postgresql')))
    monkeypatch.setattr(db.time, 'sleep', Mock())
    monkeypatch.setattr(db.time, 'monotonic', lambda: 0)
    m = Mock()
    monkeypatch.setattr(db.meta, 'create_all', m)
    return m

def test_recovers_after_startup_rejection(pg):
    pg.side_effect = [error('57P03'), error(None, 'the database system is not yet accepting connections'), None]
    db.init()
    assert pg.call_count == 3
    assert db.time.sleep.call_count == 2

def test_retry_is_bounded(pg):
    pg.side_effect = error('57P03')
    with pytest.raises(OperationalError): db.init()
    assert pg.call_count == 8

def test_bad_password_or_full_disk_not_retried(pg):
    for state in ('28P01', '53100'):
        pg.reset_mock()
        pg.side_effect = error(state)
        with pytest.raises(OperationalError): db.init()
        assert pg.call_count == 1

def test_sqlite_unchanged(pg, monkeypatch):
    monkeypatch.setattr(db, 'engine', SimpleNamespace(dialect=SimpleNamespace(name='sqlite')))
    db.init()
    assert pg.call_count == 1
    assert db.time.sleep.call_count == 0
