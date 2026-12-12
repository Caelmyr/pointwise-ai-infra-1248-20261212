"""Export playback proposals and move the rendering frontier only on receipt."""
import json

from ..contact.contracts import number, Range
from ..orbit.service import current, page
from ..store import RelayError
from .contracts import batch_digest, batch_id, lane_id, requested_length
from .renderer import applications, fetch, install, load_offer, offer, persist_application


def open_lane(database, contact, payload):
    lane = lane_id(payload)
    window = contact.require_window(Range.parse(payload))
    database.execute('INSERT OR IGNORE INTO renderer VALUES (?, ?, ?, ?, ?, 1)',
                     (contact.name, lane, window.start, window.stop, window.start))
    cursor = fetch(database, contact.name, lane)
    if cursor.clock != window:
        raise RelayError('lane already has a different scheduled range', 409)
    return cursor.payload()


def status(database, contact, payload):
    return fetch(database, contact.name, lane_id(payload)).payload()


def take_from(database, cursor, trajectory, size):
    if cursor.at == cursor.clock.stop:
        return {'lane': cursor.lane, 'epoch': cursor.epoch, 'finished': True, 'events': []}
    window = Range(cursor.at, min(cursor.at + size, cursor.clock.stop))
    content = page(trajectory, window)
    batch = batch_digest(cursor.contact, cursor.lane, cursor.epoch, content)
    offer(database, cursor, batch, content)
    return {'lane': cursor.lane, 'epoch': cursor.epoch, 'batch': batch, **content}


def take(database, contact, payload):
    cursor = fetch(database, contact.name, lane_id(payload))
    return take_from(database, cursor, current(database, contact), requested_length(payload))


def acknowledge(database, contact, payload):
    cursor = fetch(database, contact.name, lane_id(payload))
    batch = batch_id(payload.get('batch'))
    acknowledged = number(payload.get('through'), 'through')
    record = load_offer(database, contact.name, cursor.lane, batch)
    if record['after_tick'] != acknowledged:
        raise RelayError('acknowledgment does not match the offered end tick', 409)
    if record['evidence']:
        return json.loads(record['evidence'])
    if record['first_tick'] != cursor.at:
        raise RelayError('application would cross the rendering cursor', 409)
    return persist_application(database, cursor, record)


def seek(database, contact, payload):
    cursor = fetch(database, contact.name, lane_id(payload))
    target = number(payload.get('tick'), 'tick', cursor.clock.start, cursor.clock.stop - 1)
    point = current(database, contact).at(target)
    if target != cursor.clock.start and getattr(point, 'anchor', None) != target:
        raise RelayError('seek requires an independent anchor or the lane start', 409)
    database.execute('UPDATE renderer SET cursor = ?, epoch = epoch + 1 WHERE contact = ? AND lane = ?',
                     (target, contact.name, cursor.lane))
    return fetch(database, contact.name, cursor.lane).payload()


def rendered(database, contact, payload):
    cursor = fetch(database, contact.name, lane_id(payload))
    after = number(payload.get('after', 0), 'after', upper=2**63 - 1)
    return applications(database, cursor, after=after, limit=requested_length(payload))


def delivered(database, contact, payload):
    cursor = fetch(database, contact.name, lane_id(payload))
    record = load_offer(database, contact.name, cursor.lane, batch_id(payload.get('batch')))
    return {'lane': cursor.lane, 'batch': record['batch'], 'offered_epoch': record['epoch'],
            'current_epoch': cursor.epoch, 'page': json.loads(record['data']),
            'receipt': json.loads(record['evidence']) if record['evidence'] else None}
