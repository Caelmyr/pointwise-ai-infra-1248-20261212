"""Shared command routing and transaction lifetime for the ground station."""
from .contact import service as contact
from .contact.contracts import Range, identifier, number
from .orbit import service as orbit
from .packets import service as packets
from .playback import service as playback
from .repair import adoption, service as repair
from .rfstore import service as rfstore
from .store import RelayError, atomic


def initialize(database):
    database.execute('PRAGMA journal_mode = WAL')
    with atomic(database):
        for component in (contact, rfstore, playback, adoption):
            component.install(database)


def window(plan, payload):
    return plan.require_window(Range.parse(payload)) if 'start' in payload or 'stop' in payload else plan.clock


def frame_list(database, plan, payload):
    feed = identifier(payload.get('feed', plan.primary), 'feed')
    rfstore.inspect(database, plan, {'feed': feed})
    return [frame.payload() for frame in rfstore.catalog(database, plan.name, feed)]


def packet_report(database, plan, payload):
    return packets.effective(database, plan).payload(window(plan, payload))


def gaps(database, plan, _payload):
    return repair.locate(database, plan)


def timeline(database, plan, payload):
    return orbit.page(orbit.current(database, plan), window(plan, payload))


def coverage(database, plan, payload):
    return orbit.describe(orbit.current(database, plan), window(plan, payload))


def trace(database, plan, payload):
    tick = number(payload.get('tick'), 'tick', plan.clock.start, plan.clock.stop - 1)
    return orbit.trace(orbit.current(database, plan), tick)


def footprint(database, plan, payload):
    return orbit.footprint(orbit.current(database, plan), window(plan, payload))


GENERAL = {'register': (contact.register, True), 'schedule': (contact.schedule, False),
           'receiver-plan': (contact.receiver_plan, False)}
COMMANDS = {
    'append': (rfstore.append, True), 'seal-feed': (rfstore.close, True), 'feed': (rfstore.inspect, False),
    'raw': (rfstore.raw, False), 'frames': (frame_list, False), 'packets': (packet_report, False),
    'gaps': (gaps, False), 'timeline': (timeline, False), 'coverage': (coverage, False),
    'repair-check': (repair.check, False), 'apply-repair': (repair.apply_repair, True),
    'open-lane': (playback.open_lane, True),
    'lane': (playback.status, False), 'take': (playback.take, True), 'ack': (playback.acknowledge, True),
    'seek': (playback.seek, True), 'rendered': (playback.rendered, False),
    'verify-frame': (rfstore.verify_frame, False), 'trace': (trace, False), 'footprint': (footprint, False),
    'explain-hole': (repair.explain, False), 'delivered': (playback.delivered, False),
}


def dispatch(database, name, payload):
    command = GENERAL.get(name) or COMMANDS.get(name)
    if command is None:
        raise RelayError('operation is not available', 404)
    if not isinstance(payload, dict):
        raise RelayError('operation requires a JSON object')
    operation, write = command
    with atomic(database, write=write):
        if name in GENERAL:
            return operation(database, payload)
        plan = contact.fetch(database, payload.get('pass'))
        return operation(database, plan, payload)
