"""Persistent record of backup evidence adopted into the operative trajectory."""
from ..contact.contracts import identifier
from ..store import RelayError
from .contracts import AdoptionRequest


def install(database):
    database.execute('''CREATE TABLE IF NOT EXISTS repair_adoptions (
        contact TEXT NOT NULL, repair TEXT NOT NULL, lane TEXT NOT NULL, feed TEXT NOT NULL,
        req_start INTEGER NOT NULL, req_stop INTEGER NOT NULL, digest TEXT NOT NULL,
        ordinal INTEGER NOT NULL, result TEXT NOT NULL,
        PRIMARY KEY (contact, repair)
    ) WITHOUT ROWID''')
    database.execute('''CREATE TABLE IF NOT EXISTS repair_frames (
        contact TEXT NOT NULL, counter INTEGER NOT NULL, repair TEXT NOT NULL,
        feed TEXT NOT NULL, rstart INTEGER NOT NULL,
        PRIMARY KEY (contact, counter),
        FOREIGN KEY (contact, repair) REFERENCES repair_adoptions (contact, repair),
        FOREIGN KEY (contact, feed, rstart) REFERENCES received_frames (contact, feed, rstart)
    ) WITHOUT ROWID''')


def stored(database, contact, request):
    row = database.execute('SELECT * FROM repair_adoptions WHERE contact = ? AND repair = ?',
                           (contact, request.repair)).fetchone()
    if row is None:
        return None
    if row['digest'] != request.digest():
        raise RelayError('repair identifier is already committed to a different request', 409)
    return row


def next_ordinal(database, contact):
    row = database.execute('SELECT COALESCE(MAX(ordinal), 0) + 1 AS ordinal FROM repair_adoptions'
                           ' WHERE contact = ?', (contact,)).fetchone()
    return row['ordinal']


def save(database, contact, request, ordinal, result, frames):
    database.execute('''INSERT INTO repair_adoptions
        (contact, repair, lane, feed, req_start, req_stop, digest, ordinal, result)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                     (contact, request.repair, request.lane, request.feed, request.requested.start,
                      request.requested.stop, request.digest(), ordinal, result))
    database.executemany('''INSERT INTO repair_frames (contact, counter, repair, feed, rstart)
        VALUES (?, ?, ?, ?, ?)''',
                         [(contact, frame.counter, request.repair, frame.span.feed, frame.span.start)
                          for frame in frames])


def adopted_frame_refs(database, contact):
    return database.execute('SELECT feed, rstart FROM repair_frames WHERE contact = ? ORDER BY counter',
                            (contact,)).fetchall()


def parse_request(contact, payload):
    return AdoptionRequest.parse(contact, payload)
