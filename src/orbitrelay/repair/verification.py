"""Match copy frames against the main feed's bounded missing sequences."""
from collections import defaultdict
from dataclasses import replace

from ..packets.service import fragment_holes, reconstruct
from .contracts import RepairStatus


def classify(primary, ranked_copy, requested):
    copies = defaultdict(list)
    for frame in ranked_copy:
        if frame.counter in requested:
            copies[frame.counter].append(frame)
    expected = fragment_holes(primary)
    decisions = []
    for counter, entries in sorted(copies.items()):
        candidate = entries[0]
        existing = primary.frames.get(counter)
        if len({frame.fingerprint() for frame in entries}) > 1:
            verdict = 'ambiguous-copy'
        elif counter in primary.conflicts:
            verdict = 'ambiguous-primary'
        elif existing is not None:
            verdict = 'duplicate' if existing.fingerprint() == candidate.fingerprint() else 'conflicting-primary'
        elif counter not in expected:
            verdict = 'unbounded-hole'
        elif expected[counter] != (candidate.tick, candidate.index, candidate.count):
            verdict = 'wrong-fragment-address'
        else:
            verdict = 'candidate'
        decisions.append(RepairStatus(candidate, verdict))
    return decisions


def verify(primary, decisions):
    additions = [item.frame for item in decisions if item.verdict == 'candidate']
    trial = reconstruct([*primary.frames.values(), *additions], primary.conflicts)
    updates = []
    for item in decisions:
        if item.verdict != 'candidate':
            updates.append(item)
            continue
        if item.frame.tick in trial.packets:
            verdict = 'verified'
        else:
            fault = trial.faults.get(item.frame.tick)
            verdict = (fault.reason if fault else 'unproven-packet')
        updates.append(replace(item, verdict=verdict))
    surviving = [item.frame for item in updates if item.verdict == 'verified']
    resolved = reconstruct([*primary.frames.values(), *surviving], primary.conflicts)
    return resolved, tuple(updates)


def boundaries(primary):
    """Use the nearest received sides of each recoverable hole as its evidence."""
    from bisect import bisect_left

    expected = fragment_holes(primary)
    by_tick = defaultdict(list)
    for seq, frame in sorted(primary.frames.items()):
        by_tick[frame.tick].append(seq)
    for counter, (tick, index, count) in sorted(expected.items()):
        sequences = by_tick[tick]
        position = bisect_left(sequences, counter)
        left = primary.frames[sequences[position - 1]]
        right = primary.frames[sequences[position]]
        yield {'counter': counter, 'tick': tick, 'index': index, 'count': count,
               'left': left.payload(), 'right': right.payload()}
