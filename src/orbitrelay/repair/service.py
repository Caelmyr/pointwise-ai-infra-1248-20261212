"""Reconstruct a candidate orbit from traceable secondary receiver evidence."""
from ..contact.contracts import Range
from ..orbit.service import boundary_evidence, changed_windows, footprint, page, solve
from ..packets.service import counter_windows, primary
from ..rfstore.service import catalog, inspect
from .contracts import RepairAnalysis, RepairRequest
from .verification import boundaries, classify, verify


def locate(database, contact):
    view = primary(database, contact)
    return {'feed': contact.primary, 'missing_counter_ranges': counter_windows(view.frames, contact.counters),
            'confirmed_fragments': list(boundaries(view)),
            'conflicts': sorted(view.conflicts)}


def analyze(database, contact, payload):
    request = RepairRequest.parse(contact, payload)
    inspect(database, contact, {'feed': request.feed})
    original = primary(database, contact)
    candidates = catalog(database, contact.name, request.feed)
    selected, decisions = verify(original, classify(original, candidates, request.requested))
    before = solve(contact.clock, original)
    after = solve(contact.clock, selected)
    return RepairAnalysis(request, after, before, tuple(changed_windows(before, after)), decisions)


def check(database, contact, payload):
    result = analyze(database, contact, payload)
    affected = []
    for interval in result.changes:
        item = result.timeline.at(interval.start)
        start = result.timeline.anchor_before(interval.start)
        support = Range(start if start is not None else interval.start, interval.stop)
        affected.append({'affected': interval.payload(), 'anchor': start,
                         'first_event': item.payload(), 'reconstruction': page(result.timeline, support),
                         'source_footprint': footprint(result.timeline, support),
                         **boundary_evidence(result.original, result.timeline, interval)})
    verified = result.accepted()
    offered = {item.frame.counter for item in result.decisions}
    relevant = [item['counter'] for item in locate(database, contact)['confirmed_fragments']
                if item['counter'] in result.request.requested]
    return {'feed': result.request.feed, 'requested_counters': result.request.requested.payload(),
            'verified_counters': verified, 'decisions': result.evidence(), 'affected': affected,
            'still_missing': sorted(set(relevant) - offered),
            'supplied_but_unverified': sorted((set(relevant) & offered) - set(verified))}


def explain(database, contact, payload):
    """Describe why a given receiver sequence is or is not eligible for a fill."""
    from ..contact.contracts import number

    counter = number(payload.get('counter'), 'counter', contact.counters.start, contact.counters.stop - 1)
    view = primary(database, contact)
    if counter in view.conflicts:
        return {'counter': counter, 'status': 'ambiguous-primary'}
    if counter in view.frames:
        return {'counter': counter, 'status': 'received', 'frame': view.frames[counter].payload()}
    match = next((hole for hole in boundaries(view) if hole['counter'] == counter), None)
    if match is None:
        return {'counter': counter, 'status': 'unbounded-hole'}
    return {**match, 'status': 'copy-eligible'}
