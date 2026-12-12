"""Portable receiver fixture, throughput probe, and split-invariance check."""
import math
import random
from time import perf_counter
import tracemalloc

from .console import dispatch, initialize
from .framing.service import Scanner, encode as frame
from .packets.service import encode as packet
from .store import open_db


def schedule(*, name='perigee', stop=106, after=18):
    return {'pass': name, 'satellite': 'sol-8', 'primary': 'live-rf', 'channel': 3,
            'start': 100, 'stop': stop, 'first_counter': 10, 'after_counter': after}


def pass_wire():
    data = packet('D', 7, '~日')
    major = (
        frame(3, 10, 100, 0, 1, packet('A', 1000, 'start')),
        frame(3, 11, 101, 0, 3, data[:5]),
        frame(3, 13, 101, 2, 3, data[7:]),
        frame(3, 14, 102, 0, 1, packet('D', 2, 'rise')),
        frame(3, 15, 103, 0, 1, packet('A', 2000, 'anchor')),
        frame(3, 16, 104, 0, 1, packet('D', -3, 'fall')),
        frame(3, 17, 105, 0, 1, packet('D', 5, 'exit')),
    )
    correction = b'rf' + frame(3, 12, 101, 1, 3, data[5:7])
    return b''.join(major), correction


def demo(path, *, with_copy=False):
    with open_db(path) as database:
        initialize(database)

        def op(command, **payload):
            return dispatch(database, command, {'pass': 'perigee', **payload})

        op('register', **schedule())
        primary, backup = pass_wire()
        offsets = (0, 9, 20, 43, len(primary))
        for left, right in zip(offsets, offsets[1:]):
            op('append', feed='live-rf', offset=left, hex=primary[left:right].hex())
        op('seal-feed', feed='live-rf')
        op('open-lane', lane='control', start=100, stop=106)
        offer = op('take', lane='control', limit=4)
        applied = op('ack', lane='control', through=offer['stop'], batch=offer['batch'])
        result = {'delivered': offer, 'applied': applied, 'lane': op('lane', lane='control'), 'gaps': op('gaps')}
        if with_copy:
            edge = backup.index(b'\x7d') + 1
            op('append', feed='backup-rf', offset=0, hex=backup[:edge].hex())
            op('append', feed='backup-rf', offset=edge, hex=backup[edge:].hex())
            result['repair'] = op('repair-check', feed='backup-rf', start=12, stop=13)
            result['adoption'] = op('apply-repair', repair='perigee-copy-1', lane='control',
                                    feed='backup-rf', start=12, stop=13)
            replay = op('take', lane='control', limit=6)
            result['replay_offer'] = replay
            result['replay_receipt'] = op('ack', lane='control', through=replay['stop'],
                                          batch=replay['batch'])
            result['replay_lane'] = op('lane', lane='control')
        return result


def scanner_run(wire, chunk_sizes):
    scanner = Scanner('bench')
    events = []
    place = 0
    for size in chunk_sizes:
        events.extend(scanner.feed_bytes(wire[place:place + size]))
        place += size
    if place < len(wire):
        events.extend(scanner.feed_bytes(wire[place:]))
    fault = scanner.finish()
    if fault:
        events.append(fault)
    return events


def fuzz(seed, runs):
    rng = random.Random(seed)
    primary, repair = pass_wire()
    wire = b'noise' + primary + b'\x7e\x7d\x7e' + repair[2:] + primary[:20]
    expected = scanner_run(wire, (len(wire),))
    if expected != scanner_run(wire, (1 for _ in wire)):
        raise ValueError('single byte stream differs from full receiver buffer')
    for _ in range(runs):
        sizes = []
        remaining = len(wire)
        while remaining:
            length = min(rng.randint(1, 20), remaining)
            sizes.append(length)
            remaining -= length
        if scanner_run(wire, sizes) != expected:
            raise ValueError('chunking changed recovered frame and fault ranges')
    return {'seed': seed, 'random_partitions': runs, 'bytes': len(wire), 'events': len(expected), 'identical': True}


def bench(frames, rounds):
    payload = packet('A', 2000, '姿态~转移}')
    wire = b''.join(frame(3, sequence, sequence, 0, 1, payload) for sequence in range(frames))
    timings = []
    tracemalloc.start()
    try:
        for _ in range(rounds):
            start = perf_counter()
            scanner = Scanner('burst')
            accepted = sum(len(scanner.feed_bytes(wire[pos:pos+4093])) for pos in range(0, len(wire), 4093))
            if accepted != frames:
                raise ValueError('receiver benchmark lost a frame')
            timings.append(perf_counter() - start)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return {'frames': frames, 'bytes': len(wire), 'rounds': rounds,
            'bytes_per_second': round(len(wire) * rounds / sum(timings)),
            'p95_ms': round(sorted(timings)[math.ceil(rounds * .95) - 1] * 1000, 3), 'peak_bytes': peak}
