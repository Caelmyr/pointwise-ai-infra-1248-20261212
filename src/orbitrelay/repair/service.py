"""Reconstruct a candidate orbit from traceable secondary receiver evidence."""
import json

from ..contact.contracts import Range
from ..orbit.service import boundary_evidence, changed_windows, footprint, page, solve
from ..packets.service import counter_windows, effective
from ..playback.contracts import encoded
from ..rfstore.service import catalog, inspect
from ..store import RelayError
from . import adoption
from .contracts import AdoptionRequest, RepairAnalysis, RepairRequest
from .verification import boundaries, classify, verify


def operative(database, contact):
    return effective(database, contact)


def locate(database, contact):
    view = operative(database, contact)
    return {'feed': contact.primary, 'missing_counter_ranges': counter_windows(view.frames, contact.counters),
            'confirmed_fragments': list(boundaries(view)),
            'conflicts': sorted(view.conflicts)}


def evaluate(database, contact, request):
    inspect(database, contact, {'feed': request.feed})
    original = operative(database, contact)
    candidates = catalog(database, contact.name, request.feed)
    selected, decisions = verify(original, classify(original, candidates, request.requested))
    before = solve(contact.clock, original)
    after = solve(contact.clock, selected)
    return RepairAnalysis(request, after, before, tuple(changed_windows(before, after)), decisions)


def analyze(database, contact, payload):
    return evaluate(database, contact, RepairRequest.parse(contact, payload))


def build_report(database, contact, analysis):
    result = analysis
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


def check(database, contact, payload):
    return build_report(database, contact, analyze(database, contact, payload))


def apply_repair(database, contact, payload):
    request = AdoptionRequest.parse(contact, payload)
    existing = adoption.stored(database, contact.name, request)
    if existing is not None:
        return json.loads(existing['result'])
    from ..playback.renderer import fetch
    from ..playback.service import _deliver_repair

    fetch(database, contact.name, request.lane)
    analysis = evaluate(database, contact, RepairRequest(request.feed, request.requested))
    report = build_report(database, contact, analysis)
    if not report['verified_counters']:
        raise RelayError('repair cannot be adopted: no candidate frame was verified', 409)
    accepted = [item.frame for item in analysis.decisions if item.verdict == 'verified']
    ordinal = adoption.next_ordinal(database, contact.name)
    delivery = _deliver_repair(database, contact, request, analysis)
    result = {
        'pass': contact.name, 'repair': request.repair, 'lane': request.lane, 'feed': request.feed,
        'requested_counters': request.requested.payload(),
        'adopted_counters': report['verified_counters'],
        'report': report, 'delivery': delivery,
        'reassembled_frames': [frame.payload() for frame in accepted],
    }
    adoption.save(database, contact.name, request, ordinal, encoded(result), accepted)
    return result


def explain(database, contact, payload):
    """Describe why a given receiver sequence is or is not eligible for a fill."""
    from ..contact.contracts import number

    counter = number(payload.get('counter'), 'counter', contact.counters.start, contact.counters.stop - 1)
    view = operative(database, contact)
    if counter in view.conflicts:
        return {'counter': counter, 'status': 'ambiguous-primary'}
    if counter in view.frames:
        return {'counter': counter, 'status': 'received', 'frame': view.frames[counter].payload()}
    match = next((hole for hole in boundaries(view) if hole['counter'] == counter), None)
    if match is None:
        return {'counter': counter, 'status': 'unbounded-hole'}
    return {**match, 'status': 'copy-eligible'}
