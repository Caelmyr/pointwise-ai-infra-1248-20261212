"""Application acknowledgments record what the separate renderer consumed."""
import json

from ..contact.contracts import Range
from ..store import RelayError
from .contracts import Cursor, encoded


def install(database):
    database.execute('''CREATE TABLE IF NOT EXISTS renderer (
        contact TEXT NOT NULL REFERENCES contact_plan (name), lane TEXT NOT NULL,
        first_tick INTEGER NOT NULL, after_tick INTEGER NOT NULL, cursor INTEGER NOT NULL, epoch INTEGER NOT NULL,
        PRIMARY KEY (contact, lane)
    ) WITHOUT ROWID''')
    database.execute('''CREATE TABLE IF NOT EXISTS offers (
        contact TEXT NOT NULL, lane TEXT NOT NULL, batch TEXT NOT NULL, epoch INTEGER NOT NULL,
        first_tick INTEGER NOT NULL, after_tick INTEGER NOT NULL, data TEXT NOT NULL, evidence TEXT,
        stale INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (contact, lane, batch),
        FOREIGN KEY (contact, lane) REFERENCES renderer (contact, lane)
    ) WITHOUT ROWID''')
    columns = {row['name'] for row in database.execute('PRAGMA table_info(offers)')}
    if 'stale' not in columns:
        database.execute('ALTER TABLE offers ADD COLUMN stale INTEGER NOT NULL DEFAULT 0')
    database.execute('''CREATE TABLE IF NOT EXISTS applied_pages (
        ordinal INTEGER PRIMARY KEY, contact TEXT NOT NULL, lane TEXT NOT NULL, batch TEXT NOT NULL,
        UNIQUE (contact, lane, batch), FOREIGN KEY (contact, lane, batch) REFERENCES offers (contact, lane, batch)
    )''')
    database.execute('''CREATE INDEX IF NOT EXISTS applied_by_lane ON applied_pages (contact, lane, ordinal)''')


def fetch(database, contact, lane):
    row = database.execute('SELECT * FROM renderer WHERE contact = ? AND lane = ?', (contact, lane)).fetchone()
    if row is None:
        raise RelayError(f'replay lane {lane} does not exist', 404)
    return Cursor(contact, lane, Range(row['first_tick'], row['after_tick']), row['cursor'], row['epoch'])


def offer(database, cursor, batch, page):
    database.execute('''INSERT OR IGNORE INTO offers
        (contact, lane, batch, epoch, first_tick, after_tick, data) VALUES (?, ?, ?, ?, ?, ?, ?)''',
                     (cursor.contact, cursor.lane, batch, cursor.epoch, page['start'], page['stop'], encoded(page)))


def load_offer(database, contact, lane, batch):
    row = database.execute('SELECT * FROM offers WHERE (contact, lane, batch) = (?, ?, ?)',
                           (contact, lane, batch)).fetchone()
    if row is None:
        raise RelayError('batch was not delivered on this lane', 409)
    return row


def persist_application(database, cursor, record):
    batch = record['batch']
    after = record['after_tick']
    receipt = {'pass': cursor.contact, 'lane': cursor.lane, 'batch': batch, 'epoch': record['epoch'],
               'start': record['first_tick'], 'stop': after, 'next': after}
    database.execute('UPDATE renderer SET cursor = ? WHERE contact = ? AND lane = ?',
                     (after, cursor.contact, cursor.lane))
    database.execute('UPDATE offers SET evidence = ? WHERE (contact, lane, batch) = (?, ?, ?)',
                     (encoded(receipt), cursor.contact, cursor.lane, batch))
    database.execute('INSERT INTO applied_pages (contact, lane, batch) VALUES (?, ?, ?)',
                     (cursor.contact, cursor.lane, batch))
    return receipt


def applications(database, cursor, *, after, limit):
    rows = database.execute('''SELECT p.ordinal, o.data, o.evidence FROM applied_pages AS p JOIN offers AS o
        USING (contact, lane, batch) WHERE p.contact = ? AND p.lane = ? AND p.ordinal > ?
        ORDER BY p.ordinal LIMIT ?''', (cursor.contact, cursor.lane, after, limit + 1)).fetchall()
    selected = [{'ordinal': row['ordinal'], 'page': json.loads(row['data']),
                 'receipt': json.loads(row['evidence'])} for row in rows[:limit]]
    return {'lane': cursor.lane, 'pages': selected, 'after': selected[-1]['ordinal'] if len(rows) > limit else None}


def invalidate_offers(database, contact, changed):
    """Quarantine delivered-but-unconfirmed pages whose evidence a repair rewrote."""
    invalidated = []
    for interval in changed:
        rows = database.execute('''SELECT lane, batch FROM offers
            WHERE contact = ? AND evidence IS NULL AND stale = 0
                AND first_tick < ? AND after_tick > ?''',
                                (contact, interval.stop, interval.start)).fetchall()
        for row in rows:
            database.execute('''UPDATE offers SET stale = 1
                WHERE contact = ? AND lane = ? AND batch = ?''', (contact, row['lane'], row['batch']))
            invalidated.append({'lane': row['lane'], 'batch': row['batch']})
    return invalidated
