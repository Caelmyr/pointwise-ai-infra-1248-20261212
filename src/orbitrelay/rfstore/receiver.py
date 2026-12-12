"""Keep wire bytes and extracted frame references in their original coordinates."""
from ..framing.contracts import Frame, Span


def install(database):
    database.execute('''CREATE TABLE IF NOT EXISTS feeds (
        contact TEXT NOT NULL REFERENCES contact_plan (name), name TEXT NOT NULL,
        rpos INTEGER NOT NULL, frame_start INTEGER, partial BLOB NOT NULL,
        escaped INTEGER NOT NULL, broken TEXT, closed INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (contact, name)
    ) WITHOUT ROWID''')
    database.execute('''CREATE TABLE IF NOT EXISTS blocks (
        contact TEXT NOT NULL, feed TEXT NOT NULL, rpos INTEGER NOT NULL,
        rstop INTEGER NOT NULL, data BLOB NOT NULL, accepted INTEGER NOT NULL,
        faults INTEGER NOT NULL, PRIMARY KEY (contact, feed, rpos),
        FOREIGN KEY (contact, feed) REFERENCES feeds (contact, name)
    ) WITHOUT ROWID''')
    database.execute('''CREATE TABLE IF NOT EXISTS received_frames (
        contact TEXT NOT NULL, feed TEXT NOT NULL, rstart INTEGER NOT NULL,
        rstop INTEGER NOT NULL, channel INTEGER NOT NULL, counter INTEGER NOT NULL,
        tick INTEGER NOT NULL, item_index INTEGER NOT NULL, part_count INTEGER NOT NULL, part BLOB NOT NULL,
        PRIMARY KEY (contact, feed, rstart),
        FOREIGN KEY (contact, feed) REFERENCES feeds (contact, name)
    ) WITHOUT ROWID''')
    database.execute('''CREATE INDEX IF NOT EXISTS received_by_sequence
        ON received_frames (contact, feed, counter, rstart)''')
    database.execute('''CREATE TABLE IF NOT EXISTS rejected_frames (
        contact TEXT NOT NULL, feed TEXT NOT NULL, rstart INTEGER NOT NULL,
        rstop INTEGER NOT NULL, reason TEXT NOT NULL,
        PRIMARY KEY (contact, feed, rstart),
        FOREIGN KEY (contact, feed) REFERENCES feeds (contact, name)
    ) WITHOUT ROWID''')


def store_frame(database, contact, frame):
    span = frame.span
    database.execute('INSERT INTO received_frames VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                     (contact, span.feed, span.start, span.stop, frame.channel, frame.counter,
                      frame.tick, frame.index, frame.count, frame.data))


def store_fault(database, contact, span, reason):
    database.execute('INSERT INTO rejected_frames VALUES (?, ?, ?, ?, ?)',
                     (contact, span.feed, span.start, span.stop, reason))


def frame_in(row):
    return Frame(row['channel'], row['counter'], row['tick'], row['item_index'], row['part_count'],
                 row['part'], Span(row['feed'], row['rstart'], row['rstop']))


def byte_slice(database, contact, feed, start, stop):
    rows = database.execute('''SELECT rpos, rstop, data FROM blocks
        WHERE contact = ? AND feed = ? AND rpos < ? AND rstop > ? ORDER BY rpos''',
                            (contact, feed, stop, start))
    return b''.join(row['data'][max(start, row['rpos']) - row['rpos']:
                               min(stop, row['rstop']) - row['rpos']] for row in rows)
