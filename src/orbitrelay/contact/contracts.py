"""Coordinate units and pass schedules shared by receiver and renderer."""
from dataclasses import dataclass
import re

from ..store import RelayError


MAX_TICK = 2**32 - 1
MAX_PASS_TICKS = 4096


def identifier(value, name):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}', value):
        raise RelayError(f'{name} must be a short station identifier')
    return value


def number(value, name, lower=0, upper=MAX_TICK):
    if type(value) is not int or not lower <= value <= upper:
        raise RelayError(f'{name} must be an integer in [{lower},{upper}]')
    return value


@dataclass(frozen=True, order=True)
class Range:
    start: int
    stop: int

    def __contains__(self, point):
        return self.start <= point < self.stop

    def intersection(self, other):
        left, right = max(self.start, other.start), min(self.stop, other.stop)
        return Range(left, right) if left < right else None

    def payload(self):
        return {'start': self.start, 'stop': self.stop}

    @classmethod
    def parse(cls, data):
        start = number(data.get('start'), 'start')
        stop = number(data.get('stop'), 'stop')
        if start >= stop:
            raise RelayError('start must be before stop')
        return cls(start, stop)


@dataclass(frozen=True)
class Contact:
    name: str
    satellite: str
    primary: str
    channel: int
    clock: Range
    counters: Range

    @classmethod
    def parse(cls, data):
        time = Range.parse(data)
        if time.stop - time.start > MAX_PASS_TICKS:
            raise RelayError('contact exceeds the playback clock limit')
        lb = number(data.get('first_counter'), 'first_counter')
        ub = number(data.get('after_counter'), 'after_counter')
        if not lb < ub <= lb + MAX_PASS_TICKS * 32:
            raise RelayError('invalid contact counter window')
        return cls(identifier(data.get('pass'), 'pass'), identifier(data.get('satellite'), 'satellite'),
                   identifier(data.get('primary'), 'primary'), number(data.get('channel'), 'channel', 0, 255),
                   time, Range(lb, ub))

    def payload(self):
        return {'pass': self.name, 'satellite': self.satellite, 'primary': self.primary,
                'channel': self.channel, **self.clock.payload(), 'first_counter': self.counters.start,
                'after_counter': self.counters.stop}

    def require_window(self, window):
        if window.intersection(self.clock) != window:
            raise RelayError('requested range exceeds the contact clock')
        return window
