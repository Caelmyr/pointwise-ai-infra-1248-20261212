"""Receive offset-bound fragments and recover the scanner across connections."""
from ..contact.contracts import identifier
from ..contact.service import inspect_frame
from ..framing.contracts import Frame
from ..framing.service import Scanner
from ..store import RelayError
from .contracts import Append, FeedWindow
from .receiver import byte_slice, frame_in, install, store_fault, store_frame


def _head(database, contact, feed):
    return database.execute('SELECT * FROM feeds WHERE contact = ? AND name = ?',
                            (contact, feed)).fetchone()


def _scanner(feed, head):
    if head is None:
        return Scanner(feed)
    return Scanner(feed, head['rpos'], head['frame_start'], head['partial'], head['escaped'], head['broken'])


def _append_head(database, contact, scanner):
    database.execute('''INSERT INTO feeds (contact, name, rpos, frame_start, partial, escaped, broken)
        VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (contact, name) DO UPDATE SET
        rpos=excluded.rpos, frame_start=excluded.frame_start, partial=excluded.partial,
        escaped=excluded.escaped, broken=excluded.broken''', (contact, scanner.feed, *scanner.checkpoint()))


def _record(database, contact, events):
    accepted = faults = 0
    for event in events:
        rejected = inspect_frame(contact, event) if isinstance(event, Frame) else event.reason
        if rejected:
            store_fault(database, contact.name, event.span, rejected)
            faults += 1
        else:
            store_frame(database, contact.name, event)
            accepted += 1
    return accepted, faults


def append(database, contact, payload):
    chunk = Append.parse(payload)
    head = _head(database, contact.name, chunk.feed)
    position = head['rpos'] if head else 0
    if chunk.offset < position:
        row = database.execute('''SELECT * FROM blocks WHERE contact = ? AND feed = ? AND rpos = ?''',
                               (contact.name, chunk.feed, chunk.offset)).fetchone()
        if row is None or row['data'] != chunk.data:
            raise RelayError('byte retry differs from the recorded append', 409)
        return {'feed': chunk.feed, 'next_offset': position, 'accepted': row['accepted'],
                'faults': row['faults'], 'replayed': True}
    if chunk.offset != position or (head and head['closed']):
        raise RelayError(f'feed cannot append at {chunk.offset}; its cursor is {position}', 409)
    scanner = _scanner(chunk.feed, head)
    events = scanner.feed_bytes(chunk.data)
    _append_head(database, contact.name, scanner)
    accepted, faults = _record(database, contact, events)
    database.execute('INSERT INTO blocks VALUES (?, ?, ?, ?, ?, ?, ?)',
                     (contact.name, chunk.feed, chunk.offset, scanner.offset, chunk.data, accepted, faults))
    return {'feed': chunk.feed, 'next_offset': scanner.offset, 'accepted': accepted,
            'faults': faults, 'replayed': False}


def close(database, contact, payload):
    feed = identifier(payload.get('feed'), 'feed')
    head = _head(database, contact.name, feed)
    if head is None:
        raise RelayError('unknown receiver feed', 404)
    if not head['closed']:
        scanner = _scanner(feed, head)
        fault = scanner.finish()
        _append_head(database, contact.name, scanner)
        if fault:
            _record(database, contact, [fault])
        database.execute('UPDATE feeds SET closed = 1 WHERE contact = ? AND name = ?', (contact.name, feed))
    return inspect(database, contact, payload)


def inspect(database, contact, payload):
    feed = identifier(payload.get('feed'), 'feed')
    head = _head(database, contact.name, feed)
    if head is None:
        raise RelayError('unknown receiver feed', 404)
    faults = database.execute('''SELECT rstart, rstop, reason FROM rejected_frames
        WHERE contact = ? AND feed = ? ORDER BY rstart''', (contact.name, feed))
    return {'feed': feed, 'next_offset': head['rpos'], 'closed': bool(head['closed']),
            'buffered': len(head['partial']), 'faults': [
                {'start': row['rstart'], 'stop': row['rstop'], 'reason': row['reason']} for row in faults]}


def catalog(database, contact, feed):
    rows = database.execute('''SELECT * FROM received_frames
        WHERE contact = ? AND feed = ? ORDER BY counter, rstart''', (contact, feed))
    return list(map(frame_in, rows))


def raw(database, contact, payload):
    request = FeedWindow.parse(payload)
    head = _head(database, contact.name, request.name)
    if head is None or request.interval.stop > head['rpos']:
        raise RelayError('requested RF range has not been captured', 404)
    bounds = request.interval
    data = byte_slice(database, contact.name, request.name, bounds.start, bounds.stop)
    return {'feed': request.name, **bounds.payload(), 'hex': data.hex()}


def verify_frame(database, contact, payload):
    from ..contact.contracts import number
    from ..framing.service import certify_frame
    from .contracts import MAX_OFFSET

    feed = identifier(payload.get('feed'), 'feed')
    start = number(payload.get('start'), 'start', upper=MAX_OFFSET)
    row = database.execute('SELECT * FROM received_frames WHERE (contact, feed, rstart) = (?, ?, ?)',
                           (contact.name, feed, start)).fetchone()
    if row is None:
        raise RelayError('no received frame starts at that offset', 404)
    data = byte_slice(database, contact.name, feed, row['rstart'], row['rstop'])
    return certify_frame(frame_in(row), data)
