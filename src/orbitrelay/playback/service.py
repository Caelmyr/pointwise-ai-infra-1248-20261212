"""Export playback proposals and move the rendering frontier only on receipt."""
import json

from ..contact.contracts import number, Range
from ..orbit.service import current, page
from ..store import RelayError
from .contracts import batch_digest, batch_id, lane_id, requested_length
from .renderer import (applications, fetch, invalidate_offers, install, load_offer, offer,
                       persist_application)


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
        # A successful confirmation retried verbatim reads back its original receipt.
        return json.loads(record['evidence'])
    if record['stale']:
        raise RelayError('batch evidence was superseded by an adopted repair', 409)
    if record['epoch'] != cursor.epoch:
        raise RelayError('batch belongs to an older playback history and cannot advance this cursor', 409)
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
            'current_epoch': cursor.epoch, 'stale': bool(record['stale']),
            'page': json.loads(record['data']),
            'receipt': json.loads(record['evidence']) if record['evidence'] else None}


def _deliver_repair(database, contact, request, analysis):
    """Attach adopted evidence to a resumable playback history.

    If every changed tick is still inside the unapplied suffix, the repaired
    trajectory simply feeds the current history. Otherwise the lane is reset to
    the nearest independent anchor that can support the affected deltas, which
    opens a new history (epoch) and requires replaying the already shown span.
    """
    cursor = fetch(database, contact.name, request.lane)
    invalidated = invalidate_offers(database, contact.name, analysis.changes)
    crossed = [interval.payload() for interval in analysis.changes if interval.start < cursor.at]
    if crossed:
        target = None
        for interval in analysis.changes:
            anchor = analysis.timeline.anchor_before(interval.start)
            if anchor is not None:
                target = anchor if target is None else min(target, anchor)
        if target is None:
            raise RelayError('repair cannot resume: no independent anchor supports the revised deltas', 409)
        target = max(target, cursor.clock.start)
        database.execute('UPDATE renderer SET cursor = ?, epoch = epoch + 1 WHERE contact = ? AND lane = ?',
                         (target, contact.name, request.lane))
        updated = fetch(database, contact.name, request.lane)
        return {'strategy': 'reset-history', 'lane': request.lane, 'epoch': updated.epoch,
                'resume_start': target, 'resume_stop': cursor.clock.stop,
                'applied_cursor_before_reset': cursor.at, 'replayed_intervals': crossed,
                'invalidated_batches': invalidated, 'finished': updated.at == updated.clock.stop,
                'cost': 'already-rendered ticks from the reset anchor must be replayed in the new history'}
    updated = fetch(database, contact.name, request.lane)
    return {'strategy': 'append-suffix', 'lane': request.lane, 'epoch': updated.epoch,
            'resume_start': updated.at, 'resume_stop': cursor.clock.stop,
            'invalidated_batches': invalidated, 'finished': updated.at == updated.clock.stop,
            'cost': 'none; repaired ticks were not yet applied'}
