"""Reassemble bounded fragment groups without concatenating unrelated RF streams."""
from collections import defaultdict

from ..store import RelayError
from .contracts import PacketFault, parse


def unique_by_counter(frames):
    canonical = {}
    conflicting = set()
    for frame in frames:
        sequence = frame.counter
        if sequence in canonical:
            if canonical[sequence].fingerprint() != frame.fingerprint():
                conflicting.add(sequence)
        else:
            canonical[sequence] = frame
    return {seq: frame for seq, frame in canonical.items() if seq not in conflicting}, conflicting


def group_by_tick(frames):
    groups = defaultdict(list)
    for frame in frames:
        groups[frame.tick].append(frame)
    return dict(groups)


def coordinates(rows):
    bounds = {(row.counter - row.index, row.count) for row in rows}
    if len(bounds) != 1:
        return None
    start, parts = next(iter(bounds))
    if start < 0:
        return None
    return start, parts


def assemble(tick, rows):
    location = coordinates(rows)
    counters = tuple(sorted(row.counter for row in rows))
    if location is None:
        return PacketFault(tick, 'inconsistent-fragment-group', counters)
    start, count = location
    required = tuple(range(start, start + count))
    if counters != required:
        missing = tuple(sorted(set(required) - set(counters)))
        return PacketFault(tick, 'missing-parts', missing)
    ordered = sorted(rows, key=lambda row: row.index)
    try:
        return parse(tick, b''.join(row.data for row in ordered), ordered)
    except RelayError as error:
        return PacketFault(tick, str(error), counters)
