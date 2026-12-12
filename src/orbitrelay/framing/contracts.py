"""Framing coordinates refer to received bytes before unescaping."""
from dataclasses import dataclass
from struct import Struct
from zlib import crc32

from ..store import RelayError

MARK = 0x7e
ESC = 0x7d
HEADER = Struct('>BIIHH')
CRC = Struct('>I')
MAX_PART = 256
MAX_PARTS = 32
MAX_BODY = HEADER.size + MAX_PART + CRC.size


@dataclass(frozen=True)
class Span:
    feed: str
    start: int
    stop: int

    def payload(self):
        return {'feed': self.feed, 'start': self.start, 'stop': self.stop}


@dataclass(frozen=True)
class Frame:
    channel: int
    counter: int
    tick: int
    index: int
    count: int
    data: bytes
    span: Span

    def fingerprint(self):
        return HEADER.pack(self.channel, self.counter, self.tick, self.index, self.count) + self.data

    def payload(self):
        return {'channel': self.channel, 'counter': self.counter, 'tick': self.tick, 'index': self.index,
                'count': self.count, 'size': len(self.data), 'span': self.span.payload()}


@dataclass(frozen=True)
class Fault:
    reason: str
    span: Span

    def payload(self):
        return {'reason': self.reason, 'span': self.span.payload()}


def parse_frame(body, span):
    if len(body) <= HEADER.size + CRC.size:
        raise RelayError('short-frame')
    covered = memoryview(body)[:-CRC.size]
    (check,) = CRC.unpack_from(body, len(covered))
    if crc32(covered) != check:
        raise RelayError('crc-failure')
    channel, counter, tick, index, count = HEADER.unpack_from(covered)
    if not 0 <= index < count <= MAX_PARTS:
        raise RelayError('fragment-index')
    return Frame(channel, counter, tick, index, count, bytes(covered[HEADER.size:]), span)
