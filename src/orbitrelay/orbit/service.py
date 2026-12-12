"""Build replay pages and resolve support outside a requested display window."""
from ..contact.contracts import Range
from ..packets.service import effective
from ..store import RelayError
from .contracts import OrbitPoint
from .trajectory import solve


def current(database, contact):
    return solve(contact.clock, effective(database, contact))


def page(trajectory, window):
    points = trajectory.interval(window)
    heads = [point.anchor for point in points if isinstance(point, OrbitPoint)]
    earlier = min(heads, default=window.start)
    extras = trajectory.interval(Range(earlier, window.start))
    return {**window.payload(), 'events': [item.payload() for item in points],
            'prior_support': [item.payload() for item in extras if isinstance(item, OrbitPoint)]}


def describe(trajectory, window):
    coverage = []
    previous = None
    for event in trajectory.interval(window):
        valid = isinstance(event, OrbitPoint)
        key = ('point', event.anchor) if valid else ('gap', event.reason)
        if key != previous:
            coverage.append({**Range(event.tick, event.tick + 1).payload(), 'kind': key[0],
                             'anchor' if valid else 'reason': key[1]})
            previous = key
        else:
            coverage[-1]['stop'] = event.tick + 1
    return {**window.payload(), 'intervals': coverage}


def changed_windows(before, after):
    changes = []
    for old, new in zip(before.lane, after.lane, strict=True):
        if old == new:
            continue
        if changes and changes[-1].stop == new.tick:
            changes[-1] = Range(changes[-1].start, new.tick + 1)
        else:
            changes.append(Range(new.tick, new.tick + 1))
    return changes


def trace(trajectory, tick):
    """List the ordered packet evidence needed to reconstruct a requested fix."""
    event = trajectory.at(tick)
    if event is None:
        raise RelayError('trace tick is outside the trajectory')
    if not isinstance(event, OrbitPoint):
        return {'tick': tick, 'usable': False, 'event': event.payload(), 'inputs': []}
    dependency = Range(event.anchor, tick + 1)
    chain = trajectory.interval(dependency)
    return {'tick': tick, 'usable': True, 'position': event.position,
            'dependency': dependency.payload(), 'event': event.payload(),
            'inputs': [item.packet.payload() for item in chain]}


def boundary_evidence(before, after, change):
    from .contracts import reason_for_change

    changes = []
    for previous, updated in zip(before.interval(change), after.interval(change), strict=True):
        changes.append({'tick': updated.tick, 'reason': reason_for_change(previous, updated),
                        'previous': previous.payload(), 'updated': updated.payload()})
    stop = after.at(change.stop)
    right_anchor = stop.tick if isinstance(stop, OrbitPoint) and stop.anchor == stop.tick else None
    return {'changed_events': changes, 'right_anchor': right_anchor}


def footprint(trajectory, scope):
    """Count the original wire bytes supporting the rendered interval by receiver."""
    readable = page(trajectory, scope)
    unique = {}
    for item in readable['events'] + readable['prior_support']:
        for frame in item.get('frames', ()):
            span = frame['span']
            unique.setdefault(span['feed'], set()).add((span['start'], span['stop']))
    result = {}
    for feed, spans in sorted(unique.items()):
        merged = []
        for left, right in sorted(spans):
            if merged and left <= merged[-1][1]:
                merged[-1][1] = max(right, merged[-1][1])
            else:
                merged.append([left, right])
        result[feed] = {'spans': [{'start': left, 'stop': right} for left, right in merged],
                        'bytes': sum(right - left for left, right in merged)}
    return {**scope.payload(), 'feeds': result}
