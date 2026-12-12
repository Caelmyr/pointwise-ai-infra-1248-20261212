"""Telemetry packets belong to a particular spacecraft tick and frame sequence."""
from dataclasses import dataclass
from struct import Struct

from ..store import RelayError

VALUE = Struct('>i')
MAX_LABEL = 96


@dataclass(frozen=True)
class Packet:
    tick: int
    anchor: bool
    scalar: int
    label: str
    frames: tuple

    def payload(self):
        return {'tick': self.tick, 'kind': 'anchor' if self.anchor else 'delta',
                'scalar': self.scalar, 'label': self.label,
                'frames': [item.payload() for item in self.frames]}

    @property
    def start_counter(self):
        return self.frames[0].counter

    @property
    def after_counter(self):
        return self.frames[-1].counter + 1


@dataclass(frozen=True)
class PacketFault:
    tick: int
    reason: str
    counters: tuple[int, ...] = ()

    def payload(self):
        return {'tick': self.tick, 'reason': self.reason, 'counters': list(self.counters)}


def parse(tick, content, frames):
    if len(content) < 1 + VALUE.size or content[0] not in (65, 68):
        raise RelayError('invalid-packet-header')
    label = content[1 + VALUE.size:]
    if not len(label) <= MAX_LABEL:
        raise RelayError('packet-label-too-long')
    try:
        decoded = label.decode('utf-8')
    except UnicodeDecodeError as error:
        raise RelayError('packet-label-invalid-utf8') from error
    return Packet(tick, content[0] == 65, VALUE.unpack_from(content, 1)[0], decoded, tuple(frames))


def encode(kind, scalar, label):
    if kind not in ('A', 'D'):
        raise ValueError('packet needs absolute or delta kind')
    encoded = label.encode('utf-8')
    if len(encoded) > MAX_LABEL:
        raise ValueError('packet label too long')
    return kind.encode('ascii') + VALUE.pack(scalar) + encoded
