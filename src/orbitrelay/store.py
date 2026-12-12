"""SQLite transactions for concurrent HTTP and terminal relay clients."""
from contextlib import contextmanager
import sqlite3


class RelayError(ValueError):
    def __init__(self, text, status=400):
        super().__init__(text)
        self.status = status


@contextmanager
def open_db(path):
    database = sqlite3.connect(path, isolation_level=None)
    try:
        database.row_factory = sqlite3.Row
        database.execute('PRAGMA foreign_keys = ON')
        yield database
    finally:
        database.close()


@contextmanager
def atomic(database, *, write=True):
    database.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
    try:
        yield
        database.commit()
    except BaseException:
        database.rollback()
        raise
